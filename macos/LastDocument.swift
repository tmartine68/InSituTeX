import Foundation
import CryptoKit

// Keep only the locations and fingerprints of trusted inputs. The editor
// never receives paths and cannot request an arbitrary path on the Mac.
struct LastDocument: Codable {
    struct Input: Codable {
        let url: URL
        let digest: Data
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
        precondition(Bundle.main.bundleIdentifier == "local.pagetex.smoke")
        UserDefaults.standard.removeObject(forKey: key)
    }
    #endif

    // Save As may have renamed the destination ZIP. Its internal main
    // filename still comes from the original suggested archive name.
    init(saved url: URL, suggested: String, data: Data) {
        archive = suggested.hasSuffix(".zip")
        root = archive ? String(suggested.dropLast(4)) + ".tex" : url.lastPathComponent
        inputs = [Input(url: url, digest: Data(SHA256.hash(data: data)))]
    }

    // The folder picker replaces the companion files, never the main file.
    // Remember only dependencies consumed by a completed import.
    init?(root: String, hashes: [String: String], selected: [URL], folder: URL?) {
        guard root.hasSuffix(".tex"), hashes[root] != nil else { return nil }
        var files: [Input] = []
        for (name, hash) in hashes {
            guard name == (name as NSString).lastPathComponent,
                  ["tex","bib","bst","pdf","png","jpg","jpeg"].contains((name as NSString).pathExtension),
                  let digest = Data(base64Encoded: hash), digest.count == 32 else { return nil }
            let url: URL
            if let folder, name != root {
                url = folder.appendingPathComponent(name)
                guard url.deletingLastPathComponent().standardizedFileURL.path == folder.standardizedFileURL.path
                else { return nil }
            } else {
                let matches = selected.filter { $0.lastPathComponent == name }
                guard matches.count == 1 else { return nil }
                url = matches[0]
            }
            files.append(Input(url: url, digest: digest))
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
            let url = input.url, name = url.lastPathComponent
            let data: Data
            do {
                let attributes = try FileManager.default.attributesOfItem(atPath: url.path)
                guard attributes[.type] as? FileAttributeType == .typeRegular else {
                    throw CocoaError(.fileReadUnsupportedScheme)
                }
                let handle = try FileHandle(forReadingFrom: url)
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
