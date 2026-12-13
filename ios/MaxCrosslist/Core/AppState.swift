import SwiftUI
import UIKit
import UserNotifications

enum AppTab: Hashable { case dashboard, inventory, create, sales, settings }

/// App-wide state: server connection, marketplace status and saved preferences.
@MainActor
final class AppState: ObservableObject {
    @Published var tab: AppTab = .dashboard
    @Published var isConfigured = ServerConfig.isSet
    @Published var integrations: [IntegrationStatus] = []
    @Published var depopTaxonomyLoaded = false
    @Published var ai: AIStatus?
    @Published var settings: [String: Any] = [:]
    @Published var aiModels: [String: String] = [:]
    @Published var pushConfigured = false
    @Published var inventoryVersion = 0          // bump to make lists reload
    @Published var resumeItemID: String?         // an item to reopen in the Create flow
    @Published var sharedPhotoCount = 0
    @Published var banner: String?

    func refresh() async {
        isConfigured = ServerConfig.isSet
        guard isConfigured else { return }
        if let status = try? await APIClient.shared.integrations() {
            integrations = status.integrations
            ai = status.ai
            depopTaxonomyLoaded = status.depopTaxonomyLoaded ?? false
        }
        await loadSettings()
        sharedPhotoCount = SharedInbox.pending().count
    }

    func loadSettings() async {
        guard let raw = try? await APIClient.shared.raw("GET", "/v1/settings", body: nil) else { return }
        apply(raw)
    }

    private func apply(_ raw: [String: Any]) {
        settings = raw["settings"] as? [String: Any] ?? settings
        aiModels = raw["ai_models"] as? [String: String] ?? aiModels
        pushConfigured = raw["push_configured"] as? Bool ?? pushConfigured
    }

    /// Save a partial settings change, for example `["ebay": ["best_offer_enabled": true]]`.
    func saveSettings(_ patch: [String: Any]) async throws {
        let body = try JSONSerialization.data(withJSONObject: patch)
        apply(try await APIClient.shared.raw("PUT", "/v1/settings", body: body))
    }

    func setting<T>(_ path: String, default fallback: T) -> T {
        var node: Any? = settings
        for key in path.split(separator: ".") { node = (node as? [String: Any])?[String(key)] }
        if let value = node as? T { return value }
        if T.self == Double.self, let n = node as? NSNumber { return n.doubleValue as! T }
        return fallback
    }

    var unit: String { setting("measurement_unit", default: "in") }
    var currency: String { setting("currency", default: "USD") }
    var preferredMarketplaces: [Marketplace] {
        let raw: [String] = setting("preferred_marketplaces", default: ["ebay", "depop"])
        return raw.compactMap(Marketplace.init(rawValue:))
    }

    func status(_ mp: Marketplace) -> IntegrationStatus? { integrations.first { $0.marketplace == mp.rawValue } }
    func isConnected(_ mp: Marketplace) -> Bool { status(mp)?.connected ?? false }

    func itemsChanged() { inventoryVersion += 1 }
}

// MARK: - Push notifications

final class AppDelegate: NSObject, UIApplicationDelegate, UNUserNotificationCenterDelegate {
    func application(_ application: UIApplication,
                     didFinishLaunchingWithOptions launchOptions: [UIApplication.LaunchOptionsKey: Any]? = nil) -> Bool {
        UNUserNotificationCenter.current().delegate = self
        return true
    }

    static func requestPush() {
        UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound, .badge]) { granted, _ in
            guard granted else { return }
            DispatchQueue.main.async { UIApplication.shared.registerForRemoteNotifications() }
        }
    }

    func application(_ application: UIApplication, didRegisterForRemoteNotificationsWithDeviceToken deviceToken: Data) {
        let token = deviceToken.map { String(format: "%02x", $0) }.joined()
        Task { try? await APIClient.shared.registerDevice(token: token) }
    }

    func application(_ application: UIApplication, didFailToRegisterForRemoteNotificationsWithError error: Error) {
        // Expected on the simulator and on builds without the push entitlement; sold alerts then
        // appear in the in-app activity log instead.
    }

    // Show sold / removal alerts even while the app is open.
    func userNotificationCenter(_ center: UNUserNotificationCenter, willPresent notification: UNNotification,
                                withCompletionHandler completionHandler: @escaping (UNNotificationPresentationOptions) -> Void) {
        completionHandler([.banner, .sound, .list])
    }
}

// MARK: - Photos handed over by the Share Sheet extension

enum SharedInbox {
    static let groupID = "group.com.maxcrosslist.app"

    static var folder: URL? {
        FileManager.default.containerURL(forSecurityApplicationGroupIdentifier: groupID)?
            .appendingPathComponent("Inbox", isDirectory: true)
    }

    static func pending() -> [URL] {
        guard let folder,
              let files = try? FileManager.default.contentsOfDirectory(at: folder, includingPropertiesForKeys: [.creationDateKey])
        else { return [] }
        return files.filter { $0.pathExtension.lowercased() == "jpg" }
            .sorted { $0.lastPathComponent < $1.lastPathComponent }
    }

    /// Loads and removes the shared photos.
    static func take() -> [UIImage] {
        let files = pending()
        let images = files.compactMap { UIImage(contentsOfFile: $0.path) }
        files.forEach { try? FileManager.default.removeItem(at: $0) }
        return images
    }
}
