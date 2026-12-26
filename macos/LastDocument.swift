import Foundation
import CryptoKit
import Darwin

// Only native code sees the location on the Mac. Each project path stays
// relative to the selected folder, including after a relaunch.
struct LastDocument: Codable {
    struct Input: Codable {
        let url: URL
        let digest: Data
        // nil for an individually picked file or an older flat bookmark.
        // Otherwise url is the selected project directory.
        let relativePath: String?
        var name: String { relativePath ?? url.lastPathComponent }

        // Walk each component relative to an open directory descriptor.
        // A swapped-in symlink must not turn a saved key into a host path.
        func openRegular() throws -> FileHandle {
            let flags = O_RDONLY | O_NOFOLLOW | O_CLOEXEC
            let failure = CocoaError(.fileReadUnsupportedScheme)
            let fd: Int32
            if let relativePath {
                guard LastDocument.validKey(relativePath) else { throw failure }
                var parent = Darwin.open(url.path, flags | O_DIRECTORY)
                guard parent >= 0 else { throw failure }
                defer { Darwin.close(parent) }
                let parts = relativePath.components(separatedBy: "/")
                for part in parts.dropLast() {
                    let next = Darwin.openat(parent, part, flags | O_DIRECTORY)
                    guard next >= 0 else { throw failure }
                    Darwin.close(parent)
                    parent = next
                }
                fd = Darwin.openat(parent, parts.last!, flags | O_NONBLOCK)
            } else {
                fd = Darwin.open(url.path, flags | O_NONBLOCK)
            }
            guard fd >= 0 else { throw failure }
            var info = stat()
            guard fstat(fd, &info) == 0, info.st_mode & S_IFMT == S_IFREG else {
                Darwin.close(fd)
                throw failure
            }
            return FileHandle(fileDescriptor: fd, closeOnDealloc: true)
        }
    }
    let root: String
    let inputs: [Input]
    let archive: Bool

    // Keep the same key so the last trusted document survives the app rename.
    private static let key = "PageTeXLastDocument"

    static func previous() throws -> LastDocument? {
        guard let data = UserDefaults.standard.data(forKey: key) else { return nil }
        return try PropertyListDecoder().decode(Self.self, from: data)
    }

    func remember() {
        UserDefaults.standard.set(try? PropertyListEncoder().encode(self), forKey: Self.key)
    }

    #if INSITUTEX_SMOKE
    static func clearTestHistory() {
        #if INSITUTEX_OVERLEAF
        precondition(Bundle.main.bundleIdentifier == "local.pagetex.overleaf-tests")
        #else
        precondition(Bundle.main.bundleIdentifier == "local.pagetex.smoke")
        #endif
        UserDefaults.standard.removeObject(forKey: key)
    }
    #endif

    // Save As may have renamed the destination ZIP. Its internal main
    // filename still comes from the original suggested archive name.
    init(saved url: URL, suggested: String, data: Data, projectRoot: String? = nil) {
        archive = suggested.hasSuffix(".zip")
        let filename = String(suggested.dropLast(4)) + ".tex"
        if archive, let projectRoot, Self.validKey(projectRoot),
           (projectRoot as NSString).lastPathComponent == filename {
            root = projectRoot
        } else {
            root = archive ? filename : url.lastPathComponent
        }
        inputs = [Input(url: url, digest: Data(SHA256.hash(data: data)), relativePath: nil)]
    }

    private static func validKey(_ name: String) -> Bool {
        let forbidden = CharacterSet.controlCharacters.union(CharacterSet(charactersIn: "\\:"))
        return name.components(separatedBy: "/").allSatisfy { part in
            !part.isEmpty && !part.hasSuffix(".") && !part.hasSuffix(" ") &&
            ![".git", ".gitmodules", "git~1"].contains(part.lowercased()) &&
            part.rangeOfCharacter(from: forbidden) == nil
        }
    }

    // The folder picker replaces the companion files, never the main file.
    // Remember only dependencies consumed by a completed import.
    init?(root: String, hashes: [String: String], selected: [URL], folder: URL?) {
        guard root.hasSuffix(".tex"), hashes[root] != nil else { return nil }
        var files: [Input] = []
        for (name, hash) in hashes {
            guard Self.validKey(name),
                  ["tex","bib","bst","sty","cls","pdf","png","jpg","jpeg"].contains((name as NSString).pathExtension),
                  let digest = Data(base64Encoded: hash), digest.count == 32 else { return nil }
            let input: Input
            if let folder {
                if name == root {
                    let path = folder.appendingPathComponent(name).standardizedFileURL.path
                    guard selected.contains(where: { $0.standardizedFileURL.path == path }) else { return nil }
                }
                input = Input(url: folder, digest: digest, relativePath: name)
            } else {
                let matches = selected.filter { $0.lastPathComponent == name }
                guard matches.count == 1 else { return nil }
                input = Input(url: matches[0], digest: digest, relativePath: nil)
            }
            // Reject symlinks and special files before the first compile.
            guard let handle = try? input.openRegular() else { return nil }
            try? handle.close()
            files.append(input)
        }
        self.root = root
        inputs = files
        archive = false
    }

    struct ReadFailure: LocalizedError {
        let errorDescription: String?
        init(_ message: String) { errorDescription = message }
    }

    func read() throws -> [String: String] {
        var remaining = archive ? 16_000_000 : 11_000_000
        var files: [String: String] = [:]
        for input in inputs {
            let name = input.name
            guard files[name] == nil else { throw ReadFailure("Duplicate input “\(name)”.") }
            let data: Data
            do {
                let handle = try input.openRegular()
                defer { try? handle.close() }
                data = try handle.read(upToCount: remaining + 1) ?? Data()
            } catch {
                throw ReadFailure("\(editorName) couldn’t read “\(name)”.")
            }
            // TeX can run code. Only compile the same bytes that the user
            // explicitly opened or saved, including each project dependency.
            guard data.count <= remaining, Data(SHA256.hash(data: data)) == input.digest else {
                throw ReadFailure("“\(name)” has changed on disk.")
            }
            remaining -= data.count
            files[name] = data.base64EncodedString()
        }
        return files
    }
}
