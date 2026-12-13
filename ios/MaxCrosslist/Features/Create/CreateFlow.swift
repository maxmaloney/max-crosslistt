import SwiftUI
import UIKit

struct LocalPhoto: Identifiable, Equatable {
    let id = UUID()
    var image: UIImage
    static func == (a: LocalPhoto, b: LocalPhoto) -> Bool { a.id == b.id && a.image === b.image }
}

/// One editable measurement row on the measurement screen.
struct MeasurementEntry: Identifiable, Equatable {
    let id = UUID()
    var name: String
    var text: String = ""
    var required: Bool = false
    var custom: Bool = false
    /// A value read from a measuring-tape photo. It is only a suggestion until the user taps it.
    var suggestion: Double?
}

/// Drives the single-item listing workflow: photos -> AI -> measurements -> listings -> crosslist.
@MainActor
final class CreateFlow: ObservableObject {
    enum Step: Equatable { case photos, working, measurements, review, results }

    @Published var step: Step = .photos
    @Published var photos: [LocalPhoto] = []
    @Published var item: Item?
    @Published var workingTitle = ""
    @Published var workingDetail = ""
    @Published var error: String?
    @Published var entries: [MeasurementEntry] = []
    @Published var corrections: [String: String] = [:]   // server attribute key -> user text
    @Published var targets: Set<Marketplace> = [.ebay, .depop]
    @Published var results: [PublishResult] = []
    @Published var busy = false
    @Published var savedOffline = false

    private func working(_ title: String, _ detail: String = "") {
        workingTitle = title
        workingDetail = detail
        step = .working
    }

    func reset() {
        step = .photos
        photos = []
        item = nil
        error = nil
        entries = []
        corrections = [:]
        results = []
        savedOffline = false
    }

    func add(_ images: [UIImage]) {
        photos.append(contentsOf: images.map { LocalPhoto(image: PhotoEditing.normalized($0)) })
        Haptics.tap()
    }

    // MARK: Step 2-3: upload and analyze

    func uploadAndAnalyze() async {
        guard !photos.isEmpty else { return }
        error = nil
        working("Uploading photos", "\(photos.count) photo\(photos.count == 1 ? "" : "s")")
        do {
            let jpegs = photos.compactMap { PhotoEditing.jpeg($0.image) }
            let uploaded = try await APIClient.shared.uploadPhotos(jpegs)
            var created = try await APIClient.shared.createItem(photoIds: uploaded.photos.map(\.id))
            item = created
            working("Identifying your item", "Reading tags, graphics and construction details")
            created = try await APIClient.shared.analyze(created.id)
            open(created)
            Haptics.success()
        } catch let err as APIError where err.isNetwork && item == nil {
            // Offline: keep the photos on the phone so nothing is lost.
            savedOffline = DraftStore.save(photos.map(\.image)) != nil
            error = savedOffline ? "You're offline. These photos were saved as an offline draft on this phone."
                                 : err.message
            step = .photos
            Haptics.warning()
        } catch {
            self.error = error.localizedDescription
            step = item == nil ? .photos : .measurements
            if let item { prepareEntries(for: item) }
            Haptics.error()
        }
    }

    /// Open an existing item (resumed draft, or one that just finished analysis) at the right step.
    func open(_ loaded: Item) {
        item = loaded
        photos = []
        results = []
        error = nil
        prepareEntries(for: loaded)
        if loaded.ebay != nil && loaded.depop != nil && loaded.measurements != nil {
            step = .review
        } else {
            step = .measurements
        }
    }

    func resume(itemID: String) async {
        working("Opening item")
        do {
            open(try await APIClient.shared.item(itemID))
        } catch {
            self.error = error.localizedDescription
            step = .photos
        }
    }

    private func prepareEntries(for item: Item) {
        let saved = Dictionary((item.measurements?.values ?? []).map { ($0.name.lowercased(), $0.value) }, uniquingKeysWith: { first, _ in first })
        let tape = item.analysis?.tapeMeasurements ?? []
        var rows: [MeasurementEntry] = (item.template ?? []).map { field in
            var entry = MeasurementEntry(name: field.name, required: field.required)
            if let value = saved[field.name.lowercased()] { entry.text = Fmt.number(value) }
            entry.suggestion = tape.first { $0.field.lowercased() == field.name.lowercased() }?.inches
            return entry
        }
        let known = Set(rows.map { $0.name.lowercased() })
        for value in item.measurements?.values ?? [] where !known.contains(value.name.lowercased()) {
            rows.append(MeasurementEntry(name: value.name, text: Fmt.number(value.value), custom: true))
        }
        for reading in tape where !known.contains(reading.field.lowercased()) {
            rows.append(MeasurementEntry(name: reading.field, custom: true, suggestion: reading.inches))
        }
        entries = rows
        corrections = [:]
    }

    // MARK: Step 4-6: measurements, then generate

    var missingRequired: [String] {
        entries.filter { $0.required && Fmt.parseNumber($0.text) == nil }.map(\.name)
    }

    var invalidEntries: [String] {
        entries.filter { !$0.text.trimmingCharacters(in: .whitespaces).isEmpty && Fmt.parseNumber($0.text) == nil }.map(\.name)
    }

    func submitMeasurements(skip: Bool, unit: String) async {
        guard let id = item?.id else { return }
        error = nil
        if !skip {
            if let bad = invalidEntries.first { error = "\(bad) isn't a valid number."; Haptics.error(); return }
            if !missingRequired.isEmpty {
                error = "Enter \(missingRequired.joined(separator: ", ")) or tap Skip Measurements."
                Haptics.error()
                return
            }
        }
        working("Writing your listings", "eBay title and description, Depop description, hashtags and prices")
        do {
            let values: [(String, Double)] = skip ? [] : entries.compactMap { entry in
                let name = entry.name.trimmingCharacters(in: .whitespaces)
                guard !name.isEmpty, let value = Fmt.parseNumber(entry.text) else { return nil }
                return (name, value)
            }
            _ = try await APIClient.shared.setMeasurements(id, skipped: skip || values.isEmpty, unit: unit, values: values)
            if !corrections.isEmpty {
                _ = try await APIClient.shared.patch(id, ["attributes": corrections])
            }
            item = try await APIClient.shared.generate(id)
            step = .review
            Haptics.success()
        } catch {
            self.error = error.localizedDescription
            step = .measurements
            Haptics.error()
        }
    }

    // MARK: Step 7: review edits

    func regenerate() async {
        guard let id = item?.id else { return }
        busy = true
        defer { busy = false }
        do {
            item = try await APIClient.shared.generate(id, force: true)
            Haptics.success()
        } catch {
            self.error = error.localizedDescription
        }
    }

    func save(_ patch: [String: Any]) async {
        guard let id = item?.id else { return }
        do {
            let updated = try await APIClient.shared.patch(id, patch)
            item = updated
            if let problems = updated.priceSyncErrors, !problems.isEmpty { error = problems.joined(separator: " ") }
        } catch {
            self.error = error.localizedDescription
        }
    }

    func reload() async {
        guard let id = item?.id, let fresh = try? await APIClient.shared.item(id) else { return }
        item = fresh
    }

    // MARK: Step 8-9: crosslist

    func crosslist(only: [Marketplace]? = nil) async {
        guard let id = item?.id else { return }
        let chosen = only ?? Marketplace.allCases.filter { targets.contains($0) }
        guard !chosen.isEmpty else { error = "Choose at least one marketplace."; return }
        error = nil
        busy = true
        defer { busy = false }
        Haptics.heavy()
        do {
            let response = try await APIClient.shared.publish(id, to: chosen)
            item = response.item
            // Merge so a retry of one marketplace keeps the other's earlier result on screen.
            var merged = Dictionary(results.map { ($0.marketplace, $0) }, uniquingKeysWith: { _, last in last })
            for result in response.results { merged[result.marketplace] = result }
            results = Marketplace.allCases.compactMap { merged[$0.rawValue] }
            step = .results
            if response.results.allSatisfy(\.ok) { Haptics.success() } else { Haptics.warning() }
        } catch {
            self.error = error.localizedDescription
            Haptics.error()
        }
    }

    func schedule(at date: Date) async {
        await save(["scheduled_at": Fmt.iso(date),
                    "scheduled_marketplaces": Marketplace.allCases.filter { targets.contains($0) }.map(\.rawValue)])
    }
}
