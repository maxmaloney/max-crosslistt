import UIKit
import UniformTypeIdentifiers

/// Share Sheet target: "Share > Max Crosslist" from Photos or any app.
/// Photos are dropped into the shared app-group inbox; the main app offers to import them
/// the next time Create Listing opens.
final class ShareViewController: UIViewController {
    private let groupID = "group.com.maxcrosslist.app"
    private let label = UILabel()

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = .systemBackground
        label.text = "Saving photos…"
        label.font = .preferredFont(forTextStyle: .headline)
        label.textAlignment = .center
        label.numberOfLines = 0
        label.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(label)
        NSLayoutConstraint.activate([
            label.centerYAnchor.constraint(equalTo: view.centerYAnchor),
            label.leadingAnchor.constraint(equalTo: view.leadingAnchor, constant: 24),
            label.trailingAnchor.constraint(equalTo: view.trailingAnchor, constant: -24),
        ])
        Task { await importPhotos() }
    }

    private func importPhotos() async {
        guard let folder = FileManager.default.containerURL(forSecurityApplicationGroupIdentifier: groupID)?
            .appendingPathComponent("Inbox", isDirectory: true) else {
            await finish("Couldn't open shared storage. Open Max Crosslist and add the photos there.")
            return
        }
        try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        let providers = (extensionContext?.inputItems as? [NSExtensionItem] ?? [])
            .flatMap { $0.attachments ?? [] }
            .filter { $0.hasItemConformingToTypeIdentifier(UTType.image.identifier) }
        var saved = 0
        let stamp = Int(Date().timeIntervalSince1970 * 1000)
        for (index, provider) in providers.enumerated() {
            guard let data = await loadImageData(provider), let image = UIImage(data: data),
                  let jpeg = image.jpegData(compressionQuality: 0.9) else { continue }
            let file = folder.appendingPathComponent(String(format: "%d-%03d.jpg", stamp, index))
            if (try? jpeg.write(to: file, options: .atomic)) != nil { saved += 1 }
        }
        await finish(saved == 0 ? "No photos could be read."
                                : "\(saved) photo\(saved == 1 ? "" : "s") ready. Open Max Crosslist to continue.")
    }

    private func loadImageData(_ provider: NSItemProvider) async -> Data? {
        await withCheckedContinuation { continuation in
            provider.loadDataRepresentation(forTypeIdentifier: UTType.image.identifier) { data, _ in
                continuation.resume(returning: data)
            }
        }
    }

    @MainActor
    private func finish(_ message: String) async {
        label.text = message
        try? await Task.sleep(nanoseconds: 1_300_000_000)
        extensionContext?.completeRequest(returningItems: nil)
    }
}
