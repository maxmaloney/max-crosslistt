import SwiftUI

/// Step 4-5: confirm what the AI found, then type measurements once for both marketplaces.
struct MeasurementsView: View {
    @EnvironmentObject private var app: AppState
    @ObservedObject var flow: CreateFlow
    @FocusState private var focused: UUID?
    @State private var newFieldName = ""
    @State private var showAddField = false
    @State private var showAllDetails = false

    private var item: Item? { flow.item }
    private var unitSuffix: String { app.unit == "cm" ? "cm" : "in" }

    var body: some View {
        ScrollView {
            VStack(spacing: 16) {
                if let error = flow.error { ErrorBanner(message: error) }
                identityCard
                if !uncertainKeys.isEmpty { confirmCard }
                if let flaws = item?.analysis?.flaws, !flaws.isEmpty { flawsCard(flaws) }
                measurementCard
            }
            .padding(16)
        }
        .scrollDismissesKeyboard(.interactively)
        .safeAreaInset(edge: .bottom) {
            VStack(spacing: 10) {
                Button {
                    focused = nil
                    Task { await flow.submitMeasurements(skip: false, unit: app.unit) }
                } label: { Label("Generate Listings", systemImage: "sparkles") }
                    .buttonStyle(PrimaryButtonStyle())
                Button("Skip Measurements") {
                    focused = nil
                    Task { await flow.submitMeasurements(skip: true, unit: app.unit) }
                }
                .font(.subheadline.weight(.semibold))
            }
            .padding(16)
            .background(.bar)
        }
        .toolbar {
            ToolbarItemGroup(placement: .keyboard) {
                Spacer()
                Button("Next") { advanceFocus() }
            }
        }
        .alert("Add Measurement", isPresented: $showAddField) {
            TextField("Name, e.g. Shoulder", text: $newFieldName)
            Button("Add") {
                let name = newFieldName.trimmingCharacters(in: .whitespaces)
                if !name.isEmpty {
                    let entry = MeasurementEntry(name: name, custom: true)
                    flow.entries.append(entry)
                    focused = entry.id
                }
                newFieldName = ""
            }
            Button("Cancel", role: .cancel) { newFieldName = "" }
        }
    }

    // MARK: Identity

    private var identityCard: some View {
        Card {
            HStack(spacing: 14) {
                Thumb(url: item?.cover?.url, size: 72)
                VStack(alignment: .leading, spacing: 4) {
                    Text(item?.displayName ?? "").font(.headline)
                    Text([item?.brand, item?.size].compactMap { $0 }.joined(separator: " · "))
                        .font(.subheadline).foregroundStyle(.secondary)
                }
            }
            Button(showAllDetails ? "Hide details" : "Review all details") {
                withAnimation { showAllDetails.toggle() }
            }
            .font(.subheadline.weight(.medium))
            if showAllDetails {
                ForEach(Analysis.attributeOrder.filter { !uncertainKeys.contains($0) }, id: \.self) { key in
                    attributeField(key)
                }
            }
        }
    }

    /// Attributes the AI could not determine or was unsure of.
    private var uncertainKeys: [String] {
        guard let analysis = item?.analysis else { return [] }
        let asked = Set((analysis.questions ?? []).map(\.field))
        return Analysis.attributeOrder.filter { key in
            guard let attr = analysis.attribute(key) else { return false }
            if attr.confidence == "confirmed" { return false }
            return attr.confidence == "low" || asked.contains(key)
        }
    }

    private var confirmCard: some View {
        Card {
            Label("Please confirm", systemImage: "questionmark.circle.fill").font(.headline)
            Text("The AI wasn't sure about these. Anything left blank stays out of your listings.")
                .font(.footnote).foregroundStyle(.secondary)
            ForEach(uncertainKeys, id: \.self) { key in attributeField(key) }
        }
    }

    private func attributeField(_ key: String) -> some View {
        let attr = item?.analysis?.attribute(key)
        let binding = Binding<String>(
            get: { flow.corrections[key] ?? attr?.value ?? "" },
            set: { flow.corrections[key] = $0 })
        return VStack(alignment: .leading, spacing: 4) {
            Text(key.titleFromSnake).font(.caption).foregroundStyle(.secondary)
            TextField("Unknown", text: binding)
                .textFieldStyle(.roundedBorder)
                .autocorrectionDisabled()
            if let evidence = attr?.evidence, !evidence.isEmpty, attr?.confidence != "confirmed" {
                Text(evidence).font(.caption2).foregroundStyle(.tertiary)
            }
        }
    }

    private func flawsCard(_ flaws: [Flaw]) -> some View {
        Card {
            Label("Visible flaws", systemImage: "exclamationmark.circle").font(.headline)
            ForEach(flaws, id: \.self) { flaw in
                Text("• \(flaw.description)" + (flaw.location.map { " (\($0))" } ?? "")).font(.subheadline)
            }
            Text("These will be mentioned in both listings.").font(.footnote).foregroundStyle(.secondary)
        }
    }

    // MARK: Measurements

    private var measurementCard: some View {
        Card {
            HStack {
                Text("Measurements").font(.headline)
                Spacer()
                Text(app.unit == "cm" ? "Centimeters" : "Inches").font(.subheadline).foregroundStyle(.secondary)
            }
            if flow.entries.isEmpty {
                Text(item?.kind == "non_clothing"
                     ? "This doesn't look like clothing, so no measurements are needed. Add one if you like, or skip."
                     : "No standard measurements for this item type. Add your own or skip.")
                    .font(.subheadline).foregroundStyle(.secondary)
            }
            ForEach($flow.entries) { $entry in
                VStack(alignment: .leading, spacing: 6) {
                    HStack(spacing: 12) {
                        if entry.custom {
                            TextField("Name", text: $entry.name).frame(maxWidth: .infinity, alignment: .leading)
                        } else {
                            Text(entry.name + (entry.required ? "" : " (optional)"))
                                .frame(maxWidth: .infinity, alignment: .leading)
                        }
                        TextField("0", text: $entry.text)
                            .keyboardType(.decimalPad)
                            .multilineTextAlignment(.trailing)
                            .font(.title3.monospacedDigit())
                            .frame(width: 90)
                            .padding(.vertical, 10).padding(.horizontal, 12)
                            .background(Color(.tertiarySystemFill), in: RoundedRectangle(cornerRadius: 10))
                            .focused($focused, equals: entry.id)
                        Text(unitSuffix).foregroundStyle(.secondary).frame(width: 24)
                        if entry.custom {
                            Button(role: .destructive) {
                                let id = entry.id
                                focused = nil
                                // Deferred so the row's own bindings are not read mid-removal.
                                DispatchQueue.main.async { flow.entries.removeAll { $0.id == id } }
                            } label: { Image(systemName: "minus.circle.fill") }
                        }
                    }
                    if let suggestion = entry.suggestion, entry.text.isEmpty, app.unit == "in" {
                        Button {
                            entry.text = Fmt.number(suggestion)
                            Haptics.tap()
                        } label: {
                            Label("Tape in photo reads \(Fmt.number(suggestion))\". Tap to use, then check it.",
                                  systemImage: "ruler")
                                .font(.caption)
                        }
                    }
                }
            }
            Button { showAddField = true } label: { Label("Add custom measurement", systemImage: "plus.circle") }
                .font(.subheadline.weight(.medium))
        }
    }

    private func advanceFocus() {
        guard let current = focused, let index = flow.entries.firstIndex(where: { $0.id == current }) else {
            focused = nil
            return
        }
        focused = index + 1 < flow.entries.count ? flow.entries[index + 1].id : nil
    }
}
