import SwiftUI

struct ItemDetailView: View {
    let itemID: String

    @EnvironmentObject private var app: AppState
    @Environment(\.dismiss) private var dismiss
    @State private var item: Item?
    @State private var error: String?
    @State private var busy = false
    @State private var manual: Marketplace?
    @State private var showSold = false
    @State private var confirmDelete = false
    // editable fields
    @State private var name = ""
    @State private var brand = ""
    @State private var size = ""
    @State private var cost = ""
    @State private var location = ""
    @State private var notes = ""
    @State private var fees = ""
    @State private var shipping = ""
    @State private var feesConfirmed = false

    var body: some View {
        Group {
            if let item {
                content(item)
            } else if let error {
                ErrorBanner(message: error).padding()
            } else {
                ProgressView()
            }
        }
        .navigationTitle(item?.sku ?? "Item")
        .navigationBarTitleDisplayMode(.inline)
        .task { await load() }
    }

    private func content(_ item: Item) -> some View {
        Form {
            if let error { Section { ErrorBanner(message: error) } }
            Section {
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack(spacing: 8) { ForEach(item.photos ?? []) { Thumb(url: $0.url, size: 110) } }
                }
                HStack {
                    StatusPill(status: item.status)
                    Spacer()
                    if let profit = item.profit {
                        Text("\(profit.estimated ? "Est. profit" : "Net profit") \(Fmt.money(profit.amount, currency: app.currency))")
                            .font(.subheadline.weight(.semibold))
                            .foregroundStyle(profit.amount >= 0 ? Theme.positive : Theme.negative)
                    }
                }
                if item.soldAt == nil {
                    Button {
                        app.resumeItemID = item.id
                        app.tab = .create
                    } label: {
                        Label(item.status == "draft" ? "Continue Listing" : "Review, Edit and Crosslist", systemImage: "square.and.pencil")
                    }
                }
            }

            Section("Marketplaces") {
                ForEach(Marketplace.allCases) { mp in listingRow(item, mp) }
            }

            Section("Details") {
                field("Name", $name)
                field("Brand", $brand)
                field("Size", $size)
                field("Purchase cost", $cost, numeric: true)
                field("Storage location", $location)
                TextField("Notes", text: $notes, axis: .vertical)
                if let m = item.measurements, !m.skipped {
                    ForEach(m.values ?? [], id: \.self) { value in
                        LabeledContent(value.name, value: Fmt.number(value.value) + (m.unit == "cm" ? " cm" : "\""))
                    }
                }
                LabeledContent("Listed", value: Fmt.shortDate(item.listedAt))
                if let days = item.daysListed { LabeledContent("Days listed", value: "\(days)") }
            }

            if item.soldAt != nil {
                Section {
                    LabeledContent("Sold on", value: Marketplace(rawValue: item.soldPlatform ?? "")?.name ?? "–")
                    LabeledContent("Sold price", value: Fmt.money(item.soldPrice, currency: app.currency))
                    LabeledContent("Sold date", value: Fmt.shortDate(item.soldAt))
                    field("Marketplace fees", $fees, numeric: true)
                    field("Shipping cost", $shipping, numeric: true)
                    Toggle("Fees and shipping are final", isOn: $feesConfirmed)
                } header: { Text("Sale") } footer: {
                    Text("Until these are final, profit is shown as an estimate.")
                }
            }

            Section {
                Button("Save Changes") { Task { await save(item) } }.disabled(busy)
                if item.soldAt == nil {
                    Button("Mark as Sold") { showSold = true }
                }
                Button("Duplicate") {
                    Task {
                        await run { _ = try await APIClient.shared.duplicate(item.id) }
                        app.itemsChanged()
                    }
                }
                Button("Delete Item", role: .destructive) { confirmDelete = true }
            }
        }
        .overlay { if busy { ProgressView().controlSize(.large) } }
        .sheet(item: $manual) { mp in
            ManualListingView(item: item, marketplace: mp) { updated in
                apply(updated)
                app.itemsChanged()
            }
        }
        .sheet(isPresented: $showSold) {
            MarkSoldSheet(item: item) { updated in
                apply(updated)
                app.itemsChanged()
            }
        }
        .confirmationDialog("Delete this item and its photos?", isPresented: $confirmDelete, titleVisibility: .visible) {
            Button("Delete", role: .destructive) {
                Task {
                    do {
                        try await APIClient.shared.delete(item.id)
                        app.itemsChanged()
                        dismiss()
                    } catch { self.error = error.localizedDescription }
                }
            }
        }
    }

    private func field(_ label: String, _ text: Binding<String>, numeric: Bool = false) -> some View {
        HStack {
            Text(label)
            Spacer()
            TextField("–", text: text)
                .multilineTextAlignment(.trailing)
                .keyboardType(numeric ? .decimalPad : .default)
                .foregroundStyle(.secondary)
        }
    }

    @ViewBuilder
    private func listingRow(_ item: Item, _ mp: Marketplace) -> some View {
        let listing = item.listing(mp)
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                Text(mp.name).font(.headline)
                Spacer()
                if let listing {
                    StatusPill(status: listing.state)
                    if listing.mode == "manual" { Pill(text: "Manual") }
                } else {
                    Pill(text: "Not listed")
                }
            }
            if let message = listing?.error { Text(message).font(.footnote).foregroundStyle(Theme.negative) }
            if let url = listing?.url.flatMap(URL.init(string:)) {
                Link(destination: url) { Label("Open listing", systemImage: "arrow.up.right.square") }.font(.subheadline)
            }
            HStack(spacing: 10) {
                if item.soldAt == nil, listing == nil || listing?.state == "failed" || listing?.state == "ended" {
                    if app.isConnected(mp) {
                        Button(listing?.state == "failed" ? "Retry" : "Publish") { Task { await publish(item, mp) } }
                    } else if item.renderedText(mp) != nil {
                        Button("List manually") { manual = mp }
                    }
                }
                if let listing, listing.state == "active" || listing.state == "delist_failed" {
                    Button(listing.mode == "manual" ? "Mark removed" : (listing.state == "delist_failed" ? "Retry removal" : "Unlist"),
                           role: .destructive) { Task { await unlist(item, mp) } }
                }
            }
            .buttonStyle(.bordered)
            .disabled(busy)
        }
        .padding(.vertical, 4)
    }

    // MARK: Actions

    private func apply(_ updated: Item) {
        item = updated
        name = updated.name ?? ""
        brand = updated.brand ?? ""
        size = updated.size ?? ""
        cost = updated.purchaseCost.map(Fmt.number) ?? ""
        location = updated.storageLocation ?? ""
        notes = updated.notes ?? ""
        fees = updated.fees.map(Fmt.number) ?? ""
        shipping = updated.shippingCost.map(Fmt.number) ?? ""
        feesConfirmed = updated.feesConfirmed ?? false
    }

    private func load() async {
        do { apply(try await APIClient.shared.item(itemID)) } catch { self.error = error.localizedDescription }
    }

    private func run(_ work: () async throws -> Void) async {
        busy = true
        error = nil
        defer { busy = false }
        do {
            try await work()
            Haptics.success()
        } catch {
            self.error = error.localizedDescription
            Haptics.error()
        }
    }

    private func number(_ text: String) -> Any {
        guard let v = Double(text.replacingOccurrences(of: ",", with: ".")), v.isFinite else { return NSNull() }
        return v
    }

    private func save(_ item: Item) async {
        var patch: [String: Any] = ["name": name, "brand": brand, "size": size, "storage_location": location,
                                    "notes": notes, "purchase_cost": number(cost)]
        if item.soldAt != nil {
            patch["fees"] = number(fees)
            patch["shipping_cost"] = number(shipping)
            patch["fees_confirmed"] = feesConfirmed
        }
        await run { apply(try await APIClient.shared.patch(item.id, patch)) }
        app.itemsChanged()
    }

    private func publish(_ item: Item, _ mp: Marketplace) async {
        await run {
            let response = try await APIClient.shared.publish(item.id, to: [mp])
            apply(response.item)
            if let failed = response.results.first(where: { !$0.ok }) {
                throw APIError(message: failed.error ?? "Publishing failed.", status: 400)
            }
        }
        app.itemsChanged()
    }

    private func unlist(_ item: Item, _ mp: Marketplace) async {
        await run {
            let response = try await APIClient.shared.unlist(item.id, from: [mp])
            apply(response.item)
            if let failed = response.results.first(where: { !$0.ok }) {
                throw APIError(message: failed.error ?? "Could not remove the listing.", status: 400)
            }
        }
        app.itemsChanged()
    }
}

struct MarkSoldSheet: View {
    let item: Item
    var onDone: (Item) -> Void

    @Environment(\.dismiss) private var dismiss
    @State private var marketplace: Marketplace = .ebay
    @State private var price = ""
    @State private var fees = ""
    @State private var shipping = ""
    @State private var error: String?
    @State private var saving = false

    var body: some View {
        NavigationStack {
            Form {
                if let error { ErrorBanner(message: error) }
                Picker("Sold on", selection: $marketplace) {
                    ForEach(Marketplace.allCases) { Text($0.name).tag($0) }
                }
                TextField("Sold price", text: $price).keyboardType(.decimalPad)
                TextField("Marketplace fees (optional)", text: $fees).keyboardType(.decimalPad)
                TextField("Shipping cost (optional)", text: $shipping).keyboardType(.decimalPad)
                Section {
                    Text("Use this for sales the server can't see, such as a manually posted listing. Listings on the "
                         + "other marketplace are removed automatically where the API is connected.")
                        .font(.footnote).foregroundStyle(.secondary)
                }
            }
            .navigationTitle("Mark as Sold")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Save") { Task { await save() } }.disabled(saving || Fmt.parseNumber(price) == nil)
                }
            }
            .onAppear {
                price = item.price(marketplace).map(Fmt.number) ?? ""
                if let live = item.listings?.first(where: { $0.isLive }), let mp = Marketplace(rawValue: live.marketplace) {
                    marketplace = mp
                }
            }
        }
    }

    private func save() async {
        guard let amount = Fmt.parseNumber(price) else { return }
        saving = true
        defer { saving = false }
        do {
            let updated = try await APIClient.shared.markSold(item.id, marketplace: marketplace, price: amount,
                                                             fees: Fmt.parseNumber(fees), shipping: Fmt.parseNumber(shipping))
            Haptics.success()
            onDone(updated)
            dismiss()
        } catch { self.error = error.localizedDescription }
    }
}
