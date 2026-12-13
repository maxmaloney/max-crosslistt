import PhotosUI
import SwiftUI
import UIKit

/// Bulk mode: drop in photos of many items, let AI sort them into items, fix the groups,
/// enter measurements quickly, then crosslist everything at once.
@MainActor
final class BulkFlow: ObservableObject {
    enum Step: Equatable { case pick, working, groups, items, done }

    struct Group: Identifiable, Equatable {
        let id = UUID()
        var label: String
        var photoIds: [String]
    }

    struct Row: Identifiable {
        var item: Item
        var entries: [MeasurementEntry]
        var skip = false
        var id: String { item.id }
    }

    @Published var step: Step = .pick
    @Published var title = ""
    @Published var detail = ""
    @Published var error: String?
    @Published var photos: [String: Photo] = [:]
    @Published var groups: [Group] = []
    @Published var unsure: Set<String> = []
    @Published var duplicateCount = 0
    @Published var rows: [Row] = []
    @Published var outcomes: [BulkPublishEntry] = []
    @Published var selected: String?    // photo being moved between groups

    private func working(_ title: String, _ detail: String = "") {
        self.title = title
        self.detail = detail
        step = .working
    }

    func start(with images: [Data]) async {
        guard !images.isEmpty else { return }
        error = nil
        do {
            var uploaded: [Photo] = []
            let batchSize = 10
            for start in stride(from: 0, to: images.count, by: batchSize) {
                working("Uploading photos", "\(min(start + batchSize, images.count)) of \(images.count)")
                let chunk = Array(images[start..<min(start + batchSize, images.count)])
                uploaded += try await APIClient.shared.uploadPhotos(chunk).photos
            }
            photos = Dictionary(uploaded.map { ($0.id, $0) }, uniquingKeysWith: { first, _ in first })
            working("Sorting photos into items", "Matching fronts, backs, tags and details")
            let grouping = try await APIClient.shared.bulkGroup(photoIds: uploaded.map(\.id))
            groups = grouping.groups.map { Group(label: $0.label, photoIds: $0.photoIds) }
            unsure = Set(grouping.unsure ?? [])
            duplicateCount = (grouping.duplicates ?? []).reduce(0) { $0 + max($1.count - 1, 0) }
            step = .groups
            Haptics.success()
        } catch {
            self.error = error.localizedDescription
            step = .pick
            Haptics.error()
        }
    }

    // Grouping corrections

    func move(_ photoId: String, to groupId: UUID?) {
        for index in groups.indices { groups[index].photoIds.removeAll { $0 == photoId } }
        if let groupId, let index = groups.firstIndex(where: { $0.id == groupId }) {
            groups[index].photoIds.append(photoId)
        } else {
            groups.append(Group(label: "New item", photoIds: [photoId]))
        }
        unsure.remove(photoId)
        selected = nil
        Haptics.tap()
        // Deferred so a group row's bindings are not read while it is being removed.
        DispatchQueue.main.async { self.groups.removeAll { $0.photoIds.isEmpty } }
    }

    func remove(_ photoId: String) {
        for index in groups.indices { groups[index].photoIds.removeAll { $0 == photoId } }
        selected = nil
        DispatchQueue.main.async { self.groups.removeAll { $0.photoIds.isEmpty } }
        Task { try? await APIClient.shared.deletePhoto(photoId) }
    }

    func createItems() async {
        error = nil
        working("Identifying \(groups.count) items", "This can take a minute")
        do {
            let items = try await APIClient.shared.bulkCreate(groups: groups.map(\.photoIds).filter { !$0.isEmpty })
            rows = items.map { item in
                Row(item: item, entries: (item.template ?? []).map { MeasurementEntry(name: $0.name, required: $0.required) })
            }
            step = .items
            Haptics.success()
        } catch {
            self.error = error.localizedDescription
            step = .groups
        }
    }

    func rowIsComplete(_ row: Row) -> Bool {
        if row.skip || row.entries.isEmpty { return true }
        return row.entries.allSatisfy { !$0.required || Fmt.parseNumber($0.text) != nil }
            && row.entries.allSatisfy { $0.text.isEmpty || Fmt.parseNumber($0.text) != nil }
    }

    var completeCount: Int { rows.filter { rowIsComplete($0) }.count }

    /// Save measurements, generate listings and publish every completed item.
    func publishAll(unit: String, to marketplaces: [Marketplace]) async {
        error = nil
        let ready = rows.filter { rowIsComplete($0) }
        guard !ready.isEmpty else { error = "Enter measurements (or skip) for at least one item."; return }
        do {
            for (index, row) in ready.enumerated() {
                working("Writing listings", "\(index + 1) of \(ready.count): \(row.item.displayName)")
                let values: [(String, Double)] = row.skip ? [] : row.entries.compactMap { entry in
                    guard let value = Fmt.parseNumber(entry.text) else { return nil }
                    return (entry.name, value)
                }
                _ = try await APIClient.shared.setMeasurements(row.item.id, skipped: row.skip || values.isEmpty,
                                                               unit: unit, values: values)
                let generated = try await APIClient.shared.generate(row.item.id)
                if let i = rows.firstIndex(where: { $0.id == row.id }) { rows[i].item = generated }
            }
            working("Crosslisting \(ready.count) items")
            outcomes = try await APIClient.shared.bulkPublish(itemIds: ready.map(\.id), to: marketplaces)
            step = .done
            Haptics.success()
        } catch {
            self.error = error.localizedDescription
            step = .items
            Haptics.error()
        }
    }
}

struct BulkView: View {
    @EnvironmentObject private var app: AppState
    @Environment(\.dismiss) private var dismiss
    @StateObject private var flow = BulkFlow()
    @State private var picks: [PhotosPickerItem] = []
    @State private var loading = false

    var body: some View {
        NavigationStack {
            Group {
                switch flow.step {
                case .pick: pickStep
                case .working: ProgressOverlay(title: flow.title, detail: flow.detail)
                case .groups: groupStep
                case .items: itemStep
                case .done: doneStep
                }
            }
            .background(Theme.background)
            .navigationTitle("Bulk Listing")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Close") {
                        app.itemsChanged()
                        dismiss()
                    }
                }
            }
        }
        .interactiveDismissDisabled(flow.step != .pick)
    }

    // MARK: Pick

    private var pickStep: some View {
        VStack(spacing: 18) {
            Spacer()
            Image(systemName: "square.stack.3d.up").font(.system(size: 52)).foregroundStyle(.tertiary)
            Text("Upload photos of many items").font(.title3.weight(.semibold))
            Text("Pick everything at once, for example 100 photos of 20 items. Keep each item's photos together "
                 + "in order for the most accurate sorting.")
                .font(.subheadline).foregroundStyle(.secondary).multilineTextAlignment(.center)
            if let error = flow.error { ErrorBanner(message: error) }
            if loading { ProgressView("Loading photos") }
            Spacer()
            PhotosPicker(selection: $picks, maxSelectionCount: 200, matching: .images) {
                Label("Choose Photos", systemImage: "photo.stack")
                    .font(.headline).frame(maxWidth: .infinity, minHeight: 56)
                    .foregroundStyle(Color(.systemBackground))
                    .background(Color.primary, in: RoundedRectangle(cornerRadius: Theme.corner, style: .continuous))
            }
            .disabled(loading)
        }
        .padding(20)
        .onChange(of: picks) { _, items in
            guard !items.isEmpty else { return }
            loading = true
            Task {
                let images = await PhotoLoader.loadJPEGs(items)
                picks = []
                loading = false
                await flow.start(with: images)
            }
        }
    }

    // MARK: Groups

    private var groupStep: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                if let error = flow.error { ErrorBanner(message: error) }
                Text("\(flow.groups.count) items found. Tap a photo to move it to another item or remove it.")
                    .font(.subheadline).foregroundStyle(.secondary)
                if flow.duplicateCount > 0 {
                    Label("\(flow.duplicateCount) duplicate photo\(flow.duplicateCount == 1 ? " was" : "s were") detected. Exact copies are left out.",
                          systemImage: "doc.on.doc").font(.footnote).foregroundStyle(Theme.caution)
                }
                ForEach($flow.groups) { $group in
                    Card {
                        TextField("Item name", text: $group.label).font(.headline)
                        ScrollView(.horizontal, showsIndicators: false) {
                            HStack(spacing: 8) {
                                ForEach(group.photoIds, id: \.self) { pid in
                                    Thumb(url: flow.photos[pid]?.url, size: 88)
                                        .overlay(alignment: .topTrailing) {
                                            if flow.unsure.contains(pid) {
                                                Image(systemName: "questionmark.circle.fill")
                                                    .foregroundStyle(.white, Theme.caution).padding(4)
                                            }
                                        }
                                        .overlay(RoundedRectangle(cornerRadius: 18).stroke(Color.primary, lineWidth: flow.selected == pid ? 3 : 0))
                                        .onTapGesture { flow.selected = flow.selected == pid ? nil : pid }
                                }
                            }
                        }
                        if let selected = flow.selected, !group.photoIds.contains(selected) {
                            Button("Move selected photo here") { flow.move(selected, to: group.id) }
                                .font(.subheadline.weight(.medium))
                        }
                    }
                }
                if let selected = flow.selected {
                    HStack {
                        Button { flow.move(selected, to: nil) } label: { Label("Make a new item", systemImage: "plus.rectangle.on.rectangle") }
                            .buttonStyle(SecondaryButtonStyle())
                        Button(role: .destructive) { flow.remove(selected) } label: { Label("Remove", systemImage: "trash") }
                            .buttonStyle(SecondaryButtonStyle())
                    }
                }
            }
            .padding(16)
        }
        .safeAreaInset(edge: .bottom) {
            Button { Task { await flow.createItems() } } label: { Label("Identify \(flow.groups.count) Items", systemImage: "sparkles") }
                .buttonStyle(PrimaryButtonStyle())
                .disabled(flow.groups.allSatisfy { $0.photoIds.isEmpty })
                .padding(16).background(.bar)
        }
    }

    // MARK: Items + quick measurements

    private var itemStep: some View {
        ScrollView {
            VStack(spacing: 14) {
                if let error = flow.error { ErrorBanner(message: error) }
                Text("Enter measurements for each item, or skip. Listings and prices are written when you crosslist.")
                    .font(.subheadline).foregroundStyle(.secondary).frame(maxWidth: .infinity, alignment: .leading)
                ForEach($flow.rows) { $row in
                    Card {
                        HStack(spacing: 12) {
                            Thumb(url: row.item.cover?.url, size: 60)
                            VStack(alignment: .leading, spacing: 2) {
                                Text(row.item.displayName).font(.headline)
                                Text([row.item.brand, row.item.size].compactMap { $0 }.joined(separator: " · "))
                                    .font(.caption).foregroundStyle(.secondary)
                                if row.item.analysis == nil {
                                    Text("Couldn't be identified. Open it from Inventory to retry.")
                                        .font(.caption).foregroundStyle(Theme.negative)
                                }
                            }
                            Spacer()
                            Image(systemName: flow.rowIsComplete(row) ? "checkmark.circle.fill" : "circle")
                                .foregroundStyle(flow.rowIsComplete(row) ? Theme.positive : .secondary)
                        }
                        if !row.entries.isEmpty {
                            Toggle("Skip measurements", isOn: $row.skip).font(.subheadline)
                            if !row.skip {
                                ForEach($row.entries) { $entry in
                                    HStack {
                                        Text(entry.name + (entry.required ? "" : " (optional)")).font(.subheadline)
                                        Spacer()
                                        TextField("0", text: $entry.text)
                                            .keyboardType(.decimalPad).multilineTextAlignment(.trailing)
                                            .frame(width: 80).padding(8)
                                            .background(Color(.tertiarySystemFill), in: RoundedRectangle(cornerRadius: 8))
                                        Text(app.unit).foregroundStyle(.secondary).font(.caption)
                                    }
                                }
                            }
                        }
                    }
                }
            }
            .padding(16)
        }
        .scrollDismissesKeyboard(.interactively)
        .safeAreaInset(edge: .bottom) {
            Button {
                Task { await flow.publishAll(unit: app.unit, to: app.preferredMarketplaces) }
            } label: {
                Label("Crosslist \(flow.completeCount) Item\(flow.completeCount == 1 ? "" : "s")", systemImage: "paperplane.fill")
            }
            .buttonStyle(PrimaryButtonStyle())
            .disabled(flow.completeCount == 0)
            .padding(16).background(.bar)
        }
    }

    // MARK: Done

    private var doneStep: some View {
        ScrollView {
            VStack(spacing: 12) {
                ForEach(flow.outcomes) { outcome in
                    let row = flow.rows.first { $0.id == outcome.itemId }
                    Card {
                        Text(row?.item.displayName ?? outcome.itemId).font(.headline)
                        if let error = outcome.error { Text(error).font(.footnote).foregroundStyle(Theme.negative) }
                        ForEach(outcome.results) { result in
                            HStack(alignment: .top) {
                                Image(systemName: result.ok ? "checkmark.circle.fill" : (result.manual == true ? "hand.point.up.left.fill" : "xmark.octagon.fill"))
                                    .foregroundStyle(result.ok ? Theme.positive : (result.manual == true ? Theme.caution : Theme.negative))
                                VStack(alignment: .leading) {
                                    Text(Marketplace(rawValue: result.marketplace)?.name ?? result.marketplace).font(.subheadline.weight(.medium))
                                    if !result.ok {
                                        Text(result.manual == true ? "API not connected: finish from Inventory with the manual workflow."
                                                                   : (result.error ?? "Failed"))
                                            .font(.caption).foregroundStyle(.secondary)
                                    }
                                }
                            }
                        }
                    }
                }
                Text("Every item is saved in Inventory. Open an item there to review, retry or list it manually.")
                    .font(.footnote).foregroundStyle(.secondary).multilineTextAlignment(.center)
            }
            .padding(16)
        }
        .safeAreaInset(edge: .bottom) {
            Button("Done") {
                app.itemsChanged()
                app.tab = .inventory
                dismiss()
            }
            .buttonStyle(PrimaryButtonStyle())
            .padding(16).background(.bar)
        }
    }
}
