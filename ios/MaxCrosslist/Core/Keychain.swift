import Foundation
import Security

/// The server address and app token live in the iOS Keychain, never in source code or UserDefaults.
enum Keychain {
    private static let service = "com.maxcrosslist.app"

    static func set(_ value: String, for key: String) {
        let base: [String: Any] = [kSecClass as String: kSecClassGenericPassword,
                                   kSecAttrService as String: service,
                                   kSecAttrAccount as String: key]
        SecItemDelete(base as CFDictionary)
        guard !value.isEmpty else { return }
        var add = base
        add[kSecValueData as String] = Data(value.utf8)
        add[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlock
        SecItemAdd(add as CFDictionary, nil)
    }

    static func get(_ key: String) -> String {
        let query: [String: Any] = [kSecClass as String: kSecClassGenericPassword,
                                    kSecAttrService as String: service,
                                    kSecAttrAccount as String: key,
                                    kSecReturnData as String: true,
                                    kSecMatchLimit as String: kSecMatchLimitOne]
        var out: AnyObject?
        guard SecItemCopyMatching(query as CFDictionary, &out) == errSecSuccess, let data = out as? Data else { return "" }
        return String(data: data, encoding: .utf8) ?? ""
    }
}

struct ServerConfig {
    static var baseURL: String {
        get { Keychain.get("server_url") }
        set { Keychain.set(newValue.trimmingCharacters(in: .whitespacesAndNewlines)
            .trimmingCharacters(in: CharacterSet(charactersIn: "/")), for: "server_url") }
    }

    static var token: String {
        get { Keychain.get("app_token") }
        set { Keychain.set(newValue.trimmingCharacters(in: .whitespacesAndNewlines), for: "app_token") }
    }

    static var isSet: Bool { URL(string: baseURL)?.scheme != nil && !token.isEmpty }
}
