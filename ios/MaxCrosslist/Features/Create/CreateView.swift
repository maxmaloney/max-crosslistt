import PhotosUI
import SwiftUI
import UIKit

/// Create Listing tab: the whole flow lives on one screen that advances step by step.
struct CreateView: View {
    @EnvironmentObject private var app: AppState
    @StateObject private var flow = CreateFlow()
    @State private var showBulk = false

    var body: some View {
        NavigationStack {
            Group {
                switch flow.step {
                case .photos: PhotoStepView(flow: flow, showBulk: $showBulk)
                case .working: ProgressOverlay(title: flow.workingTitle, detail: flow.workingDetail)
                case .measurements: MeasurementsView(flow: flow)
                case .review: ReviewView(flow: flow)
                case .results: PublishResultsView(flow: flow)
                }
            }
            .animation(.snappy, value: flow.step)
            .navigationTitle(title)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                if flow.step != .photos && flow.step != .working {
                    ToolbarItem(placement: .cancellationAction) {
                        Button("Close") {
                            app.itemsChanged()
                            flow.reset()
                        }
                    }
                }
            }
            .background(Theme.background)
        }
        .sheet(isPresented: $showBulk) { BulkView().environmentObject(app) }
        .onChange(of: app.resumeItemID) { _, id in
            guard let id else { return }
            app.resumeItemID = nil
            Task { await flow.resume(itemID: id) }
        }
        .onAppear {
            flow.targets = Set(app.preferredMarketplaces)
            if let id = app.resumeItemID {
                app.resumeItemID = nil
                Task { await flow.resume(itemID: id) }
            }
        }
    }

    private var title: String {
        switch flow.step {
        case .photos: return "New Listing"
        case .working: return ""
        case .measurements: return "Measurements"
        case .review: return "Review"
        case .results: return "Crosslist"
        }
    }
}

// MARK: - Step 2: photos

struct PhotoStepView: View {
    @EnvironmentObject private var app: AppState
    @ObservedObject var flow: CreateFlow
    @Binding var showBulk: Bool
    @State private var picks: [PhotosPickerItem] = []
    @State private var showCamera = false
    @State private var showReorder = false
    @State private var editing: LocalPhoto?
    @State private var replacing: LocalPhoto?
    @State private var replacePick: PhotosPickerItem?
    @State private var showReplacePicker = false
    @State private var loading = false
    @State private var drafts: [LocalDraft] = []

    private let columns = [GridItem(.adaptive(minimum: 104), spacing: 10)]

    var body: some View {
        ScrollView {
            VStack(spacing: 16) {
                if let error = flow.error { ErrorBanner(message: error) }
                if !app.isConfigured {
                    ErrorBanner(message: "Connect to your server in Settings before creating a listing.")
                }
                if app.sharedPhotoCount > 0 {
                    Button {
                        flow.add(SharedInbox.take())
                        app.sharedPhotoCount = 0
                    } label: {
                        Label("Import \(app.sharedPhotoCount) shared photo\(app.sharedPhotoCount == 1 ? "" : "s")",
                              systemImage: "square.and.arrow.down")
                    }
                    .buttonStyle(SecondaryButtonStyle())
                }

                HStack(spacing: 12) {
                    Button { showCamera = true } label: { Label("Camera", systemImage: "camera.fill") }
                        .buttonStyle(SecondaryButtonStyle())
                        .disabled(!UIImagePickerController.isSourceTypeAvailable(.camera))
                    PhotosPicker(selection: $picks, maxSelectionCount: 16, matching: .images) {
                        Label("Library", systemImage: "photo.on.rectangle.angled")
                    }
                    .buttonStyle(SecondaryButtonStyle())
                }

                if loading { ProgressView("Loading photos") }

                if flow.photos.isEmpty {
                    emptyState
                } else {
                    LazyVGrid(columns: columns, spacing: 10) {
                        ForEach(Array(flow.photos.enumerated()), id: \.element.id) { index, photo in
                            tile(photo, index: index)
                        }
                    }
                    Text("The first photo is the cover on both marketplaces. Touch and hold a photo for more options.")
                        .font(.footnote).foregroundStyle(.secondary)
                        .frame(maxWidth: .infinity, alignment: .leading)
                    Button { showReorder = true } label: { Label("Reorder Photos", systemImage: "arrow.up.arrow.down") }
                        .buttonStyle(SecondaryButtonStyle())
                }

                if !drafts.isEmpty && flow.photos.isEmpty { offlineDrafts }
            }
            .padding(16)
        }
        .safeAreaInset(edge: .bottom) {
            VStack(spacing: 10) {
                Button {
                    Task { await flow.uploadAndAnalyze() }
                } label: {
                    Label("Identify Item", systemImage: "sparkles")
                }
                .buttonStyle(PrimaryButtonStyle())
                .disabled(flow.photos.isEmpty || !app.isConfigured)
                Button("Bulk mode: many items at once") { showBulk = true }
                    .font(.subheadline.weight(.medium))
                    .disabled(!app.isConfigured)
            }
            .padding(16)
            .background(.bar)
        }
        .onChange(of: picks) { _, items in
            guard !items.isEmpty else { return }
            loading = true
            Task {
                let images = await PhotoLoader.load(items)
                flow.add(images)
                picks = []
                loading = false
            }
        }
        .photosPicker(isPresented: $showReplacePicker, selection: $replacePick, matching: .images)
        .onChange(of: replacePick) { _, pick in
            guard let pick, let target = replacing else { return }
            Task {
                if let image = await PhotoLoader.load([pick]).first,
                   let index = flow.photos.firstIndex(where: { $0.id == target.id }) {
                    flow.photos[index].image = PhotoEditing.normalized(image)
                }
                replacePick = nil
                replacing = nil
            }
        }
        .fullScreenCover(isPresented: $showCamera) {
            CameraPicker { image in flow.add([image]) }.ignoresSafeArea()
        }
        .sheet(isPresented: $showReorder) { ReorderSheet(photos: $flow.photos) }
        .sheet(item: $editing) { photo in
            PhotoEditorView(image: photo.image) { edited in
                if let index = flow.photos.firstIndex(where: { $0.id == photo.id }) { flow.photos[index].image = edited }
            }
        }
        .onAppear { drafts = DraftStore.all() }
    }

    private var emptyState: some View {
        VStack(spacing: 10) {
            Image(systemName: "camera.viewfinder").font(.system(size: 44)).foregroundStyle(.tertiary)
            Text("Add photos of one item").font(.headline)
            Text("Front, back, tags and any flaws. Tag photos make brand, size and era far more accurate. "
                 + "A measuring tape in a photo can be read for you to confirm.")
                .font(.subheadline).foregroundStyle(.secondary).multilineTextAlignment(.center)
        }
        .padding(.vertical, 36).padding(.horizontal, 12)
    }

    private var offlineDrafts: some View {
        Card {
            Text("Offline drafts").font(.headline)
            ForEach(drafts) { draft in
                HStack {
                    VStack(alignment: .leading) {
                        Text("\(draft.photoCount) photo\(draft.photoCount == 1 ? "" : "s")")
                        Text(draft.created.formatted(date: .abbreviated, time: .shortened))
                            .font(.caption).foregroundStyle(.secondary)
                    }
                    Spacer()
                    Button("Resume") {
                        flow.error = nil
                        flow.add(DraftStore.images(draft))
                        DraftStore.delete(draft)
                        drafts = DraftStore.all()
                    }
                    .buttonStyle(.bordered)
                    Button(role: .destructive) {
                        DraftStore.delete(draft)
                        drafts = DraftStore.all()
                    } label: { Image(systemName: "trash") }
                }
            }
        }
    }

    private func tile(_ photo: LocalPhoto, index: Int) -> some View {
        Color.clear
            .aspectRatio(1, contentMode: .fit)
            .overlay { Image(uiImage: photo.image).resizable().scaledToFill() }
            .clipShape(RoundedRectangle(cornerRadius: 14, style: .continuous))
            .overlay(alignment: .topLeading) {
                if index == 0 { Pill(text: "Cover", color: .white).background(.black.opacity(0.6), in: Capsule()).padding(6) }
            }
            .contentShape(RoundedRectangle(cornerRadius: 14))
            .onTapGesture { editing = photo }
            .contextMenu {
                Button { editing = photo } label: { Label("Edit (crop, rotate, background)", systemImage: "slider.horizontal.3") }
                if index != 0 {
                    Button {
                        withAnimation { flow.photos.move(fromOffsets: IndexSet(integer: index), toOffset: 0) }
                    } label: { Label("Make Cover", systemImage: "star") }
                }
                Button {
                    replacing = photo
                    showReplacePicker = true
                } label: { Label("Replace", systemImage: "arrow.triangle.2.circlepath") }
                Button(role: .destructive) {
                    withAnimation { flow.photos.removeAll { $0.id == photo.id } }
                } label: { Label("Remove", systemImage: "trash") }
            }
    }
}

enum PhotoLoader {
    /// Loads picks one at a time straight to compressed JPEG, so a 100-photo bulk pick stays small in memory.
    static func loadJPEGs(_ items: [PhotosPickerItem]) async -> [Data] {
        var out: [Data] = []
        for item in items {
            guard let data = try? await item.loadTransferable(type: Data.self), let image = UIImage(data: data),
                  let jpeg = PhotoEditing.jpeg(image) else { continue }
            out.append(jpeg)
        }
        return out
    }

    static func load(_ items: [PhotosPickerItem]) async -> [UIImage] {
        var images: [UIImage] = []
        for item in items {
            if let data = try? await item.loadTransferable(type: Data.self), let image = UIImage(data: data) {
                images.append(image)
            }
        }
        return images
    }
}

struct ReorderSheet: View {
    @Binding var photos: [LocalPhoto]
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationStack {
            List {
                ForEach(photos) { photo in
                    HStack(spacing: 14) {
                        Image(uiImage: photo.image).resizable().scaledToFill()
                            .frame(width: 56, height: 56).clipShape(RoundedRectangle(cornerRadius: 10))
                        Text(photos.first?.id == photo.id ? "Cover photo" : "Photo")
                    }
                }
                .onMove { photos.move(fromOffsets: $0, toOffset: $1) }
                .onDelete { photos.remove(atOffsets: $0) }
            }
            .environment(\.editMode, .constant(.active))
            .navigationTitle("Reorder Photos")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Done") { dismiss() } } }
        }
    }
}

struct CameraPicker: UIViewControllerRepresentable {
    var onImage: (UIImage) -> Void
    @Environment(\.dismiss) private var dismiss

    func makeUIViewController(context: Context) -> UIImagePickerController {
        let picker = UIImagePickerController()
        picker.sourceType = .camera
        picker.delegate = context.coordinator
        return picker
    }

    func updateUIViewController(_ controller: UIImagePickerController, context: Context) {}
    func makeCoordinator() -> Coordinator { Coordinator(self) }

    final class Coordinator: NSObject, UIImagePickerControllerDelegate, UINavigationControllerDelegate {
        let parent: CameraPicker
        init(_ parent: CameraPicker) { self.parent = parent }

        func imagePickerController(_ picker: UIImagePickerController,
                                   didFinishPickingMediaWithInfo info: [UIImagePickerController.InfoKey: Any]) {
            if let image = info[.originalImage] as? UIImage { parent.onImage(image) }
            parent.dismiss()
        }

        func imagePickerControllerDidCancel(_ picker: UIImagePickerController) { parent.dismiss() }
    }
}
