import SwiftUI

/// Sold items with per-sale profit. Estimated and confirmed profit are labelled separately.
struct SalesView: View {
    @EnvironmentObject private var app: AppState
    @State private var sold: [Item] = []
    @State private var summary: Dashboard?
    @State private var range: DateRange = .month
    @State private var from = Calendar.current.date(byAdding: .month, value: -1, to: Date()) ?? Date()
    @State private var to = Date()
    @State private var error: String?
    @State private var loading = false

    var body: some View {
        NavigationStack {
            List {
                Section {
                    RangePicker(range: $range, from: $from, to: $to)
                        .listRowBackground(Color.clear)
                        .listRowInsets(EdgeInsets(top: 4, leading: 0, bottom: 4, trailing: 0))
                }
                if let error { Section { ErrorBanner(message: error) } }
                if let s = summary {
                    Section("Summary") {
                        LabeledContent("Revenue", value: money(s.revenue))
                        LabeledContent("Confirmed profit", value: money(s.netProfitConfirmed))
                        if s.netProfitEstimated != 0 {
                            LabeledContent("Estimated profit (fees not final)", value: money(s.netProfitEstimated))
                        }
                        LabeledContent("Marketplace fees", value: money(s.marketplaceFees))
                        LabeledContent("Shipping", value: money(s.shippingExpenses))
                        LabeledContent("Cost of goods", value: money(s.costOfGoods))
                    }
                }
                Section("\(filtered.count) sale\(filtered.count == 1 ? "" : "s")") {
                    if filtered.isEmpty && !loading {
                        ContentUnavailableView("No sales in this period", systemImage: "bag",
                                               description: Text("Sales appear here automatically when an item sells."))
                    }
                    ForEach(filtered) { item in
                        NavigationLink(value: item.id) { row(item) }
                    }
                }
            }
            .navigationTitle("Sales")
            .navigationDestination(for: String.self) { id in ItemDetailView(itemID: id) }
            .refreshable { await load() }
            .task(id: "\(range.rawValue)|\(from)|\(to)|\(app.inventoryVersion)") { await load() }
        }
    }

    private func money(_ v: Double?) -> String { Fmt.money(v, currency: app.currency) }

    private var filtered: [Item] {
        let (start, end) = range.bounds(customFrom: from, customTo: to)
        return sold.filter { item in
            guard let date = Fmt.date(item.soldAt) else { return false }
            if let start, date < start { return false }
            if let end, date >= end { return false }
            return true
        }
    }

    private func row(_ item: Item) -> some View {
        HStack(spacing: 12) {
            Thumb(url: item.cover?.url, size: 52)
            VStack(alignment: .leading, spacing: 3) {
                Text(item.displayName).font(.subheadline.weight(.semibold)).lineLimit(1)
                Text("\(Marketplace(rawValue: item.soldPlatform ?? "")?.name ?? "Sold") · \(Fmt.shortDate(item.soldAt))")
                    .font(.caption).foregroundStyle(.secondary)
            }
            Spacer()
            VStack(alignment: .trailing, spacing: 3) {
                Text(money(item.soldPrice)).font(.subheadline.weight(.semibold))
                if let profit = item.profit {
                    Text("\(profit.estimated ? "≈ " : "")\(money(profit.amount)) profit")
                        .font(.caption)
                        .foregroundStyle(profit.estimated ? Theme.caution : (profit.amount >= 0 ? Theme.positive : Theme.negative))
                }
            }
        }
    }

    private func load() async {
        guard app.isConfigured else { return }
        loading = true
        defer { loading = false }
        let (start, end) = range.bounds(customFrom: from, customTo: to)
        do {
            async let items = APIClient.shared.items(status: "sold", sort: "sold")
            async let dash = APIClient.shared.dashboard(from: start, to: end)
            sold = try await items
            summary = try await dash
            error = nil
        } catch is CancellationError {
        } catch {
            self.error = error.localizedDescription
        }
    }
}
