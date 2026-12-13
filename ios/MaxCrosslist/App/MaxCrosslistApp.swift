import SwiftUI

@main
struct MaxCrosslistApp: App {
    @UIApplicationDelegateAdaptor(AppDelegate.self) private var delegate
    @StateObject private var app = AppState()
    @Environment(\.scenePhase) private var scenePhase

    var body: some Scene {
        WindowGroup {
            RootView()
                .environmentObject(app)
                .tint(.primary)
                .task { await app.refresh() }
                .onChange(of: scenePhase) { _, phase in
                    // Coming back to the app: pick up sales and listings the server handled meanwhile.
                    if phase == .active {
                        Task {
                            await app.refresh()
                            app.itemsChanged()
                        }
                    }
                }
        }
    }
}

struct RootView: View {
    @EnvironmentObject private var app: AppState

    var body: some View {
        VStack(spacing: 0) {
            // Every tab stays alive so a half-finished listing survives switching tabs.
            ZStack {
                DashboardView().tabVisible(app.tab == .dashboard)
                InventoryView().tabVisible(app.tab == .inventory)
                CreateView().tabVisible(app.tab == .create)
                SalesView().tabVisible(app.tab == .sales)
                SettingsView().tabVisible(app.tab == .settings)
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            TabBar(selection: $app.tab)
        }
        .ignoresSafeArea(.keyboard, edges: .bottom)
    }
}

private extension View {
    func tabVisible(_ visible: Bool) -> some View {
        opacity(visible ? 1 : 0).allowsHitTesting(visible).accessibilityHidden(!visible)
    }
}

/// Five tabs with Create Listing as the prominent centre button.
struct TabBar: View {
    @Binding var selection: AppTab

    var body: some View {
        HStack(alignment: .bottom, spacing: 0) {
            item(.dashboard, "Dashboard", "chart.bar.fill")
            item(.inventory, "Inventory", "shippingbox.fill")
            Button {
                Haptics.tap()
                withAnimation(.snappy) { selection = .create }
            } label: {
                VStack(spacing: 4) {
                    Image(systemName: "plus")
                        .font(.title2.weight(.bold))
                        .foregroundStyle(Color(.systemBackground))
                        .frame(width: 58, height: 58)
                        .background(Color.primary, in: Circle())
                        .shadow(color: .black.opacity(0.2), radius: 6, y: 3)
                        .offset(y: -10)
                    Text("Create Listing").font(.caption2.weight(.semibold)).offset(y: -8)
                }
                .frame(maxWidth: .infinity)
            }
            .buttonStyle(.plain)
            .accessibilityLabel("Create Listing")
            item(.sales, "Sales", "dollarsign.circle.fill")
            item(.settings, "Settings", "gearshape.fill")
        }
        .padding(.top, 8)
        .padding(.horizontal, 4)
        .background(.bar)
        .overlay(alignment: .top) { Divider() }
    }

    private func item(_ tab: AppTab, _ title: String, _ icon: String) -> some View {
        Button {
            Haptics.tap()
            selection = tab
        } label: {
            VStack(spacing: 4) {
                Image(systemName: icon).font(.system(size: 20))
                Text(title).font(.caption2)
            }
            .frame(maxWidth: .infinity, minHeight: 44)
            .foregroundStyle(selection == tab ? Color.primary : Color.secondary)
        }
        .buttonStyle(.plain)
    }
}
