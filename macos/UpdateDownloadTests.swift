// Standalone tests. Compile with UpdateFeed.swift and UpdateDownload.swift.
import Foundation

@main
struct UpdateDownloadTests {
    static func main() async throws {
        for host in ["release-assets.githubusercontent.com", "objects.githubusercontent.com"] {
            let url = URL(string: "https://\(host)/asset?signature=test")!
            precondition(UpdateDownload.permitsRedirect(url))
        }
        for address in ["http://release-assets.githubusercontent.com/file",
                        "https://objects.githubusercontent.com.untrusted.invalid/file",
                        "https://user@objects.githubusercontent.com/file",
                        "https://objects.githubusercontent.com:8443/file",
                        "https://github.com/other/repository", "file:///local"] {
            precondition(!UpdateDownload.permitsRedirect(URL(string: address)!))
        }

        let files = FileManager.default
        let directory = URL(fileURLWithPath: files.currentDirectoryPath)
            .appendingPathComponent(".local").appendingPathComponent(UUID().uuidString)
        try files.createDirectory(at: directory, withIntermediateDirectories: true)
        defer { try? files.removeItem(at: directory) }
        let output = directory.appendingPathComponent("release.dmg")
        let release = AppRelease(version: "1.2.3", page: URL(string: "https://example.invalid")!,
                                 download: URL(string: "https://example.invalid/forged.dmg")!,
                                 digest: "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
                                 size: 3)
        do {
            try await UpdateDownload.fetch(release, to: output)
            fatalError("Accepted an external download")
        } catch let error as URLError { precondition(error.code == .badURL) }

        func stream(_ strings: [String], error: Error? = nil) -> AsyncThrowingStream<Data, Error> {
            AsyncThrowingStream { writer in
                for string in strings { writer.yield(Data(string.utf8)) }
                writer.finish(throwing: error)
            }
        }
        for chunks in [stream(["ab"]), stream(["a", "bc", "d"]), stream(["bad"]),
                       stream(["abc"], error: URLError(.networkConnectionLost))] {
            do {
                try await UpdateDownload.save(chunks, for: release, to: output)
                fatalError("Accepted an incomplete or changed file")
            } catch is URLError {}
            let leftovers = try files.contentsOfDirectory(atPath: directory.path)
            precondition(leftovers.isEmpty)
        }
        let waiting = AsyncThrowingStream.makeStream(of: Data.self)
        let transfer = Task { try await UpdateDownload.save(waiting.stream, for: release, to: output) }
        waiting.continuation.yield(Data("a".utf8))
        transfer.cancel()
        do {
            try await transfer.value
            fatalError("Ignored cancellation")
        } catch is CancellationError {}
        try await UpdateDownload.save(stream(["a", "bc"]), for: release, to: output)
        do {
            try await UpdateDownload.save(stream(["abc"]), for: release, to: output)
            fatalError("Replaced a preexisting file")
        } catch let error as CocoaError { precondition(error.code == .fileWriteFileExists) }
        let saved = try Data(contentsOf: output)
        let entries = try files.contentsOfDirectory(atPath: directory.path)
        precondition(saved == Data("abc".utf8) && entries == ["release.dmg"])
        print("Passed update host, size, digest, transfer error, cancellation and staging checks.")
    }
}
