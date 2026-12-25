import AppKit

let editorName = "In Situ TeX"
let editorURL = URL(string: "http://127.0.0.1:8768/")!
// Reuse an existing session job, including one started before the rename.
private let job = "local.pagetex.live"

private struct LaunchError: LocalizedError {
    let errorDescription: String?
    init(_ message: String) { errorDescription = message }
}

// Never follow a different service's redirect, even during startup.
private final class LocalOnly: NSObject, URLSessionTaskDelegate {
    func urlSession(_ session: URLSession, task: URLSessionTask,
                    willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest,
                    completionHandler: @escaping (URLRequest?) -> Void) {
        completionHandler(nil)
    }
}

// Only a refused connection means we should try to start a server.
private func ready(_ session: URLSession) async throws -> Bool {
    let result: (Data, URLResponse)
    do {
        result = try await session.data(from: editorURL, delegate: LocalOnly())
    } catch let error as URLError where error.code == .cannotConnectToHost {
        return false
    } catch {
        throw LaunchError("Couldn’t reach \(editorName) at \(editorURL). \(error.localizedDescription)")
    }
    try validateEditorPage(result.0, status: (result.1 as? HTTPURLResponse)?.statusCode)
    return true
}

func validateEditorPage(_ data: Data, status: Int?) throws {
    let conflict = LaunchError("Another service answered on port 8768. Close it and reopen \(editorName).")
    guard status == 200,
          let page = String(data: data, encoding: .utf8),
          page.contains("src=\"/live.js\"") else { throw conflict }
    // The server reads the HTML on every request. A legacy page indicates a
    // different checkout. Never stop its server while someone might be editing.
    if page.contains("<title>PageTeX · Live editor</title>") {
        throw LaunchError("An older PageTeX server is running on port 8768. Save your work before stopping it, then reopen \(editorName).")
    }
    guard page.contains("<title>\(editorName) · Live editor</title>") else { throw conflict }
}

func ensureServer() async throws {
    let config = URLSessionConfiguration.ephemeral
    config.timeoutIntervalForResource = 3
    config.connectionProxyDictionary = [:]
    let session = URLSession(configuration: config)
    defer { session.invalidateAndCancel() }
    if try await ready(session) { return }

    guard let root = Bundle.main.object(forInfoDictionaryKey: "InSituTeXRoot") as? String else {
        throw LaunchError("The app is missing its project path. Rebuild \(editorName).app.")
    }
    let python = root + "/.venv/bin/python"
    let server = root + "/experiments/incremental/live.py"
    let build = root + "/.local/tagged-txp/build"
    let files = FileManager.default
    guard files.isReadableFile(atPath: server),
          [python, build + "/browser", build + "/texpresso-xetex"].allSatisfy(files.isExecutableFile(atPath:))
    else {
        throw LaunchError("\(editorName) or its typesetting tools are missing from \(root). If you moved the project, rebuild the app there.")
    }

    // The job belongs to the login session. Its unique name also covers two
    // app launches racing to start the server. No permanent login item is needed.
    let log = root + "/.local/pagetex-live"
    let task = Process()
    task.executableURL = URL(fileURLWithPath: "/bin/launchctl")
    task.arguments = [
        "submit", "-l", job, "-o", log + ".log", "-e", log + "-errors.log",
        "--", "/usr/bin/env",
        "PATH=/Library/TeX/texbin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin",
        python, server
    ]
    try task.run()
    task.waitUntilExit()
    // A concurrent launch may have claimed the job. Check the editor itself.
    for _ in 0..<100 {
        try await Task.sleep(nanoseconds: 100_000_000)
        if try await ready(session) { return }
    }
    let reason = task.terminationStatus == 0 ? "\(editorName) took too long to start." :
        "macOS couldn’t start the \(editorName) server (code \(task.terminationStatus))."
    throw LaunchError("\(reason) Check the server log at \(log)-errors.log.")
}

@main
private struct InSituTeX {
    @MainActor static func main() {
        if CommandLine.arguments.contains("--ensure-server") {
            Task {
                do {
                    try await ensureServer()
                    exit(0)
                } catch {
                    FileHandle.standardError.write(Data((error.localizedDescription + "\n").utf8))
                    exit(1)
                }
            }
            dispatchMain()
        }
        let app = NSApplication.shared
        let delegate = Editor()
        app.setActivationPolicy(.regular)
        app.delegate = delegate
        withExtendedLifetime(delegate) { app.run() }
    }
}
