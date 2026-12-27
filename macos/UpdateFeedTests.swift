#if UPDATE_FEED_TESTS
import Foundation

// Compile alongside UpdateFeed.swift. Optional arguments name saved GitHub
// 1.9.4 release responses. No credentials, network or app preferences needed.
@main
struct UpdateFeedTests {
    static func main() throws {
        let releases = "https://github.com/tmartine68/InSituTeX/releases"
        let name = "InSituTeX-1.10.0-macOS-arm64.dmg"
        let page = releases + "/tag/v1.10.0"
        let download = releases + "/download/v1.10.0/" + name
        let hash = String(repeating: "ab01", count: 16)
        let asset: [String: Any] = ["name": name, "browser_download_url": download, "size": 1024,
                                    "digest": "sha256:" + hash, "state": "uploaded"]
        let release: [String: Any] = ["tag_name": "v1.10.0", "html_url": page,
                                      "draft": false, "prerelease": false, "assets": [asset]]
        func parse(_ changes: [String: Any] = [:], current: String = "1.9.4") throws -> AppRelease? {
            let data = try JSONSerialization.data(withJSONObject: release.merging(changes) { _, new in new })
            return try UpdateFeed.parse(data, current: current)
        }
        func reject(_ changes: [String: Any]) throws {
            do {
                _ = try parse(changes)
                preconditionFailure("Accepted invalid release metadata: \(changes)")
            } catch let error as URLError where error.code == .cannotParseResponse {}
        }
        let other = asset.merging(["name": "SHA256SUMS.txt", "digest": NSNull()]) { _, new in new }
        let found = try parse(["assets": [other, asset]])
        precondition(found == AppRelease(version: "1.10.0", page: URL(string: page)!,
                                         download: URL(string: download)!, digest: hash, size: 1024))
        precondition(UpdateFeed.isNewer("2.0.0", than: "1.99.11"))
        precondition(UpdateFeed.isNewer("1.0.10", than: "1.0.9"))
        let published = try JSONSerialization.data(withJSONObject: release)
        let same = try UpdateFeed.parse(published, current: "1.10.0", preview: true)
        let older = try UpdateFeed.parse(published, current: "1.10.1", preview: true)
        precondition(same == found && older == nil)
        for current in ["1.10.0", "1.10.1", "2.0.0"] {
            let result = try parse(current: current)
            precondition(result == nil)
        }
        for flag in ["draft", "prerelease"] {
            let result = try parse([flag: true])
            precondition(result == nil)
        }
        for tag in ["1.10.0", "v1.10", "v1.10.0-beta", "v1.10.0.0", "v1.010.0", "v1.１０.0",
                    "v2.0.+1", "v2..1", "v1.10.0\n", "v999999999999999999999.0.0"] {
            try reject(["tag_name": tag])
        }
        try reject(["html_url": "https://example.org/release"])
        try reject(["assets": [asset, asset]])
        try reject(["assets": [other]])
        let invalidAssets: [[String: Any]] = [
            ["name": name + ".zip"], ["state": "starter"], ["size": 0], ["size": -1],
            ["size": AppRelease.sizeLimit + 1], ["digest": NSNull()], ["digest": hash],
            ["digest": "sha256:" + hash.dropFirst()], ["digest": "sha256:g" + hash.dropFirst()],
            ["browser_download_url": "http" + download.dropFirst(5)],
            ["browser_download_url": "https://github.com.example.org/" + name],
            ["browser_download_url": download + "?redirect=1"]
        ]
        for changed in invalidAssets {
            try reject(["assets": [asset.merging(changed) { _, new in new }]])
        }
        try reject(["body": String(repeating: "x", count: 512 * 1024)])
        print("Passed version comparison, stable release, URL, size and SHA-256 metadata checks.")

        for path in CommandLine.arguments.dropFirst() {
            let data = try Data(contentsOf: URL(fileURLWithPath: path))
            let result = try UpdateFeed.parse(data, current: "1.9.3")
            precondition(result?.version == "1.9.4" && result?.size == 53_234_528)
            precondition(result?.digest == "bf2776ae68809b7d1f295ab938cc443fa780f2cb8cb27256430c170c794cab32")
            let installed = try UpdateFeed.parse(data, current: "1.9.4")
            precondition(installed == nil)
            print("Verified public 1.9.4 metadata when upgrading from 1.9.3 and when already current.")
        }
    }
}
#endif
