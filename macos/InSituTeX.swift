import AppKit
import CryptoKit

let editorName = "In Situ TeX"
#if INSITUTEX_OVERLEAF && INSITUTEX_SMOKE
let editorPort = 18772
private let job = "local.pagetex.overleaf-tests.live"
#elseif INSITUTEX_BUNDLED
let editorPort = 8769
private let job = "io.github.tmartine68.InSituTeX.live"
#elseif INSITUTEX_OVERLEAF
let editorPort = 18771
private let job = "local.pagetex.overleaf.live"
#elseif INSITUTEX_SMOKE
let editorPort = 18768
private let job = "local.pagetex.smoke.live"
#elseif INSITUTEX_OVERLEAF_DEMO
let editorPort = 18769
private let job = "local.pagetex.overleaf-demo.live"
#elseif INSITUTEX_OVERLEAF_PILOT
let editorPort = 18770
private let job = "local.pagetex.overleaf-pilot.live"
#else
let editorPort = 8768
private let job = "local.pagetex.live"
#endif
let editorURL = URL(string: "http://127.0.0.1:\(editorPort)/")!

struct LaunchError: LocalizedError {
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
private struct RunningServer {
    let runtime: String?
    let busy: Bool
}

private func probe(_ session: URLSession) async throws -> RunningServer? {
    let result: (Data, URLResponse)
    do {
        result = try await session.data(from: editorURL, delegate: LocalOnly())
    } catch let error as URLError where error.code == .cannotConnectToHost {
        return nil
    } catch {
        throw LaunchError("Couldn’t reach \(editorName) at \(editorURL). \(error.localizedDescription)")
    }
    let response = result.1 as? HTTPURLResponse
    try validateEditorPage(result.0, status: response?.statusCode)
    return RunningServer(runtime: response?.value(forHTTPHeaderField: "X-InSituTeX-Runtime"),
                         busy: response?.value(forHTTPHeaderField: "X-InSituTeX-Busy") == "1")
}

func validateEditorPage(_ data: Data, status: Int?) throws {
    let conflict = LaunchError("Another service answered on port \(editorPort). Close it and reopen \(editorName).")
    guard status == 200,
          let page = String(data: data, encoding: .utf8),
          page.contains("src=\"/live.js\"") else { throw conflict }
    // The server reads the HTML on every request. A legacy page indicates a
    // different checkout. Never stop its server while someone might be editing.
    if page.contains("<title>PageTeX · Live editor</title>") {
        throw LaunchError("An older PageTeX server is running on port \(editorPort). Save your work before stopping it, then reopen \(editorName).")
    }
    guard page.contains("<title>\(editorName) · Live editor</title>") else { throw conflict }
}

extension ResolvedTools {
    // Neither the document nor the web page receives the local paths. Include
    // the TeX distribution behind MacTeX's symlink when selecting a format cache.
    var runtimeID: String {
        let target = URL(fileURLWithPath: texBin).resolvingSymlinksInPath().path
        let build = Bundle.main.object(forInfoDictionaryKey: "CFBundleVersion") as? String ?? ""
        var parts = [root, python, searchPath, target, String(editorPort), build]
        #if !INSITUTEX_BUNDLED
        // The development launcher reads a live checkout. Refresh its
        // service when the HTTP routes change between launches, even
        // if the application build number stayed the same.
        if let script = try? Data(contentsOf: URL(fileURLWithPath: serverScript)) {
            parts.append(Data(SHA256.hash(data: script)).base64EncodedString())
        }
        #endif
        return SHA256.hash(data: Data(parts.joined(separator: "\0").utf8))
            .map { String(format: "%02x", $0) }.joined()
    }

    var serverScript: String { root + "/experiments/incremental/live.py" }
}

private func launchctl(_ arguments: [String]) throws -> (ok: Bool, output: String) {
    let command = Process(), pipe = Pipe()
    command.executableURL = URL(fileURLWithPath: "/bin/launchctl")
    command.arguments = arguments
    command.standardOutput = pipe
    command.standardError = pipe
    try command.run()
    let data = pipe.fileHandleForReading.readDataToEndOfFile()
    command.waitUntilExit()
    return (command.terminationStatus == 0, String(decoding: data, as: UTF8.self))
}

// Only replace the editor's own login-session job. Never stop a process
// merely because it answered on our port, including manually started servers.
private func ownsJob(_ runtime: String?, tools: ResolvedTools) throws -> Bool {
    let list = try launchctl(["list", job])
    guard list.ok, list.output.contains("\"Program\" = \"/usr/bin/env\";") else { return false }
    let lines = list.output.components(separatedBy: .newlines).map { $0.trimmingCharacters(in: .whitespaces) }
    if let runtime {
        return runtime.count == 64 && runtime.allSatisfy(\.isHexDigit) &&
            lines.contains("\"INSITUTEX_RUNTIME=\(runtime)\";") &&
            lines.contains("\"INSITUTEX_PORT=\(editorPort)\";")
    }
    // Upgrade the 1.4 launcher only when it serves this exact checkout.
    return lines.contains("\"\(tools.serverScript)\";") &&
        lines.contains("\"\(tools.root)/.venv/bin/python\";") &&
        !lines.contains(where: { $0.contains("INSITUTEX_RUNTIME=") })
}

private func submit(_ tools: ResolvedTools, session: URLSession) async throws {
    #if INSITUTEX_BUNDLED
    // Applications and mounted disk images can be read-only. All caches and
    // service logs belong to the current user, including after an app upgrade.
    let cache = try FileManager.default.url(for: .cachesDirectory, in: .userDomainMask,
                                            appropriateFor: nil, create: true)
        .appendingPathComponent(job, isDirectory: true)
    try FileManager.default.createDirectory(at: cache, withIntermediateDirectories: true)
    let log = cache.appendingPathComponent("editor").path
    let location = ["INSITUTEX_CACHE=" + cache.path, "INSITUTEX_ENGINES=" + ToolPaths.engines(in: tools.root)]
    let flags = ["-EsB"]
    #else
    let log = tools.root + "/.local/" + (editorPort == 8768 ? "pagetex-live" :
                                         editorPort == 18771 ? "insitutex-overleaf" :
                                         editorPort == 18772 ? "insitutex-overleaf-tests" :
                                         editorPort == 18770 ? "insitutex-pilot" :
                                         editorPort == 18769 ? "insitutex-demo" : "insitutex-smoke")
    let location: [String] = []
    let flags = ["-E"]
    #endif
    let id = tools.runtimeID
    let result = try launchctl([
        "submit", "-l", job, "-o", log + ".log", "-e", log + "-errors.log",
        "--", "/usr/bin/env", "PATH=" + tools.searchPath,
        "INSITUTEX_RUNTIME=" + id, "INSITUTEX_PORT=\(editorPort)"
    ] + location + [tools.python] + flags + [tools.serverScript])
    do {
        // A concurrent launch may already have submitted the same job.
        for _ in 0..<100 {
            try await Task.sleep(nanoseconds: 100_000_000)
            if let running = try await probe(session) {
                guard running.runtime == id else {
                    throw LaunchError("The running editor uses different tools. Check the selected source folder and try again.")
                }
                return
            }
        }
        let reason = result.ok ? "The editor took too long to start." : "macOS could not start the editor."
        throw LaunchError("\(reason) Check Python, PyMuPDF and \(log)-errors.log.")
    } catch {
        if result.ok, (try? ownsJob(id, tools: tools)) == true {
            _ = try? launchctl(["remove", job])
        }
        throw error
    }
}

@discardableResult
func ensureServer(_ selected: ResolvedTools? = nil, previous: ResolvedTools? = nil) async throws -> ResolvedTools {
    let tools = selected ?? ToolPaths.load().resolve().checked()
    if !tools.issues.isEmpty { throw LaunchError(tools.issues.joined(separator: "\n")) }
    let config = URLSessionConfiguration.ephemeral
    config.timeoutIntervalForResource = 3
    config.connectionProxyDictionary = [:]
    let session = URLSession(configuration: config)
    defer { session.invalidateAndCancel() }
    let current = try await probe(session)
    if let running = current {
        if running.runtime == tools.runtimeID { return tools }
        guard !running.busy else {
            throw LaunchError("The editor is typesetting. Wait for it to finish, then try again.")
        }
        guard try ownsJob(running.runtime, tools: tools) else {
            throw LaunchError("Another local editor is running on port \(editorPort). Save your work and stop that server before changing tools.")
        }
        guard try launchctl(["remove", job]).ok else {
            throw LaunchError("macOS could not restart the local editor. Your settings have not changed.")
        }
        // Do not reuse connections to the previous listener.
        for _ in 0..<40 {
            try await Task.sleep(nanoseconds: 100_000_000)
            if try await probe(session) == nil { break }
        }
    }
    do {
        try await submit(tools, session: session)
    } catch {
        if let previous, current?.runtime == previous.runtimeID {
            do { try await submit(previous, session: session) }
            catch {
                throw LaunchError("Could not restore the previous server. Your document is still in the window. Check the paths and try again. \(error.localizedDescription)")
            }
        }
        throw error
    }
    return tools
}

@main
private struct InSituTeX {
    @MainActor static func main() {
        // An invalid managed launch must never fall through to opening a
        // different, previously trusted manuscript.
        if CommandLine.arguments.contains("--managed-project"), LocalProject.selected() == nil {
            FileHandle.standardError.write(Data("Invalid or unsupported local project ID.\n".utf8))
            exit(2)
        }
        #if INSITUTEX_SMOKE
        if CommandLine.arguments.contains("--test-package-install") {
            do { try testPackageInstall(); exit(0) }
            catch { print(error.localizedDescription); exit(1) }
        }
        #endif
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
