import SwiftUI

/// Small helper shared by the settings forms: save a patch, report the outcome.
@MainActor
private func saveSettings(_ app: AppState, _ patch: [String: Any], status: Binding<String?>) async {
    do {
        try await app.saveSettings(patch)
        status.wrappedValue = "Saved"
        Haptics.success()
    } catch {
        status.wrappedValue = error.localizedDescription
        Haptics.error()
    }
}

private func numberText(_ value: Double?) -> String { value.map(Fmt.number) ?? "" }
private func parse(_ text: String) -> Double? {
    guard let v = Double(text.replacingOccurrences(of: ",", with: ".")), v.isFinite else { return nil }
    return v
}

struct DefaultsView: View {
    @EnvironmentObject private var app: AppState
    @State private var listEbay = true
    @State private var listDepop = true
    @State private var unit = "in"
    @State private var tier = "market"
    @State private var ebayAdjust = ""
    @State private var depopAdjust = ""
    @State private var roundWhole = true
    @State private var styleNotes = ""
    @State private var skuPrefix = ""
    @State private var locations = ""
    @State private var shippingCost = ""
    @State private var weight = ""
    @State private var country = "US"
    @State private var state = ""
    @State private var postal = ""
    @State private var currency = "USD"
    @State private var ebayPct = ""
    @State private var ebayFixed = ""
    @State private var depopPct = ""
    @State private var depopFixed = ""
    @State private var model = ""
    @State private var effort = "medium"
    @State private var syncPrices = false
    @State private var status: String?

    var body: some View {
        Form {
            Section("Preferred marketplaces") {
                Toggle("eBay", isOn: $listEbay)
                Toggle("Depop", isOn: $listDepop)
            }
            Section("Measurements") {
                Picker("Units", selection: $unit) {
                    Text("Inches").tag("in")
                    Text("Centimeters").tag("cm")
                }
            }
            Section {
                Picker("Default price", selection: $tier) {
                    Text("Quick Sale").tag("quick")
                    Text("Market Value").tag("market")
                    Text("Maximum Profit").tag("max")
                }
                row("eBay price adjustment %", $ebayAdjust)
                row("Depop price adjustment %", $depopAdjust)
                Toggle("Round prices to whole numbers", isOn: $roundWhole)
                Toggle("Sync price edits to live listings", isOn: $syncPrices)
            } header: { Text("Pricing rules") } footer: {
                Text("Adjustments shift the recommended prices for that marketplace, for example 10 to price eBay 10% higher.")
            }
            Section {
                TextEditor(text: $styleNotes).frame(minHeight: 90)
            } header: { Text("Description preferences") } footer: {
                Text("Tell the AI how you like listings written, for example \"keep it short, mention the fit, never say 'rare'\". "
                     + "Listings you edit before publishing also teach it your style.")
            }
            Section("Inventory") {
                row("SKU prefix", $skuPrefix, numeric: false)
                VStack(alignment: .leading) {
                    Text("Storage locations").font(.subheadline)
                    TextField("Bin A, Bin B, Rack 1", text: $locations, axis: .vertical)
                }
            }
            Section {
                row("Default shipping price", $shippingCost)
                row("Package weight (oz)", $weight)
                row("Country code", $country, numeric: false)
                row("State", $state, numeric: false)
                row("ZIP / postal code", $postal, numeric: false)
                row("Currency", $currency, numeric: false)
            } header: { Text("Shipping") } footer: {
                Text("On eBay, shipping services, handling time and returns come from your eBay business policies "
                     + "(choose them under eBay settings). On Depop, shipping is set under Depop settings.")
            }
            Section {
                row("eBay fee %", $ebayPct)
                row("eBay fixed fee", $ebayFixed)
                row("Depop fee %", $depopPct)
                row("Depop fixed fee", $depopFixed)
            } header: { Text("Fee estimates") } footer: {
                Text("Used only for estimated profit. Actual fees replace these when a sale is reported by the marketplace.")
            }
            Section {
                Picker("Model", selection: $model) {
                    ForEach(app.aiModels.keys.sorted(), id: \.self) { key in Text(app.aiModels[key] ?? key).tag(key) }
                }
                Picker("Thoroughness", selection: $effort) {
                    Text("Fast").tag("low")
                    Text("Balanced").tag("medium")
                    Text("Thorough").tag("high")
                }
            } header: { Text("AI") } footer: {
                Text("A more capable model identifies vintage details more accurately but costs more per listing.")
            }
            Section {
                Button("Save") { Task { await save() } }
                if let status { Text(status).font(.footnote).foregroundStyle(.secondary) }
            }
        }
        .navigationTitle("Listing Defaults")
        .navigationBarTitleDisplayMode(.inline)
        .onAppear(perform: load)
    }

    private func row(_ label: String, _ text: Binding<String>, numeric: Bool = true) -> some View {
        HStack {
            Text(label)
            Spacer()
            TextField("–", text: text).multilineTextAlignment(.trailing)
                .keyboardType(numeric ? .numbersAndPunctuation : .default)
                .autocorrectionDisabled().frame(maxWidth: 140)
        }
    }

    private func load() {
        let preferred = app.preferredMarketplaces
        listEbay = preferred.contains(.ebay)
        listDepop = preferred.contains(.depop)
        unit = app.unit
        tier = app.setting("pricing.default_tier", default: "market")
        ebayAdjust = numberText(app.setting("pricing.ebay_adjust_pct", default: 0.0))
        depopAdjust = numberText(app.setting("pricing.depop_adjust_pct", default: 0.0))
        roundWhole = app.setting("pricing.round_to_whole", default: true)
        styleNotes = app.setting("description_preferences", default: "")
        skuPrefix = app.setting("sku_prefix", default: "MC")
        locations = (app.setting("storage_locations", default: [String]())).joined(separator: ", ")
        shippingCost = numberText(app.setting("shipping.default_cost", default: 0.0))
        weight = numberText(app.setting("shipping.package_weight_oz", default: 12.0))
        country = app.setting("country_code", default: "US")
        state = app.setting("state", default: "")
        postal = app.setting("postal_code", default: "")
        currency = app.currency
        ebayPct = numberText(app.setting("fees.ebay_pct", default: 13.6))
        ebayFixed = numberText(app.setting("fees.ebay_fixed", default: 0.4))
        depopPct = numberText(app.setting("fees.depop_pct", default: 3.3))
        depopFixed = numberText(app.setting("fees.depop_fixed", default: 0.45))
        model = app.setting("ai_model", default: "gpt-6.2-sol")
        effort = app.setting("ai_effort", default: "medium")
        syncPrices = app.setting("sync.sync_prices", default: false)
    }

    private func save() async {
        var preferred: [String] = []
        if listEbay { preferred.append("ebay") }
        if listDepop { preferred.append("depop") }
        // Built in small typed pieces so the compiler type-checks it quickly.
        let pricing: [String: Any] = ["default_tier": tier, "ebay_adjust_pct": parse(ebayAdjust) ?? 0,
                                      "depop_adjust_pct": parse(depopAdjust) ?? 0, "round_to_whole": roundWhole]
        let shipping: [String: Any] = ["default_cost": parse(shippingCost) ?? 0, "package_weight_oz": parse(weight) ?? 0]
        let fees: [String: Any] = ["ebay_pct": parse(ebayPct) ?? 0, "ebay_fixed": parse(ebayFixed) ?? 0,
                                   "depop_pct": parse(depopPct) ?? 0, "depop_fixed": parse(depopFixed) ?? 0]
        let places: [String] = locations.split(separator: ",")
            .map { $0.trimmingCharacters(in: .whitespaces) }.filter { !$0.isEmpty }
        let sync: [String: Any] = ["sync_prices": syncPrices]
        var patch: [String: Any] = ["preferred_marketplaces": preferred, "measurement_unit": unit]
        patch["pricing"] = pricing
        patch["description_preferences"] = styleNotes
        patch["sku_prefix"] = skuPrefix
        patch["storage_locations"] = places
        patch["shipping"] = shipping
        patch["country_code"] = country.uppercased()
        patch["state"] = state
        patch["postal_code"] = postal
        patch["currency"] = currency.uppercased()
        patch["fees"] = fees
        patch["ai_model"] = model
        patch["ai_effort"] = effort
        patch["sync"] = sync
        await saveSettings(app, patch, status: $status)
    }
}

struct EbaySettingsView: View {
    @EnvironmentObject private var app: AppState
    @State private var policies: EbayPolicies?
    @State private var fulfillment = ""
    @State private var payment = ""
    @State private var returns = ""
    @State private var bestOffer = false
    @State private var autoAccept = ""
    @State private var autoDecline = ""
    @State private var status: String?

    var body: some View {
        Form {
            if !app.isConnected(.ebay) {
                Section { Text("Connect your eBay account in Settings to choose business policies.").foregroundStyle(.secondary) }
            }
            if let policies {
                Section {
                    picker("Shipping policy", $fulfillment, policies.fulfillment)
                    picker("Payment policy", $payment, policies.payment)
                    picker("Return policy", $returns, policies.return)
                } header: { Text("Business policies") } footer: {
                    Text("Shipping method, shipping price, handling time and returns are defined by these eBay policies. "
                         + "\"Automatic\" uses the first policy on your account.")
                }
            }
            Section {
                Toggle("Allow Best Offer", isOn: $bestOffer)
                if bestOffer {
                    row("Auto-accept at % of price", $autoAccept)
                    row("Auto-decline below % of price", $autoDecline)
                }
            } header: { Text("Offers") }
            Section {
                Button("Save") { Task { await save() } }
                if let status { Text(status).font(.footnote).foregroundStyle(.secondary) }
            }
        }
        .navigationTitle("eBay")
        .navigationBarTitleDisplayMode(.inline)
        .task {
            fulfillment = app.setting("ebay.fulfillment_policy_id", default: "")
            payment = app.setting("ebay.payment_policy_id", default: "")
            returns = app.setting("ebay.return_policy_id", default: "")
            bestOffer = app.setting("ebay.best_offer_enabled", default: false)
            autoAccept = numberText(app.setting("ebay.auto_accept_pct", default: Double?.none))
            autoDecline = numberText(app.setting("ebay.auto_decline_pct", default: Double?.none))
            if app.isConnected(.ebay) {
                do { policies = try await APIClient.shared.ebayPolicies() } catch { status = error.localizedDescription }
            }
        }
    }

    private func picker(_ title: String, _ selection: Binding<String>, _ options: [NamedOption]) -> some View {
        Picker(title, selection: selection) {
            Text("Automatic").tag("")
            ForEach(options) { Text($0.name).tag($0.id) }
        }
    }

    private func row(_ label: String, _ text: Binding<String>) -> some View {
        HStack {
            Text(label)
            Spacer()
            TextField("–", text: text).keyboardType(.decimalPad).multilineTextAlignment(.trailing).frame(maxWidth: 90)
        }
    }

    private func save() async {
        let patch: [String: Any] = ["ebay": [
            "fulfillment_policy_id": fulfillment, "payment_policy_id": payment, "return_policy_id": returns,
            "best_offer_enabled": bestOffer,
            "auto_accept_pct": parse(autoAccept).map { $0 as Any } ?? NSNull(),
            "auto_decline_pct": parse(autoDecline).map { $0 as Any } ?? NSNull(),
        ] as [String: Any]]
        await saveSettings(app, patch, status: $status)
    }
}

struct DepopSettingsView: View {
    @EnvironmentObject private var app: AppState
    @State private var addresses: [DepopAddress] = []
    @State private var mode = "depop"
    @State private var addressId: Int?
    @State private var provider = "USPS"
    @State private var parcel = ""
    @State private var payer = "buyer"
    @State private var manualCost = ""
    @State private var offerPct = ""
    @State private var onSale = "mark_sold"
    @State private var status: String?

    private var providers: [ShippingProvider] { addresses.first { $0.addressId == addressId }?.providers ?? [] }
    private var parcels: [ParcelSize] { providers.first { $0.id == provider }?.parcelSizes ?? [] }

    var body: some View {
        Form {
            if !app.isConnected(.depop) {
                Section {
                    Text("Depop's Selling API is private. Once Depop approves your access and the key is on your server, "
                         + "shipping options load here. Until then, listings use the manual workflow.")
                        .foregroundStyle(.secondary)
                }
            }
            Section("Shipping") {
                Picker("Method", selection: $mode) {
                    Text("Depop shipping label").tag("depop")
                    Text("I ship it myself").tag("manual")
                }
                if mode == "depop" {
                    Picker("Ship from", selection: $addressId) {
                        Text("Choose").tag(Int?.none)
                        ForEach(addresses) { Text($0.label).tag(Int?.some($0.addressId)) }
                    }
                    Picker("Carrier", selection: $provider) {
                        if !providers.contains(where: { $0.id == provider }) { Text(provider).tag(provider) }
                        ForEach(providers) { Text($0.id).tag($0.id) }
                    }
                    Picker("Parcel size", selection: $parcel) {
                        if !parcels.contains(where: { $0.id == parcel }) { Text(parcel.isEmpty ? "Choose" : parcel).tag(parcel) }
                        ForEach(parcels) { size in
                            Text([size.title, size.subtitle, size.cost.map { "$\($0)" }].compactMap { $0 }.joined(separator: " · ")).tag(size.id)
                        }
                    }
                    Picker("Shipping paid by", selection: $payer) {
                        Text("Buyer").tag("buyer")
                        Text("Me (free shipping)").tag("seller")
                    }
                } else {
                    HStack {
                        Text("Shipping price")
                        Spacer()
                        TextField("0.00", text: $manualCost).keyboardType(.decimalPad).multilineTextAlignment(.trailing).frame(maxWidth: 90)
                    }
                }
            }
            Section {
                HStack {
                    Text("Auto-send offers at % of price")
                    Spacer()
                    TextField("Off", text: $offerPct).keyboardType(.decimalPad).multilineTextAlignment(.trailing).frame(maxWidth: 70)
                }
            } header: { Text("Offers") } footer: {
                Text("Depop sends this offer to people who like the item. It must be at least 5% below the price. Leave blank to turn off.")
            }
            Section {
                Picker("When it sells on eBay", selection: $onSale) {
                    Text("Mark as sold on Depop").tag("mark_sold")
                    Text("Delete the Depop listing").tag("delete")
                }
            }
            Section {
                Button("Save") { Task { await save() } }
                if let status { Text(status).font(.footnote).foregroundStyle(.secondary) }
            }
        }
        .navigationTitle("Depop")
        .navigationBarTitleDisplayMode(.inline)
        .task {
            mode = app.setting("depop.shipping_mode", default: "depop")
            addressId = app.setting("depop.address_id", default: Int?.none)
            provider = app.setting("depop.shipping_provider_id", default: "USPS")
            parcel = app.setting("depop.parcel_size_id", default: "")
            payer = app.setting("depop.payer", default: "buyer")
            manualCost = app.setting("depop.national_shipping_cost", default: "")
            offerPct = numberText(app.setting("depop.auto_send_offer_pct", default: Double?.none))
            onSale = app.setting("depop.on_external_sale", default: "mark_sold")
            if app.isConnected(.depop) {
                do { addresses = try await APIClient.shared.depopShipping().addresses } catch { status = error.localizedDescription }
            }
        }
    }

    private func save() async {
        let patch: [String: Any] = ["depop": [
            "shipping_mode": mode, "address_id": addressId.map { $0 as Any } ?? NSNull(),
            "shipping_provider_id": provider, "parcel_size_id": parcel, "payer": payer,
            "national_shipping_cost": manualCost,
            "auto_send_offer_pct": parse(offerPct).map { $0 as Any } ?? NSNull(),
            "on_external_sale": onSale,
        ] as [String: Any]]
        await saveSettings(app, patch, status: $status)
    }
}
