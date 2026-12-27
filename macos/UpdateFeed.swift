import Foundation

struct AppRelease: Sendable, Equatable {
    let version: String
    let page: URL
    let download: URL
    let digest: String
    let size: Int64

    static let sizeLimit: Int64 = 512 * 1024 * 1024
}

enum UpdateFeed {
    private static let endpoint = URL(string: "https://api.github.com/repos/tmartine68/InSituTeX/releases/latest")!
    private static let releases = "https://github.com/tmartine68/InSituTeX/releases"
    private static let metadataLimit = 512 * 1024

    private struct Release: Decodable {
        let tag_name, html_url: String
        let draft, prerelease: Bool
        let assets: [Asset]

        struct Asset: Decodable {
            let name, state, browser_download_url: String
            let digest: String?
            let size: Int64
        }
    }

    // Accept only the three decimal components used in the app's Info.plist.
    private static func components(_ version: String) -> [Int]? {
        let fields = version.split(separator: ".", maxSplits: 3, omittingEmptySubsequences: false)
        guard fields.count == 3 else { return nil }
        var numbers: [Int] = []
        for field in fields {
            guard field == "0" || field.first != "0",
                  field.utf8.allSatisfy({ (48...57).contains($0) }),
                  let number = Int(field) else { return nil }
            numbers.append(number)
        }
        return numbers
    }

    static func isNewer(_ version: String, than current: String) -> Bool {
        guard let candidate = components(version), let installed = components(current) else { return false }
        return installed.lexicographicallyPrecedes(candidate)
    }

    static func parse(_ data: Data, current: String, preview: Bool = false) throws -> AppRelease? {
        guard data.count <= metadataLimit,
              let release = try? JSONDecoder().decode(Release.self, from: data) else {
            throw URLError(.cannotParseResponse)
        }
        guard !release.draft, !release.prerelease else { return nil }
        let tag = release.tag_name
        let version = String(tag.dropFirst())
        guard tag.first == "v", components(version) != nil, components(current) != nil else {
            throw URLError(.cannotParseResponse)
        }
        // The private Desktop preview may precede the release with the same
        // marketing version. Installation always requires a higher build.
        guard isNewer(version, than: current) || (preview && version == current) else { return nil }

        // Construct both destinations locally. Never open a URL from the feed.
        let name = "InSituTeX-\(version)-macOS-arm64.dmg"
        let page = "\(releases)/tag/\(tag)"
        let download = "\(releases)/download/\(tag)/\(name)"
        let matches = release.assets.filter { $0.name == name }
        guard release.html_url == page, matches.count == 1, let asset = matches.first,
              asset.state == "uploaded", asset.browser_download_url == download,
              (1...AppRelease.sizeLimit).contains(asset.size),
              let digest = asset.digest, digest.hasPrefix("sha256:"), digest.utf8.count == 71,
              digest.utf8.dropFirst(7).allSatisfy({ (48...57).contains($0) || (97...102).contains($0) }) else {
            throw URLError(.cannotParseResponse)
        }
        return AppRelease(version: version, page: URL(string: page)!, download: URL(string: download)!,
                          digest: String(digest.dropFirst(7)), size: asset.size)
    }

    private final class NoRedirects: NSObject, URLSessionTaskDelegate {
        func urlSession(_ session: URLSession, task: URLSessionTask,
                        willPerformHTTPRedirection response: HTTPURLResponse, newRequest request: URLRequest,
                        completionHandler: @escaping (URLRequest?) -> Void) {
            completionHandler(nil)
        }
    }

    static func check(current: String, preview: Bool = false) async throws -> AppRelease? {
        let config = URLSessionConfiguration.ephemeral
        config.httpShouldSetCookies = false
        config.httpCookieStorage = nil
        config.urlCredentialStorage = nil
        config.urlCache = nil
        config.timeoutIntervalForRequest = 10
        config.timeoutIntervalForResource = 20
        let session = URLSession(configuration: config)
        defer { session.invalidateAndCancel() }
        var request = URLRequest(url: endpoint)
        request.setValue("application/vnd.github+json", forHTTPHeaderField: "Accept")
        request.setValue("InSituTeX", forHTTPHeaderField: "User-Agent")
        let (bytes, response) = try await session.bytes(for: request, delegate: NoRedirects())
        guard let http = response as? HTTPURLResponse, http.url == endpoint, http.statusCode == 200 else {
            throw URLError(.badServerResponse)
        }
        guard http.expectedContentLength <= metadataLimit else { throw URLError(.dataLengthExceedsMaximum) }
        var data = Data()
        for try await byte in bytes {
            guard data.count < metadataLimit else { throw URLError(.dataLengthExceedsMaximum) }
            data.append(byte)
        }
        try Task.checkCancellation()
        return try parse(data, current: current, preview: preview)
    }
}
