import Charts
import SwiftUI

enum DateRange: String, CaseIterable, Identifiable {
    case day = "Day", week = "Week", month = "Month", year = "Year", all = "All", custom = "Custom"
    var id: String { rawValue }

    func bounds(customFrom: Date, customTo: Date) -> (Date?, Date?) {
        let cal = Calendar.current
        let now = Date()
        switch self {
        case .day: return (cal.startOfDay(for: now), nil)
        case .week: return (cal.date(byAdding: .day, value: -7, to: now), nil)
        case .month: return (cal.date(byAdding: .month, value: -1, to: now), nil)
        case .year: return (cal.date(byAdding: .year, value: -1, to: now), nil)
        case .all: return (nil, nil)
        case .custom:
            let end = cal.date(byAdding: .day, value: 1, to: cal.startOfDay(for: customTo))
            return (cal.startOfDay(for: customFrom), end)
        }
    }
}

struct RangePicker: View {
    @Binding var range: DateRange
    @Binding var from: Date
    @Binding var to: Date

    var body: some View {
        VStack(spacing: 10) {
            Picker("Range", selection: $range) {
                ForEach(DateRange.allCases) { Text($0.rawValue).tag($0) }
            }
            .pickerStyle(.segmented)
            if range == .custom {
                HStack {
                    DatePicker("From", selection: $from, in: ...to, displayedComponents: .date).labelsHidden()
                    Text("to").foregroundStyle(.secondary)
                    DatePicker("To", selection: $to, in: from..., displayedComponents: .date).labelsHidden()
                    Spacer()
                }
            }
        }
    }
}

struct StatTile: View {
    let title: String
    let value: String
    var note: String? = nil

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(title).font(.caption).foregroundStyle(.secondary)
            Text(value).font(.title3.weight(.bold)).minimumScaleFactor(0.7).lineLimit(1)
            if let note { Text(note).font(.caption2).foregroundStyle(.secondary) }
        }
        .padding(14)
        .frame(maxWidth: .infinity, minHeight: 84, alignment: .topLeading)
        .background(Theme.card, in: RoundedRectangle(cornerRadius: Theme.corner, style: .continuous))
    }
}

struct DashboardView: View {
    @EnvironmentObject private var app: AppState
    @State private var data: Dashboard?
    @State private var range: DateRange = .month
    @State private var from = Calendar.current.date(byAdding: .month, value: -1, to: Date()) ?? Date()
    @State private var to = Date()
    @State private var error: String?

    private let grid = [GridItem(.flexible(), spacing: 10), GridItem(.flexible(), spacing: 10)]

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(spacing: 14) {
                    if !app.isConfigured { setupCard }
                    if let error { ErrorBanner(message: error) }
                    RangePicker(range: $range, from: $from, to: $to)
                    if let d = data {
                        attention(d)
                        LazyVGrid(columns: grid, spacing: 10) {
                            StatTile(title: "Revenue", value: money(d.revenue))
                            StatTile(title: "Net profit", value: money(d.netProfit),
                                     note: d.netProfitEstimated != 0
                                        ? "\(money(d.netProfitConfirmed)) confirmed · \(money(d.netProfitEstimated)) estimated" : "All confirmed")
                            StatTile(title: "Sold", value: "\(d.soldCount)")
                            StatTile(title: "Active listings", value: "\(d.activeCount)")
                            StatTile(title: "Average sale", value: money(d.averageSalePrice))
                            StatTile(title: "Average time to sell",
                                     value: d.averageDaysToSell.map { "\(Fmt.number($0)) days" } ?? "–")
                            StatTile(title: "Inventory value", value: money(d.inventoryValue),
                                     note: d.inventoryCost.map { "Cost \(money($0))" })
                            StatTile(title: "Marketplace fees", value: money(d.marketplaceFees))
                            StatTile(title: "Shipping", value: money(d.shippingExpenses))
                            StatTile(title: "Cost of goods", value: money(d.costOfGoods))
                        }
                        if !d.monthly.isEmpty { monthlyChart(d) }
                        if !d.byPlatform.isEmpty { platformCard(d) }
                        if !d.topBrands.isEmpty { brandCard(d) }
                    } else if app.isConfigured && error == nil {
                        ProgressView().padding(40)
                    }
                }
                .padding(16)
            }
            .background(Theme.background)
            .navigationTitle("Dashboard")
            .refreshable { await load() }
            .task(id: "\(range.rawValue)|\(from)|\(to)|\(app.inventoryVersion)|\(app.isConfigured)") { await load() }
        }
    }

    private func money(_ v: Double) -> String { Fmt.money(v, currency: data?.currency ?? app.currency) }

    private var setupCard: some View {
        Card {
            Text("Welcome to Max Crosslist").font(.headline)
            Text("Connect the app to your server to get started.").font(.subheadline).foregroundStyle(.secondary)
            Button("Open Settings") { app.tab = .settings }.buttonStyle(SecondaryButtonStyle())
        }
    }

    @ViewBuilder
    private func attention(_ d: Dashboard) -> some View {
        if let list = d.needsAttention, !list.isEmpty {
            Card {
                Label("Needs attention", systemImage: "exclamationmark.triangle.fill")
                    .font(.headline).foregroundStyle(Theme.negative)
                ForEach(list) { entry in
                    NavigationLink {
                        ItemDetailView(itemID: entry.itemId)
                    } label: {
                        VStack(alignment: .leading, spacing: 2) {
                            Text("\(Marketplace(rawValue: entry.marketplace)?.name ?? entry.marketplace): "
                                 + (entry.state == "delist_failed" ? "still listed after selling elsewhere" : "publishing failed"))
                                .font(.subheadline.weight(.medium))
                            if let message = entry.error { Text(message).font(.caption).foregroundStyle(.secondary).lineLimit(2) }
                        }
                    }
                }
            }
        }
    }

    private func monthlyChart(_ d: Dashboard) -> some View {
        Card {
            Text("Monthly sales and profit").font(.headline)
            Chart(d.monthly) { month in
                BarMark(x: .value("Month", month.month), y: .value("Revenue", month.revenue))
                    .foregroundStyle(Color.primary.opacity(0.85))
                    .position(by: .value("Type", "Revenue"))
                BarMark(x: .value("Month", month.month), y: .value("Profit", month.profit))
                    .foregroundStyle(Color.secondary.opacity(0.6))
                    .position(by: .value("Type", "Profit"))
            }
            .frame(height: 180)
            HStack(spacing: 16) {
                Label("Revenue", systemImage: "square.fill").foregroundStyle(Color.primary.opacity(0.85))
                Label("Profit", systemImage: "square.fill").foregroundStyle(Color.secondary.opacity(0.6))
            }
            .font(.caption)
        }
    }

    private func platformCard(_ d: Dashboard) -> some View {
        Card {
            Text("Sales by platform").font(.headline)
            ForEach(d.byPlatform) { p in
                HStack {
                    Text(Marketplace(rawValue: p.marketplace)?.name ?? p.marketplace.capitalized)
                    Spacer()
                    Text("\(p.sales) sold · \(money(p.revenue))").foregroundStyle(.secondary)
                }
                .font(.subheadline)
            }
        }
    }

    private func brandCard(_ d: Dashboard) -> some View {
        Card {
            Text("Best-selling brands").font(.headline)
            ForEach(d.topBrands) { b in
                HStack {
                    Text(b.brand)
                    Spacer()
                    Text("\(b.sales) sold · \(money(b.revenue))").foregroundStyle(.secondary)
                }
                .font(.subheadline)
            }
        }
    }

    private func load() async {
        guard app.isConfigured else { return }
        let (start, end) = range.bounds(customFrom: from, customTo: to)
        do {
            data = try await APIClient.shared.dashboard(from: start, to: end)
            error = nil
        } catch is CancellationError {
        } catch {
            self.error = error.localizedDescription
        }
    }
}
