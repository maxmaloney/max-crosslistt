import SwiftUI
import UIKit

/// Optional photo tools. Edits apply to a working copy; nothing changes until Done is tapped.
struct PhotoEditorView: View {
    let original: UIImage
    var onDone: (UIImage) -> Void

    @Environment(\.dismiss) private var dismiss
    @State private var base: UIImage          // after crops, rotations and background changes
    @State private var exposure = 0.0
    @State private var sharpen = 0.0
    @State private var preview: UIImage
    @State private var working = false
    @State private var note: String?

    init(image: UIImage, onDone: @escaping (UIImage) -> Void) {
        original = image
        self.onDone = onDone
        _base = State(initialValue: image)
        _preview = State(initialValue: image)
    }

    var body: some View {
        NavigationStack {
            VStack(spacing: 0) {
                ZStack {
                    Color.black
                    Image(uiImage: preview).resizable().scaledToFit()
                    if working { ProgressView().controlSize(.large).tint(.white) }
                }
                .frame(maxHeight: .infinity)

                ScrollView {
                    VStack(alignment: .leading, spacing: 16) {
                        if let note { Text(note).font(.footnote).foregroundStyle(Theme.caution) }
                        ScrollView(.horizontal, showsIndicators: false) {
                            HStack(spacing: 10) {
                                tool("Rotate", "rotate.right") { base = PhotoEditing.rotate90(base) }
                                tool("Auto Crop", "crop") {
                                    if let out = await PhotoEditing.autoCrop(base) { base = out } else { note = "Couldn't find the item to crop around." }
                                }
                                tool("Square", "square") { base = PhotoEditing.crop(base, aspect: 1) }
                                tool("4:5", "rectangle.portrait") { base = PhotoEditing.crop(base, aspect: 4.0 / 5.0) }
                                tool("White BG", "person.and.background.dotted") {
                                    if let out = await PhotoEditing.whiteBackground(base) { base = out } else { note = "Couldn't separate the item from the background." }
                                }
                                tool("Reset", "arrow.uturn.backward") {
                                    base = original
                                    exposure = 0
                                    sharpen = 0
                                }
                            }
                        }
                        slider("Brightness", value: $exposure, range: -1...1)
                        slider("Sharpen", value: $sharpen, range: 0...1)
                        Text("These tools only change framing, exposure, sharpness and background. They never alter "
                             + "the item's colour, graphics or flaws.")
                            .font(.caption).foregroundStyle(.secondary)
                    }
                    .padding(16)
                }
                .frame(maxHeight: 280)
            }
            .navigationTitle("Edit Photo")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Done") {
                        onDone(PhotoEditing.adjust(base, exposure: exposure, sharpen: sharpen))
                        dismiss()
                    }
                    .disabled(working)
                }
            }
            .onChange(of: exposure) { _, _ in refresh() }
            .onChange(of: sharpen) { _, _ in refresh() }
        }
    }

    private func refresh() {
        preview = PhotoEditing.adjust(base, exposure: exposure, sharpen: sharpen)
    }

    private func tool(_ title: String, _ icon: String, action: @escaping () async -> Void) -> some View {
        Button {
            Haptics.tap()
            note = nil
            working = true
            Task {
                await action()
                refresh()
                working = false
            }
        } label: {
            VStack(spacing: 6) {
                Image(systemName: icon).font(.title3)
                Text(title).font(.caption)
            }
            .frame(width: 76, height: 64)
            .background(Color(.tertiarySystemFill), in: RoundedRectangle(cornerRadius: 12, style: .continuous))
        }
        .buttonStyle(.plain)
        .disabled(working)
    }

    private func slider(_ title: String, value: Binding<Double>, range: ClosedRange<Double>) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(title).font(.subheadline.weight(.medium))
            Slider(value: value, in: range)
        }
    }
}
