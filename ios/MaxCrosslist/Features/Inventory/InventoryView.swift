import SwiftUI

struct InventoryView: View {
    @EnvironmentObject private var app: AppState
    @State private var items: [Item] = []
    @State private var search = ""
    @State private var status: String? = nil
    @State private var sort = "newest"
    @State private var loading = false
    @State private var error: String?

    private let filters: [(String?, String)] = [(nil, "All"), ("draft", "Drafts"), ("ready", "Ready to List"),
                                                ("active", "Active"), ("sold", "Sold"), ("unlisted", "Unlisted"),
                                                ("failed", "Failed")]
    private let sorts: [(String, String)] = [("newest", "Newest"), ("oldest", "Oldest"), ("name", "Name"),
                                             ("brand", "Brand"), ("listed", "Recently listed"),
                                             ("price_high", "Price: high to low"), ("price_low", "Price: low to high")]

    var body: some View {
        NavigationStack {
            List {
                Section {
                    ScrollView(.horizontal, showsIndicators: false) {
                        HStack(spacing: 8) {
                            ForEach(filters.indices, id: \.self) { index in
                                let filter = filters[index]
                                Button {
                                    status = filter.0
                                    Haptics.tap()
                                } label: {
                                    Text(filter.1).font(.subheadline.weight(.medium))
                                        .padding(.horizontal, 14).padding(.vertical, 8)
                                        .foregroundStyle(status == filter.0 ? Color(.systemBackground) : Color.primary)
                                        .background(status == filter.0 ? Color.primary : Color(.tertiarySystemFill), in: Capsule())
                                }
                                .buttonStyle(.plain)
                            }
                        }
                    }
                    .listRowInsets(EdgeInsets(top: 8, leading: 16, bottom: 8, trailing: 0))
                    .listRowBackground(Color.clear)
                }
                if let error { Section { ErrorBanner(message: error) } }
                Section {
                    if items.isEmpty && !loading {
                        ContentUnavailableView("No items", systemImage: "tray",
                                               description: Text(search.isEmpty ? "Items you create appear here." : "Nothing matches your search."))
                    }
                    ForEach(items) { item in
                        NavigationLink(value: item.id) { ItemRow(item: item, currency: app.currency) }
                    }
                }
            }
            .listStyle(.insetGrouped)
            .navigationTitle("Inventory")
            .navigationDestination(for: String.self) { id in ItemDetailView(itemID: id) }
            .searchable(text: $search, prompt: "Name, brand, SKU, location")
            .toolbar {
                ToolbarItem(placement: .primaryAction) {
                    Menu {
                        Picker("Sort", selection: $sort) {
                            ForEach(sorts.indices, id: \.self) { index in
                                Text(sorts[index].1).tag(sorts[index].0)
                            }
                        }
                    } label: { Image(systemName: "arrow.up.arrow.down") }
                }
            }
            .overlay { if loading && items.isEmpty { ProgressView() } }
            .refreshable { await load() }
            .task(id: "\(status ?? "all")|\(sort)|\(search)|\(app.inventoryVersion)") {
                if !search.isEmpty { try? await Task.sleep(nanoseconds: 300_000_000) }  // debounce typing
                if Task.isCancelled { return }
                await load()
            }
        }
    }

    private func load() async {
        guard app.isConfigured else { return }
        loading = true
        defer { loading = false }
        do {
            items = try await APIClient.shared.items(status: status, search: search, sort: sort)
            error = nil
        } catch is CancellationError {
        } catch {
            self.error = error.localizedDescription
        }
    }
}

struct ItemRow: View {
    let item: Item
    let currency: String

    var body: some View {
        HStack(spacing: 12) {
            Thumb(url: item.cover?.url, size: 60)
            VStack(alignment: .leading, spacing: 4) {
                Text(item.displayName).font(.subheadline.weight(.semibold)).lineLimit(2)
                Text([item.brand, item.size, item.sku].compactMap { $0 }.joined(separator: " · "))
                    .font(.caption).foregroundStyle(.secondary).lineLimit(1)
                HStack(spacing: 6) {
                    StatusPill(status: item.status)
                    ForEach(item.listings ?? []) { listing in
                        if listing.isLive || listing.state == "sold" {
                            Text(Marketplace(rawValue: listing.marketplace)?.name ?? listing.marketplace)
                                .font(.caption2).foregroundStyle(listing.state == "delist_failed" ? Theme.negative : .secondary)
                        }
                    }
                }
            }
            Spacer()
            VStack(alignment: .trailing, spacing: 4) {
                Text(Fmt.money(item.listPrice, currency: currency)).font(.subheadline.weight(.semibold))
                if let days = item.daysListed, item.status == "active" {
                    Text("\(days)d").font(.caption).foregroundStyle(.secondary)
                }
            }
        }
        .padding(.vertical, 2)
    }
}
