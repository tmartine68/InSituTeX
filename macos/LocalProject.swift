import Darwin
import Foundation

// The native window pins one opaque project. Neither the destination nor
// the worker executable can come from the WebKit page.
struct LocalProject: Sendable {
    let id: String
    var linked = false
    #if INSITUTEX_OVERLEAF
    private static let lastKey = "InSituTeXLastOverleafProject"
    #elseif INSITUTEX_OVERLEAF_PILOT
    private static let lastKey = "InSituTeXLastManualPilot"
    #else
    private static let lastKey = "InSituTeXLastOfflineDemo"
    #endif

    static func remember(_ project: LocalProject?) {
        #if !INSITUTEX_SMOKE && (!INSITUTEX_BUNDLED || INSITUTEX_OVERLEAF)
        UserDefaults.standard.set(project?.linked == true ? project?.id : nil, forKey: lastKey)
        #endif
    }

    private static func valid(_ id: String) -> Bool {
        id.utf8.count == 32 && id.utf8.allSatisfy { (48...57).contains($0) || (97...102).contains($0) }
    }

    static func selected() -> LocalProject? {
        #if INSITUTEX_BUNDLED && !INSITUTEX_OVERLEAF
        return nil
        #else
        let args = CommandLine.arguments
        let matches = args.indices.filter { args[$0] == "--managed-project" }
        #if !INSITUTEX_SMOKE
        if matches.isEmpty, let id = UserDefaults.standard.string(forKey: lastKey), valid(id) {
            return LocalProject(id: id, linked: true)
        }
        #endif
        #if INSITUTEX_OVERLEAF_PILOT || INSITUTEX_OVERLEAF
        // Live projects can only be selected from the native app.
        return nil
        #else
        guard matches.count == 1, let index = matches.first,
              index + 1 < args.count, valid(args[index + 1]) else { return nil }
        return LocalProject(id: args[index + 1])
        #endif
        #endif
    }

    // Run off the main thread. Unlinked files keep both sides of a large
    // request independent of pipe buffer capacity, including if the app
    // closes during a save. No document bytes appear in arguments or logs.
    func run(_ message: Data, tools: ResolvedTools) throws -> Data {
        guard Self.valid(id) else { throw LaunchError("Invalid project ID.") }
        return try Self.worker(message, tools: tools, project: self)
    }

    static func exchange(_ message: Data, tools: ResolvedTools) throws -> Data {
        try worker(message, tools: tools, project: nil)
    }

    private static func worker(_ message: Data, tools: ResolvedTools, project: LocalProject?) throws -> Data {
        #if INSITUTEX_BUNDLED && !INSITUTEX_OVERLEAF
        throw LaunchError("Managed projects are disabled in this build.")
        #else
        guard tools.root.hasPrefix("/"), tools.python.hasPrefix("/") else {
            throw LaunchError("Invalid project or tool configuration.")
        }
        let script = project == nil ? "overleaf_worker.py" : "project_worker.py"
        var arguments = ["-EsB", tools.root + "/experiments/incremental/" + script]
        #if INSITUTEX_BUNDLED
        guard tools.usesBundledEditor, project?.linked != false else {
            throw LaunchError("Use the built-in editor and Python for Overleaf projects.")
        }
        #endif
        #if INSITUTEX_SMOKE
        guard let store = ProcessInfo.processInfo.environment["INSITUTEX_TEST_STORE"],
              store.hasPrefix("/"), store != "/" else {
            throw LaunchError("Choose an isolated test store for this project.")
        }
        arguments += ["--store", store]
        #elseif INSITUTEX_BUNDLED
        // Keep release copies independent of all developer and test workspaces.
        guard Bundle.main.bundleIdentifier == "io.github.tmartine68.InSituTeX" else {
            throw LaunchError("Use the original In Situ TeX application.")
        }
        arguments += ["--store", NSHomeDirectory() + "/Library/Application Support/In Situ TeX/Overleaf"]
        #elseif INSITUTEX_OVERLEAF_PILOT || INSITUTEX_OVERLEAF
        // Settings can change the renderer. They cannot choose the
        // interpreter or checkout that receives the Overleaf credential.
        #if INSITUTEX_OVERLEAF
        let expectedID = "local.pagetex.overleaf"
        let directory = "Overleaf Projects"
        #else
        let expectedID = "local.pagetex.overleaf-pilot"
        let directory = "Overleaf Pilot"
        #endif
        guard Bundle.main.bundleIdentifier == expectedID,
              let root = Bundle.main.object(forInfoDictionaryKey: "InSituTeXRoot") as? String,
              tools.root == root, tools.python == root + "/.venv/bin/python",
              project?.linked != false else {
            throw LaunchError("Use the app’s original source folder and Python interpreter.")
        }
        arguments += ["--store", NSHomeDirectory() + "/Library/Application Support/In Situ TeX/" + directory]
        #else
        if project?.linked != false {
            let store = NSHomeDirectory() + "/Library/Application Support/In Situ TeX/Overleaf Demo"
            arguments += ["--store", store]
        }
        #endif
        if let project {
            arguments += ["request", project.id]
        } else {
            #if INSITUTEX_SMOKE
            arguments.append("--simulate")
            #elseif INSITUTEX_OVERLEAF
            arguments.append("--overleaf")
            #elseif INSITUTEX_OVERLEAF_PILOT
            arguments.append("--pilot")
            #else
            arguments.append("--simulate")
            #endif
        }

        let failure = LaunchError("The local project worker could not complete the request.")
        // The private exchange channel can carry a credential. Its request
        // goes through a pipe only, never a file, argument or environment.
        let pipe = Pipe()
        let sender = pipe.fileHandleForWriting
        _ = fcntl(sender.fileDescriptor, F_SETNOSIGPIPE, 1)
        guard let output = tmpfile() else { throw failure }
        defer { fclose(output) }
        let reply = FileHandle(fileDescriptor: fileno(output), closeOnDealloc: false)

        let worker = Process()
        worker.executableURL = URL(fileURLWithPath: tools.python)
        worker.arguments = arguments
        worker.currentDirectoryURL = URL(fileURLWithPath: "/", isDirectory: true)
        worker.environment = ["PATH": tools.searchPath, "HOME": NSHomeDirectory(),
                              "TMPDIR": NSTemporaryDirectory(), "LANG": "en_US.UTF-8"]
        #if INSITUTEX_OVERLEAF_PILOT || INSITUTEX_OVERLEAF
        // Only the exchange process handles credentials. The separate
        // project renderer needs the user's selected TeX tools.
        if project == nil { worker.environment?["PATH"] = "/usr/bin:/bin" }
        #endif
        #if INSITUTEX_BUNDLED
        if project != nil {
            let cache = try FileManager.default.url(for: .cachesDirectory, in: .userDomainMask,
                                                    appropriateFor: nil, create: true)
            worker.environment?["INSITUTEX_CACHE"] = cache.appendingPathComponent(
                Bundle.main.bundleIdentifier! + ".projects").path
            worker.environment?["INSITUTEX_ENGINES"] = ToolPaths.engines(in: tools.root)
            worker.environment?["INSITUTEX_RUNTIME"] = tools.runtimeID
        }
        #endif
        worker.standardInput = pipe
        worker.standardOutput = reply
        worker.standardError = FileHandle.nullDevice
        let done = DispatchSemaphore(value: 0)
        worker.terminationHandler = { _ in done.signal() }
        do { try worker.run() } catch { throw failure }
        DispatchQueue.global().async {
            defer { try? sender.close() }
            try? sender.write(contentsOf: message)
        }
        guard done.wait(timeout: .now() + 210) == .success else {
            if worker.isRunning { kill(worker.processIdentifier, SIGKILL) }
            throw LaunchError("The local project worker timed out. Reopen the project to check its saved state.")
        }
        try reply.seek(toOffset: 0)
        guard worker.terminationReason == .exit, worker.terminationStatus == 0,
              let data = try reply.readToEnd(), !data.isEmpty else {
            throw failure
        }
        return data
        #endif
    }
}
