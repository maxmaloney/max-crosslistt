import UIKit

/// Offline drafts. When the server can't be reached, the photos you picked are kept on the phone
/// and can be resumed later, so a bad signal at the thrift store never loses work.
struct LocalDraft: Identifiable, Hashable {
    let id: String
    let created: Date
    let photoCount: Int
    let folder: URL
}

enum DraftStore {
    private static var root: URL {
        let url = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0]
            .appendingPathComponent("OfflineDrafts", isDirectory: true)
        try? FileManager.default.createDirectory(at: url, withIntermediateDirectories: true)
        return url
    }

    @discardableResult
    static func save(_ images: [UIImage]) -> LocalDraft? {
        guard !images.isEmpty else { return nil }
        let id = UUID().uuidString
        let folder = root.appendingPathComponent(id, isDirectory: true)
        do {
            try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
            for (index, image) in images.enumerated() {
                guard let data = PhotoEditing.jpeg(image) else { continue }
                try data.write(to: folder.appendingPathComponent(String(format: "%03d.jpg", index)), options: .atomic)
            }
            return LocalDraft(id: id, created: Date(), photoCount: images.count, folder: folder)
        } catch {
            try? FileManager.default.removeItem(at: folder)
            return nil
        }
    }

    static func all() -> [LocalDraft] {
        let fm = FileManager.default
        guard let folders = try? fm.contentsOfDirectory(at: root, includingPropertiesForKeys: [.creationDateKey]) else { return [] }
        return folders.compactMap { folder in
            let files = (try? fm.contentsOfDirectory(atPath: folder.path))?.filter { $0.hasSuffix(".jpg") } ?? []
            guard !files.isEmpty else { return nil }
            let created = (try? folder.resourceValues(forKeys: [.creationDateKey]))?.creationDate ?? Date()
            return LocalDraft(id: folder.lastPathComponent, created: created, photoCount: files.count, folder: folder)
        }
        .sorted { $0.created > $1.created }
    }

    static func images(_ draft: LocalDraft) -> [UIImage] {
        let names = ((try? FileManager.default.contentsOfDirectory(atPath: draft.folder.path)) ?? []).sorted()
        return names.compactMap { UIImage(contentsOfFile: draft.folder.appendingPathComponent($0).path) }
    }

    static func delete(_ draft: LocalDraft) {
        try? FileManager.default.removeItem(at: draft.folder)
    }
}
