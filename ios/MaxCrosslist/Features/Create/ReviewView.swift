import SwiftUI

/// Step 7-8: preview both listings exactly as they will be posted, adjust, then crosslist.
struct ReviewView: View {
    @EnvironmentObject private var app: AppState
    @ObservedObject var flow: CreateFlow
    @State private var showing: Marketplace = .ebay
    @State private var editing: Marketplace?
    @State private var showSchedule = false
    @State private var scheduleDate = Date().addingTimeInterval(3600)
    @State private var showPhotos = false
    @State private var costText = ""
    @State private var location = ""

    var body: some View {
        if let item = flow.item {
            ScrollView {
                VStack(spacing: 16) {
                    if let error = flow.error { ErrorBanner(message: error) }
                    photoStrip(item)
                    Picker("Marketplace", selection: $showing) {
                        ForEach(Marketplace.allCases) { Text($0.name).tag($0) }
                    }
                    .pickerStyle(.segmented)
                    previewCard(item, showing)
                    PricingCard(item: item, marketplace: showing, currency: app.currency) { price in
                        Haptics.tap()
                        Task { await flow.save([showing.rawValue: ["price": price]]) }
                    }
                    detailsCard(item)
                    targetsCard(item)
                }
                .padding(16)
            }
            .safeAreaInset(edge: .bottom) { bottomBar(item) }
            .toolbar {
                ToolbarItem(placement: .primaryAction) {
                    Menu {
                        Button { Task { await flow.regenerate() } } label: { Label("Regenerate with AI", systemImage: "arrow.clockwise") }
                        Button { showSchedule = true } label: { Label("Schedule", systemImage: "calendar.badge.clock") }
                        Button {
                            Task {
                                if let copy = try? await APIClient.shared.duplicate(item.id) {
                                    app.itemsChanged()
                                    flow.open(copy)
                                }
                            }
                        } label: { Label("Duplicate", systemImage: "plus.square.on.square") }
                        Button {
                            Haptics.success()
                            app.itemsChanged()
                            flow.reset()
                        } label: { Label("Save as Draft", systemImage: "tray.and.arrow.down") }
                    } label: { Image(systemName: "ellipsis.circle") }
                }
            }
            .overlay { if flow.busy { ProgressView().controlSize(.large).padding(30).background(.ultraThinMaterial, in: RoundedRectangle(cornerRadius: 16)) } }
            .sheet(item: $editing) { mp in
                ListingEditor(item: item, marketplace: mp) { patch in
                    Task { await flow.save(patch) }
                }
            }
            .sheet(isPresented: $showPhotos) {
                ItemPhotosEditor(item: item) { Task { await flow.reload() } }
            }
            .sheet(isPresented: $showSchedule) { scheduleSheet }
            .onAppear {
                costText = item.purchaseCost.map(Fmt.number) ?? ""
                location = item.storageLocation ?? ""
            }
        }
    }

    private func photoStrip(_ item: Item) -> some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 8) {
                ForEach(item.photos ?? []) { photo in Thumb(url: photo.url, size: 84) }
                Button { showPhotos = true } label: {
                    VStack(spacing: 4) {
                        Image(systemName: "slider.horizontal.3")
                        Text("Photos").font(.caption)
                    }
                    .frame(width: 84, height: 84)
                    .background(Color(.tertiarySystemFill), in: RoundedRectangle(cornerRadius: 17, style: .continuous))
                }
                .buttonStyle(.plain)
            }
        }
    }

    private func previewCard(_ item: Item, _ mp: Marketplace) -> some View {
        Card {
            HStack {
                Text("\(mp.name) preview").font(.headline)
                Spacer()
                Button("Edit") { editing = mp }.buttonStyle(.bordered)
            }
            if let text = item.renderedText(mp) {
                if mp == .ebay {
                    Text(text.title).font(.title3.weight(.semibold))
                    Text("\(text.title.count)/80 characters").font(.caption)
                        .foregroundStyle(text.title.count > 80 ? Theme.negative : .secondary)
                }
                Text(Fmt.money(item.price(mp), currency: app.currency)).font(.title2.weight(.bold))
                Divider()
                Text(text.description).font(.callout).textSelection(.enabled)
                if mp == .depop {
                    Text("\(text.description.count)/1000 characters").font(.caption).foregroundStyle(.secondary)
                }
                Divider()
                fieldSummary(item, mp)
            } else {
                Text("Not generated yet.").foregroundStyle(.secondary)
            }
            ForEach(item.problems(mp), id: \.self) { problem in
                Label(problem, systemImage: "exclamationmark.circle.fill").font(.footnote).foregroundStyle(Theme.negative)
            }
        }
    }

    @ViewBuilder
    private func fieldSummary(_ item: Item, _ mp: Marketplace) -> some View {
        if mp == .ebay, let draft = item.ebay {
            summaryRow("Category", draft.categoryName ?? "Chosen when publishing")
            summaryRow("Condition", (draft.condition ?? "").titleFromSnake)
            ForEach((draft.aspects ?? [:]).keys.sorted(), id: \.self) { key in
                summaryRow(key, draft.aspects?[key] ?? "")
            }
        } else if let draft = item.depop {
            summaryRow("Category", [draft.department, draft.productType].compactMap { $0 }.joined(separator: " › "))
            summaryRow("Brand", item.brand ?? "Unbranded")
            summaryRow("Size", item.size ?? "–")
            summaryRow("Condition", (draft.condition ?? "").titleFromSnake)
            summaryRow("Color", (draft.colour ?? []).joined(separator: ", "))
            summaryRow("Style", ((draft.style ?? []) + (draft.age ?? []) + (draft.source ?? [])).joined(separator: ", "))
        }
    }

    private func summaryRow(_ label: String, _ value: String) -> some View {
        HStack(alignment: .top) {
            Text(label).foregroundStyle(.secondary)
            Spacer()
            Text(value.isEmpty ? "–" : value).multilineTextAlignment(.trailing)
        }
        .font(.footnote)
    }

    private func detailsCard(_ item: Item) -> some View {
        Card {
            Text("Inventory").font(.headline)
            summaryRow("SKU", item.sku)
            HStack {
                Text("Purchase cost").font(.subheadline)
                Spacer()
                TextField("0.00", text: $costText)
                    .keyboardType(.decimalPad).multilineTextAlignment(.trailing).frame(width: 100)
                    .onSubmit { saveDetails() }
            }
            HStack {
                Text("Storage location").font(.subheadline)
                Spacer()
                TextField("Bin, shelf…", text: $location)
                    .multilineTextAlignment(.trailing).frame(width: 160)
                    .onSubmit { saveDetails() }
            }
            Button("Save inventory details") { saveDetails() }.font(.subheadline.weight(.medium))
        }
    }

    private func saveDetails() {
        var patch: [String: Any] = ["storage_location": location]
        if let cost = Double(costText.replacingOccurrences(of: ",", with: ".")), cost.isFinite, cost >= 0 { patch["purchase_cost"] = cost }
        Task { await flow.save(patch) }
        Haptics.tap()
    }

    private func targetsCard(_ item: Item) -> some View {
        Card {
            Text("Publish to").font(.headline)
            ForEach(Marketplace.allCases) { mp in
                Toggle(isOn: Binding(get: { flow.targets.contains(mp) },
                                     set: { on in if on { flow.targets.insert(mp) } else { flow.targets.remove(mp) } })) {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(mp.name)
                        Text(app.isConnected(mp) ? "Publishes automatically"
                             : "Manual: copy the listing and post it in the \(mp.name) app")
                            .font(.caption).foregroundStyle(app.isConnected(mp) ? Theme.positive : Theme.caution)
                    }
                }
            }
            if let when = item.scheduledAt {
                Label("Scheduled for \(Fmt.date(when)?.formatted(date: .abbreviated, time: .shortened) ?? when)",
                      systemImage: "calendar.badge.clock").font(.footnote)
            }
        }
    }

    private func bottomBar(_ item: Item) -> some View {
        Button {
            Task { await flow.crosslist() }
        } label: {
            Label(flow.targets.count > 1 ? "Crosslist" : "Publish", systemImage: "paperplane.fill")
                .font(.title3.weight(.bold))
                .frame(maxWidth: .infinity, minHeight: 34)
        }
        .buttonStyle(PrimaryButtonStyle())
        .disabled(flow.busy || flow.targets.isEmpty)
        .padding(16)
        .background(.bar)
    }

    private var scheduleSheet: some View {
        NavigationStack {
            Form {
                DatePicker("Publish at", selection: $scheduleDate, in: Date()...)
                Text("The server publishes at this time even if the app is closed. Only marketplaces with a "
                     + "connected account can be scheduled.")
                    .font(.footnote).foregroundStyle(.secondary)
            }
            .navigationTitle("Schedule")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Cancel") { showSchedule = false } }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Schedule") {
                        Task {
                            await flow.schedule(at: scheduleDate)
                            Haptics.success()
                            showSchedule = false
                        }
                    }
                }
            }
        }
        .presentationDetents([.medium])
    }
}

// MARK: - Pricing

struct PricingCard: View {
    let item: Item
    let marketplace: Marketplace
    let currency: String
    var onPick: (Double) -> Void
    @State private var showComps = false

    var body: some View {
        Card {
            HStack {
                Text("Pricing").font(.headline)
                Spacer()
                if let rec = item.pricing?.recommendation(marketplace) { basisPill(rec) }
            }
            if let rec = item.pricing?.recommendation(marketplace) {
                HStack(spacing: 8) {
                    tier("Quick Sale", rec.quick, profit: rec.estimatedProfit?.quick)
                    tier("Market Value", rec.market, profit: rec.estimatedProfit?.market)
                    tier("Max Profit", rec.max, profit: rec.estimatedProfit?.max)
                }
                Text("Profit shown is an estimate after typical \(marketplace.name) fees"
                     + (item.purchaseCost == nil ? "." : " and your purchase cost."))
                    .font(.caption).foregroundStyle(.secondary)
            } else {
                Text("No price data yet. Set a price in Edit.").font(.subheadline).foregroundStyle(.secondary)
            }
            if let stats = item.pricing?.stats {
                if let median = stats.soldMedian, let count = stats.soldCount, count > 0 {
                    row("Verified sold", "\(count) · median \(Fmt.money(median, currency: currency))")
                }
                if let median = stats.activeMedian, let count = stats.activeCount, count > 0 {
                    row("Active listings", "\(count) · median asking \(Fmt.money(median, currency: currency))")
                }
                if let trend = stats.trend { row("Price trend", trend.capitalized) }
                if let rarity = stats.rarity { row("Rarity", rarity) }
            }
            if let estimate = item.pricing?.aiEstimate {
                row("AI estimate (unverified)",
                    "\(Fmt.money(estimate.low, currency: currency)) – \(Fmt.money(estimate.high, currency: currency))")
            }
            Button(showComps ? "Hide comparisons" : "Show comparisons and sources") {
                withAnimation { showComps.toggle() }
            }
            .font(.subheadline.weight(.medium))
            if showComps { comps }
        }
    }

    private func basisPill(_ rec: Recommendation) -> some View {
        switch rec.basis {
        case "verified_sold": return Pill(text: "Verified sales", color: Theme.positive)
        case "depop_prediction": return Pill(text: "Depop sales data", color: Theme.positive)
        case "active_listings": return Pill(text: "From active listings", color: Theme.caution)
        default: return Pill(text: "AI estimate", color: Theme.caution)
        }
    }

    private func tier(_ title: String, _ price: Double, profit: Double?) -> some View {
        let selected = item.price(marketplace) == price
        return Button { onPick(price) } label: {
            VStack(spacing: 4) {
                Text(title).font(.caption2.weight(.medium))
                Text(Fmt.money(price, currency: currency)).font(.headline)
                if let profit { Text("≈ \(Fmt.money(profit, currency: currency))").font(.caption2).foregroundStyle(.secondary) }
            }
            .frame(maxWidth: .infinity, minHeight: 72)
            .background(selected ? Color.primary.opacity(0.12) : Color(.tertiarySystemFill),
                        in: RoundedRectangle(cornerRadius: 12, style: .continuous))
            .overlay(RoundedRectangle(cornerRadius: 12, style: .continuous).stroke(Color.primary, lineWidth: selected ? 2 : 0))
        }
        .buttonStyle(.plain)
    }

    private func row(_ label: String, _ value: String) -> some View {
        HStack {
            Text(label).foregroundStyle(.secondary)
            Spacer()
            Text(value)
        }
        .font(.footnote)
    }

    @ViewBuilder
    private var comps: some View {
        let pricing = item.pricing
        if let sold = pricing?.soldComps, !sold.isEmpty {
            Text("Sold (verified by eBay)").font(.subheadline.weight(.semibold))
            ForEach(sold) { compRow($0) }
        }
        if let similar = pricing?.depop?.similarSold, !similar.isEmpty {
            Text("Similar sold on Depop (verified)").font(.subheadline.weight(.semibold))
            ForEach(similar) { compRow($0) }
        }
        if let active = pricing?.activeComps, !active.isEmpty {
            Text("Currently listed on eBay (asking prices)").font(.subheadline.weight(.semibold))
            ForEach(active) { compRow($0) }
        }
        if let reasoning = pricing?.aiEstimate?.reasoning {
            Text("AI estimate reasoning (not sales data): \(reasoning)").font(.caption).foregroundStyle(.secondary)
        }
        ForEach(pricing?.notes ?? [], id: \.self) { note in
            Label(note, systemImage: "info.circle").font(.caption).foregroundStyle(.secondary)
        }
        if let links = pricing?.links {
            if let url = links.ebaySoldSearch.flatMap(URL.init(string:)) { Link("Open eBay sold search", destination: url).font(.footnote) }
            if let url = links.depopSearch.flatMap(URL.init(string:)) { Link("Open Depop search", destination: url).font(.footnote) }
        }
    }

    private func compRow(_ comp: Comp) -> some View {
        HStack(alignment: .top) {
            VStack(alignment: .leading, spacing: 2) {
                if let url = comp.url.flatMap(URL.init(string:)) {
                    Link(comp.title ?? "View listing", destination: url).font(.footnote).multilineTextAlignment(.leading)
                } else {
                    Text(comp.title ?? [comp.brand, comp.condition?.titleFromSnake].compactMap { $0 }.joined(separator: " · "))
                        .font(.footnote)
                }
                if comp.match == "exact" { Text("Exact match").font(.caption2).foregroundStyle(Theme.positive) }
            }
            Spacer()
            Text(Fmt.money(comp.price, currency: comp.currency ?? currency)).font(.footnote.weight(.semibold))
        }
    }
}
