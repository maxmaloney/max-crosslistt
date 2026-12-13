import AuthenticationServices
import SwiftUI
import UniformTypeIdentifiers

struct SettingsView: View {
    @EnvironmentObject private var app: AppState
    @Environment(\.webAuthenticationSession) private var webAuth
    @State private var serverURL = ServerConfig.baseURL
    @State private var token = ServerConfig.token
    @State private var message: String?
    @State private var messageIsError = false
    @State private var busy = false
    @State private var importingTaxonomy = false

    var body: some View {
        NavigationStack {
            Form {
                if let message {
                    Section {
                        Label(message, systemImage: messageIsError ? "exclamationmark.triangle.fill" : "checkmark.circle.fill")
                            .foregroundStyle(messageIsError ? Theme.negative : Theme.positive).font(.subheadline)
                    }
                }
                serverSection
                if app.isConfigured {
                    aiSection
                    marketplaceSection
                    Section("Listing defaults") {
                        NavigationLink("Preferences, pricing and shipping") { DefaultsView() }
                        NavigationLink("eBay settings") { EbaySettingsView() }
                        NavigationLink("Depop settings") { DepopSettingsView() }
                    }
                    Section {
                        Button("Turn On Notifications") {
                            AppDelegate.requestPush()
                            show("Notification permission requested.")
                        }
                        LabeledContent("Server push setup", value: app.pushConfigured ? "Ready" : "Not configured")
                    } header: { Text("Notifications") } footer: {
                        Text("Sold and removal alerts are sent by your server, so they arrive even when the app is closed. "
                             + "They need the Apple push key on the server (see the setup guide).")
                    }
                    Section("Sync") {
                        Button("Check for Sales Now") { Task { await syncNow() } }.disabled(busy)
                        NavigationLink("Activity log") { ActivityLogView() }
                    }
                }
                Section {
                    LabeledContent("Version", value: Bundle.main.infoDictionary?["CFBundleShortVersionString"] as? String ?? "1.0")
                }
            }
            .navigationTitle("Settings")
            .task { await app.refresh() }
            .fileImporter(isPresented: $importingTaxonomy, allowedContentTypes: [.json]) { result in
                if case .success(let url) = result { Task { await uploadTaxonomy(url) } }
            }
        }
    }

    private func show(_ text: String, error: Bool = false) {
        message = text
        messageIsError = error
        error ? Haptics.error() : Haptics.success()
    }

    // MARK: Server

    private var serverSection: some View {
        Section {
            TextField("https://your-server.example.com", text: $serverURL)
                .keyboardType(.URL).autocorrectionDisabled().textInputAutocapitalization(.never)
            SecureField("App token", text: $token)
            Button(app.isConfigured ? "Save and Test Connection" : "Connect") { Task { await connectServer() } }
                .disabled(busy || serverURL.isEmpty || token.isEmpty)
        } header: { Text("Server") } footer: {
            Text("Your server address and the APP_API_TOKEN you set when deploying it. Both are stored in the iPhone Keychain.")
        }
    }

    private func connectServer() async {
        busy = true
        defer { busy = false }
        var address = serverURL.trimmingCharacters(in: .whitespacesAndNewlines)
        if !address.lowercased().hasPrefix("http") { address = "https://" + address }
        ServerConfig.baseURL = address
        ServerConfig.token = token
        serverURL = ServerConfig.baseURL
        do {
            _ = try await APIClient.shared.integrations()
            await app.refresh()
            app.itemsChanged()
            show("Connected to your server.")
        } catch {
            app.isConfigured = ServerConfig.isSet
            show(error.localizedDescription, error: true)
        }
    }

    // MARK: AI (ChatGPT)

    private var aiSection: some View {
        Section {
            HStack {
                Text("ChatGPT").font(.headline)
                Spacer()
                if app.ai?.needsSignIn == true {
                    Pill(text: "Sign in again", color: Theme.negative)
                } else if app.ai?.mode == "chatgpt_plan" {
                    Pill(text: "Signed in", color: Theme.positive)
                } else if app.ai?.mode == "api_key" {
                    Pill(text: "API key", color: Theme.positive)
                } else {
                    Pill(text: "Not set up", color: Theme.caution)
                }
            }
            if app.ai?.mode == "chatgpt_plan" {
                Text(app.ai?.needsSignIn == true
                     ? "Your ChatGPT sign-in expired. Run the ChatGPT sign-in helper on your computer again."
                     : "Using the ChatGPT plan of \(app.ai?.email ?? "your account"). AI requests count toward that plan's usage limits.")
                    .font(.footnote).foregroundStyle(.secondary)
                Button("Sign Out of ChatGPT", role: .destructive) { Task { await signOutOfChatGPT() } }.disabled(busy)
            } else {
                Text("To use your ChatGPT plan, run the sign-in helper on your computer (see CHATGPT-SIGNIN in the docs). "
                     + "ChatGPT's sign-in has to finish in a desktop browser, so it can't be started from the phone.")
                    .font(.footnote).foregroundStyle(.secondary)
            }
        } header: { Text("AI") }
    }

    private func signOutOfChatGPT() async {
        busy = true
        defer { busy = false }
        do {
            _ = try await APIClient.shared.raw("DELETE", "/v1/ai/chatgpt-session", body: nil)
            await app.refresh()
            show("Signed out of ChatGPT.")
        } catch { show(error.localizedDescription, error: true) }
    }

    // MARK: Marketplaces

    private var marketplaceSection: some View {
        Section {
            ForEach(app.integrations) { status in
                VStack(alignment: .leading, spacing: 8) {
                    HStack {
                        Text(status.name).font(.headline)
                        Spacer()
                        if status.connected {
                            Pill(text: "Working", color: Theme.positive)
                        } else if status.configured {
                            Pill(text: "Ready to connect", color: Theme.caution)
                        } else {
                            Pill(text: "Awaiting API access", color: Theme.caution)
                        }
                    }
                    Text(status.detail).font(.footnote).foregroundStyle(.secondary)
                    if let mp = Marketplace(rawValue: status.marketplace) {
                        HStack {
                            if status.connected {
                                Button("Disconnect", role: .destructive) { Task { await disconnect(mp) } }
                            } else if status.configured {
                                Button("Connect \(status.name)") { Task { await connect(mp) } }
                            }
                        }
                        .buttonStyle(.bordered).disabled(busy)
                    }
                }
                .padding(.vertical, 4)
            }
            if app.isConnected(.depop) || app.status(.depop)?.configured == true {
                HStack {
                    Text("Depop categories and sizes")
                    Spacer()
                    Text(app.depopTaxonomyLoaded ? "Loaded" : "Not loaded")
                        .foregroundStyle(app.depopTaxonomyLoaded ? Theme.positive : Theme.caution)
                }
                Button("Download Depop Category List") { Task { await refreshTaxonomy() } }.disabled(busy)
                Button("Import Category File (JSON)") { importingTaxonomy = true }
            }
        } header: { Text("Marketplaces") } footer: {
            Text("Marketplaces without API access still work through the manual copy-and-list workflow. "
                 + "Only connected marketplaces publish, sync sales and remove listings automatically.")
        }
    }

    private func connect(_ mp: Marketplace) async {
        busy = true
        defer { busy = false }
        do {
            let response = try await APIClient.shared.connect(mp)
            if let link = response.url, let url = URL(string: link) {
                let callback = try await webAuth.authenticate(using: url, callbackURLScheme: "maxcrosslist")
                let items = URLComponents(url: callback, resolvingAgainstBaseURL: false)?.queryItems ?? []
                let status = items.first { $0.name == "status" }?.value
                let detail = items.first { $0.name == "message" }?.value ?? ""
                if status == "ok" { show("\(mp.name) connected.") } else { show(detail.isEmpty ? "Sign-in failed." : detail, error: true) }
            } else {
                show("\(mp.name) connected." + (response.webhook.map { " \($0)" } ?? ""))
            }
            await app.refresh()
        } catch let error as ASWebAuthenticationSessionError where error.code == .canceledLogin {
            // The user closed the sign-in sheet; nothing to report.
        } catch {
            show(error.localizedDescription, error: true)
        }
    }

    private func disconnect(_ mp: Marketplace) async {
        busy = true
        defer { busy = false }
        do {
            try await APIClient.shared.disconnect(mp)
            await app.refresh()
            show("\(mp.name) disconnected.")
        } catch { show(error.localizedDescription, error: true) }
    }

    private func refreshTaxonomy() async {
        busy = true
        defer { busy = false }
        do {
            _ = try await APIClient.shared.raw("POST", "/v1/integrations/depop/taxonomy", body: nil)
            await app.refresh()
            show("Depop category list loaded.")
        } catch { show(error.localizedDescription, error: true) }
    }

    private func uploadTaxonomy(_ url: URL) async {
        let scoped = url.startAccessingSecurityScopedResource()
        defer { if scoped { url.stopAccessingSecurityScopedResource() } }
        guard let data = try? Data(contentsOf: url) else { show("Couldn't read that file.", error: true); return }
        do {
            _ = try await APIClient.shared.raw("POST", "/v1/integrations/depop/taxonomy", body: data)
            await app.refresh()
            show("Depop category list imported.")
        } catch { show(error.localizedDescription, error: true) }
    }

    private func syncNow() async {
        busy = true
        defer { busy = false }
        do {
            let summary = try await APIClient.shared.raw("POST", "/v1/sync", body: nil)
            let parts = Marketplace.allCases.compactMap { mp in (summary[mp.rawValue] as? String).map { "\(mp.name): \($0)" } }
            app.itemsChanged()
            show(parts.isEmpty ? "No connected marketplaces to check." : parts.joined(separator: " · "))
        } catch { show(error.localizedDescription, error: true) }
    }
}

struct ActivityLogView: View {
    @State private var events: [EventEntry] = []
    @State private var error: String?

    var body: some View {
        List {
            if let error { ErrorBanner(message: error) }
            ForEach(events) { event in
                VStack(alignment: .leading, spacing: 4) {
                    HStack {
                        Text(event.kind.capitalized).font(.caption.weight(.semibold))
                            .foregroundStyle(event.level == "error" ? Theme.negative : (event.level == "warning" ? Theme.caution : .secondary))
                        Spacer()
                        Text(Fmt.date(event.ts)?.formatted(date: .abbreviated, time: .shortened) ?? event.ts)
                            .font(.caption2).foregroundStyle(.secondary)
                    }
                    Text(event.message).font(.footnote)
                }
            }
        }
        .navigationTitle("Activity")
        .navigationBarTitleDisplayMode(.inline)
        .refreshable { await load() }
        .task { await load() }
    }

    private func load() async {
        do { events = try await APIClient.shared.events() } catch { self.error = error.localizedDescription }
    }
}
