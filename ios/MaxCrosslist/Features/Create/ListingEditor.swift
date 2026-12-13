import PhotosUI
import SwiftUI

enum ListingOptions {
    static let ebayConditions = ["new_with_tags", "new_without_tags", "new_with_defects",
                                 "pre_owned_excellent", "pre_owned_good", "pre_owned_fair"]
    static let depopConditions = ["brand_new", "used_like_new", "used_excellent", "used_good", "used_fair"]
    static let departments = ["menswear", "womenswear", "kidswear", "everything-else"]
    static let colours = ["black", "grey", "white", "brown", "tan", "cream", "yellow", "red", "burgundy", "orange",
                          "pink", "purple", "blue", "navy", "green", "khaki", "multi", "silver", "gold"]
    static let styles = ["streetwear", "sportswear", "loungewear", "goth", "retro", "boho", "western", "indie", "skater",
                         "rave", "costume", "cosplay", "grunge", "emo", "minimalist", "preppy", "avant_garde", "punk",
                         "glam", "regency", "casual", "techwear", "futuristic", "cottage", "fairy", "kidcore", "y2_k",
                         "biker", "gorpcore", "twee", "coquette", "whimsygoth"]
    static let ages = ["modern", "y2k", "90s", "80s", "70s", "60s", "50s", "antique"]
    static let sources = ["vintage", "preloved", "reworked", "custom", "handmade", "deadstock", "designer", "repaired"]
}

/// Edit every field of one marketplace's listing. Saves a partial update; untouched fields are left alone.
struct ListingEditor: View {
    let item: Item
    let marketplace: Marketplace
    var onSave: ([String: Any]) -> Void

    @Environment(\.dismiss) private var dismiss
    @State private var title = ""
    @State private var text = ""
    @State private var priceText = ""
    @State private var condition = ""
    // eBay
    @State private var conditionNote = ""
    @State private var categoryId = ""
    @State private var categoryName = ""
    @State private var categoryQuery = ""
    @State private var categories: [NamedOption] = []
    @State private var aspects: [AspectRow] = []
    // Depop
    @State private var hashtags = Array(repeating: "", count: 5)
    @State private var department = "menswear"
    @State private var productType = ""
    @State private var sizeId: Int?
    @State private var options: DepopOptions?
    @State private var colour: Set<String> = []
    @State private var style: Set<String> = []
    @State private var age: Set<String> = []
    @State private var source: Set<String> = []
    @State private var lookupError: String?

    struct AspectRow: Identifiable {
        let id = UUID()
        var name: String
        var value: String
    }

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    TextField("Title", text: $title, axis: .vertical)
                    if marketplace == .ebay {
                        Text("\(title.count)/80").font(.caption)
                            .foregroundStyle(title.count > 80 ? Theme.negative : .secondary)
                    }
                } header: { Text("Title") }

                Section {
                    TextEditor(text: $text).frame(minHeight: 160)
                } header: {
                    Text(marketplace == .ebay ? "Description" : "Description paragraph")
                } footer: {
                    Text("Your measurements are added automatically" + (marketplace == .ebay ? " at the bottom." : " under the title."))
                }

                Section("Price") {
                    TextField("0.00", text: $priceText).keyboardType(.decimalPad)
                }

                if marketplace == .ebay { ebaySections } else { depopSections }
                if let lookupError { Section { Text(lookupError).font(.footnote).foregroundStyle(Theme.caution) } }
            }
            .navigationTitle("Edit \(marketplace.name) Listing")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Save") {
                        onSave(patch())
                        Haptics.success()
                        dismiss()
                    }
                }
            }
            .onAppear(perform: load)
            .task { await loadOptions() }
        }
    }

    // MARK: eBay

    @ViewBuilder
    private var ebaySections: some View {
        Section("Condition") {
            Picker("Condition", selection: $condition) {
                ForEach(ListingOptions.ebayConditions, id: \.self) { Text($0.titleFromSnake).tag($0) }
            }
            TextField("Condition note (flaws)", text: $conditionNote, axis: .vertical)
        }
        Section {
            if !categoryName.isEmpty { Text(categoryName).font(.subheadline) }
            HStack {
                TextField("Search eBay categories", text: $categoryQuery).onSubmit { Task { await searchCategories() } }
                Button("Search") { Task { await searchCategories() } }
            }
            ForEach(categories) { cat in
                Button {
                    categoryId = cat.id
                    categoryName = cat.name
                    categories = []
                } label: { Text(cat.name).font(.footnote).multilineTextAlignment(.leading) }
            }
        } header: { Text("Category") }
        Section {
            ForEach($aspects) { $row in
                HStack {
                    TextField("Name", text: $row.name).frame(maxWidth: 140)
                    Divider()
                    TextField("Value", text: $row.value)
                }
            }
            .onDelete { aspects.remove(atOffsets: $0) }
            Button { aspects.append(AspectRow(name: "", value: "")) } label: { Label("Add item specific", systemImage: "plus") }
        } header: { Text("Item specifics") } footer: {
            Text("Only include specifics you can verify. Blank rows are ignored.")
        }
    }

    private func searchCategories() async {
        lookupError = nil
        do {
            categories = try await APIClient.shared.ebayCategories(item.id, query: categoryQuery)
            if categories.isEmpty { lookupError = "No categories matched." }
        } catch {
            lookupError = "Category search needs eBay developer keys on the server. \(error.localizedDescription)"
        }
    }

    // MARK: Depop

    @ViewBuilder
    private var depopSections: some View {
        Section {
            ForEach(0..<5, id: \.self) { index in
                HStack(spacing: 4) {
                    Text("#").foregroundStyle(.secondary)
                    TextField("hashtag", text: $hashtags[index]).autocorrectionDisabled().textInputAutocapitalization(.never)
                }
            }
        } header: { Text("Hashtags") } footer: { Text("Depop listings use exactly five.") }

        Section("Category and size") {
            Picker("Department", selection: $department) {
                ForEach(ListingOptions.departments, id: \.self) { Text($0.capitalized).tag($0) }
            }
            if let options, !options.productTypes.isEmpty {
                Picker("Category", selection: $productType) {
                    if !options.productTypes.contains(where: { $0.id == productType }) {
                        Text(productType.isEmpty ? "Choose" : "\(productType) (not matched)").tag(productType)
                    }
                    ForEach(options.productTypes) { Text($0.name).tag($0.id) }
                }
                if !options.sizes.isEmpty {
                    Picker("Size", selection: $sizeId) {
                        Text("Choose").tag(Int?.none)
                        ForEach(options.sizes) { Text($0.name).tag(Int?.some($0.id)) }
                    }
                }
            } else {
                TextField("Category", text: $productType)
                Text("Depop's category and size lists load once the Depop API is connected (Settings).")
                    .font(.footnote).foregroundStyle(.secondary)
            }
            Picker("Condition", selection: $condition) {
                ForEach(ListingOptions.depopConditions, id: \.self) { Text($0.titleFromSnake).tag($0) }
            }
        }
        .onChange(of: department) { _, _ in Task { await loadOptions() } }
        .onChange(of: productType) { _, _ in Task { await loadOptions() } }

        multi("Color (up to 2)", ListingOptions.colours, $colour, limit: 2)
        multi("Style (up to 3)", ListingOptions.styles, $style, limit: 3)
        multi("Era (1)", ListingOptions.ages, $age, limit: 1)
        multi("Source (up to 2)", ListingOptions.sources, $source, limit: 2)
    }

    private func multi(_ title: String, _ all: [String], _ selection: Binding<Set<String>>, limit: Int) -> some View {
        Section(title) {
            ScrollView(.horizontal, showsIndicators: false) {
                HStack(spacing: 8) {
                    ForEach(all, id: \.self) { value in
                        let on = selection.wrappedValue.contains(value)
                        Button {
                            if on {
                                selection.wrappedValue.remove(value)
                            } else if selection.wrappedValue.count < limit {
                                selection.wrappedValue.insert(value)
                            } else if limit == 1 {
                                selection.wrappedValue = [value]
                            }
                        } label: {
                            Text(value.replacingOccurrences(of: "_", with: " ").capitalized)
                                .font(.footnote.weight(.medium))
                                .padding(.horizontal, 12).padding(.vertical, 7)
                                .foregroundStyle(on ? Color(.systemBackground) : Color.primary)
                                .background(on ? Color.primary : Color(.tertiarySystemFill), in: Capsule())
                        }
                        .buttonStyle(.plain)
                    }
                }
            }
        }
    }

    private func loadOptions() async {
        guard marketplace == .depop else { return }
        options = try? await APIClient.shared.depopOptions(item.id, department: department,
                                                           productType: productType.isEmpty ? nil : productType)
        if let options, let current = sizeId, !options.sizes.contains(where: { $0.id == current }) { sizeId = nil }
    }

    // MARK: Load / save

    private func load() {
        priceText = item.price(marketplace).map(Fmt.number) ?? ""
        if marketplace == .ebay, let d = item.ebay {
            title = d.title ?? ""
            text = d.description ?? ""
            condition = d.condition ?? "pre_owned_good"
            conditionNote = d.conditionNote ?? ""
            categoryId = d.categoryId ?? ""
            categoryName = d.categoryName ?? ""
            aspects = (d.aspects ?? [:]).keys.sorted().map { AspectRow(name: $0, value: d.aspects?[$0] ?? "") }
        } else if let d = item.depop {
            title = d.title ?? ""
            text = d.body ?? ""
            condition = d.condition ?? "used_good"
            let tags = (d.hashtags ?? []).map { $0.replacingOccurrences(of: "#", with: "") }
            hashtags = (tags + Array(repeating: "", count: 5)).prefix(5).map { $0 }
            department = d.department ?? "menswear"
            productType = d.productType ?? ""
            sizeId = d.sizeId
            colour = Set(d.colour ?? [])
            style = Set(d.style ?? [])
            age = Set(d.age ?? [])
            source = Set(d.source ?? [])
        }
    }

    private func patch() -> [String: Any] {
        var draft: [String: Any] = ["title": title.trimmingCharacters(in: .whitespacesAndNewlines), "condition": condition]
        if let price = Fmt.parseNumber(priceText) { draft["price"] = price }
        if marketplace == .ebay {
            draft["description"] = text
            draft["condition_note"] = conditionNote.isEmpty ? NSNull() : conditionNote
            if !categoryId.isEmpty {
                draft["category_id"] = categoryId
                draft["category_name"] = categoryName
            }
            var map: [String: String] = [:]
            for row in aspects {
                let name = row.name.trimmingCharacters(in: .whitespaces), value = row.value.trimmingCharacters(in: .whitespaces)
                if !name.isEmpty && !value.isEmpty { map[name] = value }
            }
            draft["aspects"] = map
        } else {
            draft["body"] = text
            draft["hashtags"] = hashtags.map { $0.trimmingCharacters(in: .whitespaces) }.filter { !$0.isEmpty }
            draft["department"] = department
            draft["product_type"] = productType
            draft["product_type_resolved"] = options?.productTypes.contains(where: { $0.id == productType }) ?? false
            draft["size_id"] = sizeId.map { $0 as Any } ?? NSNull()
            draft["colour"] = ListingOptions.colours.filter(colour.contains)
            draft["style"] = ListingOptions.styles.filter(style.contains)
            draft["age"] = ListingOptions.ages.filter(age.contains)
            draft["source"] = ListingOptions.sources.filter(source.contains)
        }
        return [marketplace.rawValue: draft]
    }
}

// MARK: - Photos of an uploaded item

/// Reorder, remove, add, replace and edit photos after upload. One photo set feeds both marketplaces.
struct ItemPhotosEditor: View {
    let item: Item
    var onChange: () -> Void

    @Environment(\.dismiss) private var dismiss
    @State private var photos: [Photo] = []
    @State private var picks: [PhotosPickerItem] = []
    @State private var busy = false
    @State private var error: String?
    @State private var editTarget: EditTarget?

    struct EditTarget: Identifiable {
        let id: String
        let image: UIImage
    }

    var body: some View {
        NavigationStack {
            List {
                if let error { ErrorBanner(message: error) }
                Section {
                    ForEach(photos) { photo in
                        HStack(spacing: 14) {
                            Thumb(url: photo.url, size: 60)
                            Text(photos.first?.id == photo.id ? "Cover photo" : "Photo")
                            Spacer()
                            Button {
                                Task { await beginEdit(photo) }
                            } label: { Image(systemName: "slider.horizontal.3") }
                                .buttonStyle(.borderless)
                        }
                    }
                    .onMove { photos.move(fromOffsets: $0, toOffset: $1) }
                    .onDelete { photos.remove(atOffsets: $0) }
                } footer: {
                    Text("Drag to reorder. The first photo is the cover. Depop uses the first 8 photos.")
                }
                Section {
                    PhotosPicker(selection: $picks, maxSelectionCount: 12, matching: .images) {
                        Label("Add photos", systemImage: "plus")
                    }
                }
            }
            .environment(\.editMode, .constant(.active))
            .navigationTitle("Photos")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Save") { Task { await save() } }.disabled(busy || photos.isEmpty)
                }
            }
            .overlay { if busy { ProgressView().controlSize(.large) } }
            .onAppear { photos = item.photos ?? [] }
            .onChange(of: picks) { _, items in
                guard !items.isEmpty else { return }
                Task { await add(items) }
            }
            .sheet(item: $editTarget) { target in
                PhotoEditorView(image: target.image) { edited in
                    Task { await replace(target.id, with: edited) }
                }
            }
        }
    }

    private func beginEdit(_ photo: Photo) async {
        if let image = await ImageCache.shared.image(for: photo.url) { editTarget = EditTarget(id: photo.id, image: image) }
    }

    private func replace(_ id: String, with image: UIImage) async {
        guard let data = PhotoEditing.jpeg(image) else { return }
        busy = true
        defer { busy = false }
        do {
            let updated = try await APIClient.shared.replacePhoto(id: id, jpeg: data)
            if let index = photos.firstIndex(where: { $0.id == id }) { photos[index] = updated }
            onChange()
        } catch { self.error = error.localizedDescription }
    }

    private func add(_ items: [PhotosPickerItem]) async {
        busy = true
        defer { busy = false; picks = [] }
        let jpegs = await PhotoLoader.load(items).compactMap { PhotoEditing.jpeg($0) }
        do {
            photos += try await APIClient.shared.uploadPhotos(jpegs, itemId: item.id).photos
        } catch { self.error = error.localizedDescription }
    }

    private func save() async {
        busy = true
        defer { busy = false }
        do {
            _ = try await APIClient.shared.setPhotos(item.id, photoIds: photos.map(\.id))
            onChange()
            dismiss()
        } catch { self.error = error.localizedDescription }
    }
}
