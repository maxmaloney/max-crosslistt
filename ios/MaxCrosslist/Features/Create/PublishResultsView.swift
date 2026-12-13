import SwiftUI
import UIKit

/// Step 9: per-marketplace confirmation, with retry for failures and the manual flow where the API isn't available.
struct PublishResultsView: View {
    @EnvironmentObject private var app: AppState
    @ObservedObject var flow: CreateFlow
    @State private var manual: Marketplace?

    var body: some View {
        ScrollView {
            VStack(spacing: 16) {
                if let error = flow.error { ErrorBanner(message: error) }
                ForEach(flow.results) { result in resultCard(result) }
                if let item = flow.item, item.status == "active" {
                    Text("Added to inventory as \(item.sku). When it sells on one marketplace, the other listing is "
                         + "removed automatically where the API is connected.")
                        .font(.footnote).foregroundStyle(.secondary).multilineTextAlignment(.center)
                }
            }
            .padding(16)
        }
        .safeAreaInset(edge: .bottom) {
            VStack(spacing: 10) {
                Button {
                    app.itemsChanged()
                    flow.reset()
                } label: { Label("List Another Item", systemImage: "plus") }
                    .buttonStyle(PrimaryButtonStyle())
                Button("Back to review") { flow.step = .review }.font(.subheadline.weight(.medium))
            }
            .padding(16)
            .background(.bar)
        }
        .sheet(item: $manual) { mp in
            if let item = flow.item {
                ManualListingView(item: item, marketplace: mp) { updated in
                    flow.item = updated
                    if let index = flow.results.firstIndex(where: { $0.marketplace == mp.rawValue }) {
                        flow.results[index] = PublishResult(marketplace: mp.rawValue, ok: true, state: "active",
                                                            url: updated.listing(mp)?.url, error: nil, manual: true,
                                                            alreadyListed: false)
                    }
                    app.itemsChanged()
                }
            }
        }
    }

    private func resultCard(_ result: PublishResult) -> some View {
        let mp = Marketplace(rawValue: result.marketplace)
        return Card {
            HStack(spacing: 12) {
                Image(systemName: icon(result)).font(.title).foregroundStyle(color(result))
                VStack(alignment: .leading, spacing: 2) {
                    Text(mp?.name ?? result.marketplace).font(.headline)
                    Text(headline(result)).font(.subheadline).foregroundStyle(color(result))
                }
                Spacer()
                if flow.busy { ProgressView() }
            }
            if !result.ok, let error = result.error {
                Text(error).font(.footnote).foregroundStyle(.secondary)
            }
            if result.ok, let url = result.url.flatMap(URL.init(string:)) {
                Link(destination: url) { Label("View listing", systemImage: "arrow.up.right.square") }
                    .font(.subheadline.weight(.medium))
            }
            if let mp, !result.ok {
                if result.manual == true {
                    Button { manual = mp } label: { Label("List on \(mp.name) manually", systemImage: "doc.on.doc") }
                        .buttonStyle(SecondaryButtonStyle())
                } else if result.state == "invalid" {
                    Button("Fix in review") { flow.step = .review }.buttonStyle(SecondaryButtonStyle())
                } else {
                    // Retries only this marketplace; a listing that already succeeded is never posted twice.
                    Button { Task { await flow.crosslist(only: [mp]) } } label: { Label("Retry \(mp.name)", systemImage: "arrow.clockwise") }
                        .buttonStyle(SecondaryButtonStyle())
                        .disabled(flow.busy)
                }
            }
        }
    }

    private func headline(_ r: PublishResult) -> String {
        if r.ok { return r.alreadyListed == true ? "Already listed" : (r.manual == true ? "Listed manually" : "Published") }
        if r.manual == true { return "API not connected yet" }
        if r.state == "invalid" { return "Needs a fix before publishing" }
        if r.state == "publishing" { return "Still publishing" }
        return "Publishing failed"
    }

    private func icon(_ r: PublishResult) -> String {
        if r.ok { return "checkmark.circle.fill" }
        return r.manual == true ? "hand.point.up.left.fill" : "xmark.octagon.fill"
    }

    private func color(_ r: PublishResult) -> Color {
        if r.ok { return Theme.positive }
        return r.manual == true ? Theme.caution : Theme.negative
    }
}

/// Manual workflow used until a marketplace's API is approved: copy each field, open the marketplace, paste.
struct ManualListingView: View {
    let item: Item
    let marketplace: Marketplace
    var onListed: (Item) -> Void

    @EnvironmentObject private var app: AppState
    @Environment(\.dismiss) private var dismiss
    @Environment(\.openURL) private var openURL
    @State private var listingURL = ""
    @State private var error: String?
    @State private var saving = false
    @State private var savedPhotos = false

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    Text("Copy each part, then paste it into \(marketplace.name). Everything is already formatted "
                         + "with your measurements.")
                        .font(.subheadline).foregroundStyle(.secondary)
                    if let error { ErrorBanner(message: error) }

                    if let text = item.renderedText(marketplace) {
                        if marketplace == .ebay { CopyRow(label: "Title", value: text.title) }
                        CopyRow(label: marketplace == .depop ? "Description (title, measurements, text, hashtags)" : "Description",
                                value: text.description)
                    }
                    if let price = item.price(marketplace) {
                        CopyRow(label: "Price", value: Fmt.number(price))
                    }
                    ForEach(details.indices, id: \.self) { index in
                        CopyRow(label: details[index].0, value: details[index].1)
                    }

                    Button {
                        Task { await savePhotos() }
                    } label: { Label(savedPhotos ? "Photos saved to your library" : "Save photos to library", systemImage: "square.and.arrow.down") }
                        .buttonStyle(SecondaryButtonStyle())
                        .disabled(savedPhotos)

                    Button {
                        let fallback = marketplace == .ebay ? "https://www.ebay.com/sl/sell" : "https://www.depop.com/products/create/"
                        if let url = URL(string: app.status(marketplace)?.manualSellUrl ?? fallback) { openURL(url) }
                    } label: { Label("Open \(marketplace.name)", systemImage: "arrow.up.right.square") }
                        .buttonStyle(SecondaryButtonStyle())

                    Divider().padding(.vertical, 4)
                    Text("After posting").font(.headline)
                    TextField("Listing link (optional)", text: $listingURL)
                        .textFieldStyle(.roundedBorder).keyboardType(.URL)
                        .autocorrectionDisabled().textInputAutocapitalization(.never)
                    Text("Manually posted listings can't be removed automatically when the item sells elsewhere. "
                         + "You'll get an alert telling you to remove it.")
                        .font(.footnote).foregroundStyle(.secondary)
                    Button {
                        Task { await markListed() }
                    } label: { Label("I've Listed It", systemImage: "checkmark") }
                        .buttonStyle(PrimaryButtonStyle())
                        .disabled(saving)
                }
                .padding(16)
            }
            .navigationTitle("List on \(marketplace.name)")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .cancellationAction) { Button("Close") { dismiss() } } }
        }
    }

    private var details: [(String, String)] {
        var rows: [(String, String)] = []
        func add(_ label: String, _ value: String?) {
            if let value, !value.isEmpty { rows.append((label, value)) }
        }
        add("Brand", item.brand)
        add("Size", item.size)
        if marketplace == .ebay, let d = item.ebay {
            add("Category", d.categoryName)
            add("Condition", d.condition?.titleFromSnake)
            for key in (d.aspects ?? [:]).keys.sorted() where key != "Brand" && key != "Size" { add(key, d.aspects?[key]) }
        } else if let d = item.depop {
            add("Category", [d.department, d.productType].compactMap { $0 }.joined(separator: " › "))
            add("Condition", d.condition?.titleFromSnake)
            add("Color", d.colour?.joined(separator: ", "))
            add("Style", ((d.style ?? []) + (d.age ?? []) + (d.source ?? [])).joined(separator: ", "))
        }
        add("SKU", item.sku)
        return rows
    }

    private func savePhotos() async {
        for photo in item.photos ?? [] {
            if let image = await ImageCache.shared.image(for: photo.url) {
                UIImageWriteToSavedPhotosAlbum(image, nil, nil, nil)
            }
        }
        savedPhotos = true
        Haptics.success()
    }

    private func markListed() async {
        saving = true
        defer { saving = false }
        do {
            let updated = try await APIClient.shared.markListedManually(item.id, marketplace: marketplace, url: listingURL)
            Haptics.success()
            onListed(updated)
            dismiss()
        } catch { self.error = error.localizedDescription }
    }
}
