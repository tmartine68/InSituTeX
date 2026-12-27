import CryptoKit
import Foundation

enum UpdateDownload {
    // The initial URL comes from the pinned release path. Only GitHub's
    // release storage may serve the redirected request, with no credentials.
    static func permitsRedirect(_ url: URL) -> Bool {
        guard url.scheme == "https", url.user == nil, url.password == nil, url.port == nil,
              url.fragment == nil, let host = url.host else { return false }
        return host == "release-assets.githubusercontent.com" || host == "objects.githubusercontent.com"
    }

    private static func request(_ url: URL) -> URLRequest {
        var request = URLRequest(url: url)
        request.setValue("InSituTeX", forHTTPHeaderField: "User-Agent")
        request.setValue("application/octet-stream", forHTTPHeaderField: "Accept")
        request.setValue("identity", forHTTPHeaderField: "Accept-Encoding")
        return request
    }

    private final class Transfer: NSObject, URLSessionDataDelegate {
        let release: AppRelease
        let chunks = AsyncThrowingStream.makeStream(of: Data.self, bufferingPolicy: .bufferingOldest(256))

        init(_ release: AppRelease) { self.release = release }

        func urlSession(_ session: URLSession, task: URLSessionTask,
                        willPerformHTTPRedirection response: HTTPURLResponse, newRequest next: URLRequest,
                        completionHandler: @escaping (URLRequest?) -> Void) {
            guard response.url == release.download, let url = next.url, permitsRedirect(url) else {
                completionHandler(nil)
                return
            }
            completionHandler(request(url))
        }

        func urlSession(_ session: URLSession, dataTask: URLSessionDataTask, didReceive response: URLResponse,
                        completionHandler: @escaping (URLSession.ResponseDisposition) -> Void) {
            guard let http = response as? HTTPURLResponse, http.statusCode == 200,
                  let url = http.url, url == release.download || permitsRedirect(url),
                  http.expectedContentLength == -1 || http.expectedContentLength == release.size else {
                chunks.continuation.finish(throwing: URLError(.badServerResponse))
                completionHandler(.cancel)
                return
            }
            completionHandler(.allow)
        }

        func urlSession(_ session: URLSession, dataTask: URLSessionDataTask, didReceive data: Data) {
            if case .enqueued = chunks.continuation.yield(data) { return }
            chunks.continuation.finish(throwing: URLError(.cannotWriteToFile))
            dataTask.cancel()
        }

        func urlSession(_ session: URLSession, task: URLSessionTask, didCompleteWithError error: Error?) {
            // A redirected URL may include a temporary token. Keep it out of error messages.
            if let error {
                let code = (error as? URLError)?.code ?? .networkConnectionLost
                chunks.continuation.finish(throwing: URLError(code))
            } else {
                chunks.continuation.finish()
            }
        }
    }

    static func fetch(_ release: AppRelease, to destination: URL) async throws {
        let path = "https://github.com/tmartine68/InSituTeX/releases/download/v\(release.version)/InSituTeX-\(release.version)-macOS-arm64.dmg"
        guard release.download.absoluteString == path, (1...AppRelease.sizeLimit).contains(release.size)
        else { throw URLError(.badURL) }
        try Task.checkCancellation()
        let config = URLSessionConfiguration.ephemeral
        config.httpCookieStorage = nil
        config.httpShouldSetCookies = false
        config.urlCredentialStorage = nil
        config.urlCache = nil
        config.timeoutIntervalForRequest = 30
        config.timeoutIntervalForResource = 600
        let transfer = Transfer(release)
        let session = URLSession(configuration: config, delegate: transfer, delegateQueue: nil)
        defer { session.invalidateAndCancel() }
        session.dataTask(with: request(release.download)).resume()
        try await save(transfer.chunks.stream, for: release, to: destination)
    }

    // Hash and count as chunks arrive. Publish the file only once verified.
    static func save(_ chunks: AsyncThrowingStream<Data, Error>, for release: AppRelease,
                     to destination: URL) async throws {
        let partial = destination.deletingLastPathComponent().appendingPathComponent(UUID().uuidString)
        try Data().write(to: partial, options: .withoutOverwriting)
        defer { try? FileManager.default.removeItem(at: partial) }
        let file = try FileHandle(forWritingTo: partial)
        var hash = SHA256()
        var count: Int64 = 0
        for try await data in chunks {
            try Task.checkCancellation()
            count += Int64(data.count)
            guard count <= release.size else { throw URLError(.dataLengthExceedsMaximum) }
            hash.update(data: data)
            try file.write(contentsOf: data)
        }
        try file.close()
        try Task.checkCancellation()
        let digest = hash.finalize().map { String(format: "%02x", $0) }.joined()
        guard count == release.size, digest == release.digest else { throw URLError(.cannotDecodeRawData) }
        try FileManager.default.moveItem(at: partial, to: destination)
    }
}
