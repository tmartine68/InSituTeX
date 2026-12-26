import Foundation

private func available(_ path: String, asScript: Bool = false) -> Bool {
    var directory: ObjCBool = false
    let fm = FileManager.default
    guard !path.isEmpty, fm.fileExists(atPath: path, isDirectory: &directory),
          !directory.boolValue else { return false }
    return asScript ? fm.isReadableFile(atPath: path) : fm.isExecutableFile(atPath: path)
}

// Do not resolve symlinks. Python uses the path of the virtual environment's
// interpreter, and XeTeX uses the name it was invoked under to select a format.
private func absolutePath(_ input: String) -> String? {
    guard !input.contains(":"), input.rangeOfCharacter(from: .controlCharacters) == nil,
          input.rangeOfCharacter(from: .newlines) == nil else { return nil }
    var path = input
    if path == "~" || path.hasPrefix("~/") {
        path = NSHomeDirectory() + path.dropFirst()
    }
    guard path.hasPrefix("/") else { return nil }
    while path.count > 1 && path.hasSuffix("/") { path.removeLast() }
    return path
}

struct ToolCheck: Sendable {
    let name: String
    let detail: String
    let ok: Bool
    let required: Bool

    static func isTeXFile(_ name: String) -> Bool {
        name.range(of: #"^[A-Za-z0-9][A-Za-z0-9._+-]{0,79}\.(sty|cls|bst)\z"#, options: .regularExpression) != nil
    }

    var missingTeXFile: Bool { !ok && Self.isTeXFile(name) }
}

// Empty preferences mean "detect at launch", so installing another version
// of MacTeX does not leave automatic mode pinned to an obsolete directory.
struct ToolPaths: Codable, Equatable, Sendable {
    var texBin = ""
    var python = ""
    var root = ""
    private static let key = "InSituTeXToolPaths"

    static func load() -> ToolPaths {
        guard let data = UserDefaults.standard.data(forKey: key),
              let paths = try? PropertyListDecoder().decode(Self.self, from: data) else { return Self() }
        return paths
    }

    func save() {
        if self == Self() {
            UserDefaults.standard.removeObject(forKey: Self.key)
        } else {
            UserDefaults.standard.set(try? PropertyListEncoder().encode(self), forKey: Self.key)
        }
    }

    private static let standard = ["/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin", "/usr/sbin", "/sbin"]
    private static let texTools = ["xetex", "xelatex", "kpsewhich", "xdvipdfmx"]

    private static func detectTeX(_ candidates: [String]) -> String {
        let macTeX = "/Library/TeX/texbin"
        func complete(_ dir: String) -> Bool { texTools.allSatisfy { available(dir + "/" + $0) } }
        if complete(macTeX) { return macTeX }
        let live = "/usr/local/texlive"
        let versions = (try? FileManager.default.contentsOfDirectory(atPath: live)) ?? []
        let bins = versions.sorted(by: >).flatMap { version -> [String] in
            guard let bin = absolutePath(live + "/" + version + "/bin") else { return [] }
            let targets = (try? FileManager.default.contentsOfDirectory(atPath: bin)) ?? []
            return targets.sorted().filter { $0.hasSuffix("darwin") }.compactMap { absolutePath(bin + "/" + $0) }
        }
        let dirs = [macTeX] + candidates + bins
        return dirs.first(where: complete) ?? dirs.first { available($0 + "/xelatex") } ?? ""
    }

    static var bundledRoot: String? {
        #if INSITUTEX_BUNDLED
        return Bundle.main.resourceURL?.appendingPathComponent("runtime").path
        #else
        return nil
        #endif
    }

    static func engines(in home: String) -> String {
        home + (home == bundledRoot ? "/engines" : "/.local")
    }

    // No subprocesses here. Only run selected tools during a deliberate check.
    func resolve() -> ResolvedTools {
        let bundle = Self.bundledRoot ?? (Bundle.main.object(forInfoDictionaryKey: "InSituTeXRoot") as? String) ?? ""
        let home = absolutePath(root.isEmpty ? bundle : root) ?? ""
        let inherited = ProcessInfo.processInfo.environment["PATH"] ?? ""
        let candidates = Self.standard + inherited.split(separator: ":").filter { $0.first == "/" }
            .compactMap { absolutePath(String($0)) }
        let tex = texBin.isEmpty ? Self.detectTeX(candidates) : absolutePath(texBin) ?? ""
        let local = home.isEmpty ? [] : [home + (home == Self.bundledRoot ? "/python/bin/python3" : "/.venv/bin/python")]
        let interpreter = python.isEmpty
            ? (local + candidates.map { $0 + "/python3" }).first { available($0) } ?? ""
            : absolutePath(python) ?? ""

        // Use the same PATH for diagnostics, launchd and command-line launches.
        // Never include an empty entry (which would search the document folder).
        let search = ([tex] + Self.standard.filter { $0 != tex }).filter { !$0.isEmpty }.joined(separator: ":")
        var rows = [ToolCheck]()
        func check(_ name: String, _ path: String, required: Bool = true, script: Bool = false) {
            let ok = available(path, asScript: script)
            let detail = path.isEmpty ? "Choose an absolute path without colons or line breaks."
                : ok ? path : "Missing or inaccessible at " + path
            rows.append(ToolCheck(name: name, detail: detail, ok: ok, required: required))
        }
        for tool in Self.texTools + ["bibtex"] {
            check(tool, tex.isEmpty ? "" : tex + "/" + tool, required: tool != "bibtex")
        }
        check("Python", interpreter)
        #if INSITUTEX_BUNDLED && INSITUTEX_OVERLEAF
        // A custom editor or interpreter can still be used for local files.
        if home != bundle || interpreter != bundle + "/python/bin/python3" {
            rows.append(ToolCheck(name: "Overleaf", detail: "Use the bundled editor and Python for Overleaf projects.",
                                  ok: false, required: false))
        }
        #elseif INSITUTEX_OVERLEAF || INSITUTEX_OVERLEAF_PILOT
        if home != bundle || interpreter != bundle + "/.venv/bin/python" {
            rows.append(ToolCheck(name: "Overleaf", detail: "Reset the source folder and Python path to use this app’s original tools.",
                                  ok: false, required: true))
        }
        #endif
        func project(_ suffix: String) -> String { home.isEmpty ? "" : home + suffix }
        check("Editor service", project("/experiments/incremental/live.py"), script: true)
        let engines = Self.engines(in: home)
        check("Page renderer", home.isEmpty ? "" : engines + "/tagged-txp/build/browser")
        check("TeXpresso", home.isEmpty ? "" : engines + "/tagged-txp/build/texpresso-xetex")
        check("Project engine", home.isEmpty ? "" : engines + "/project-txp/build/texpresso-xetex", required: false)
        return ResolvedTools(root: home, python: interpreter, texBin: tex, searchPath: search, rows: rows)
    }
}

struct ResolvedTools: Sendable {
    static let standardPackages = ["supertabular.sty", "multirow.sty", "todonotes.sty"]
    static let documentFileLimit = 64

    // Keep the document allowance intact even when none of the standard
    // packages appear in the source. Probe each filename just once.
    static func packageFiles(_ requested: [String]) -> [String] {
        let names = requested.prefix(documentFileLimit).filter(ToolCheck.isTeXFile)
        let document = names.isEmpty ? ["article.cls", "geometry.sty", "amsmath.sty"] : names
        var seen = Set<String>()
        return (standardPackages + document).filter { seen.insert($0).inserted }
    }

    let root: String
    let python: String
    let texBin: String
    let searchPath: String
    let rows: [ToolCheck]
    #if INSITUTEX_BUNDLED && INSITUTEX_OVERLEAF
    var usesBundledEditor: Bool {
        root == ToolPaths.bundledRoot && python == root + "/python/bin/python3"
    }
    #endif
    var issues: [String] {
        rows.filter { $0.required && !$0.ok }.map { $0.name + " — " + $0.detail }
    }

    // Run off the main thread. Arguments and paths never go through a shell.
    // Limit both runtime and output in case a selected executable is not the
    // expected tool. A child inheriting stdout must not keep the check waiting.
    private func probe(_ path: String, _ arguments: [String], allowedMisses: Int = 0) -> String? {
        guard available(path) else { return nil }
        let task = Process(), output = Pipe()
        task.executableURL = URL(fileURLWithPath: path)
        task.arguments = arguments
        task.currentDirectoryURL = URL(fileURLWithPath: "/", isDirectory: true)
        var env = ProcessInfo.processInfo.environment
        env["PATH"] = searchPath
        task.environment = env
        task.standardInput = FileHandle.nullDevice
        task.standardError = FileHandle.nullDevice
        task.standardOutput = output
        let done = DispatchSemaphore(value: 0)
        task.terminationHandler = { _ in done.signal() }
        do { try task.run() } catch { return nil }
        guard done.wait(timeout: .now() + 4) == .success else {
            if task.isRunning { kill(task.processIdentifier, SIGKILL) }
            return nil
        }
        let reader = output.fileHandleForReading
        guard task.terminationReason == .exit,
              (0...allowedMisses).contains(Int(task.terminationStatus)),
              fcntl(reader.fileDescriptor, F_SETFL, O_NONBLOCK) != -1 else { return nil }
        // A lookup for one absent file writes zero bytes and returns one.
        do {
            if let data = try reader.read(upToCount: 65536) { return String(decoding: data, as: UTF8.self) }
            return allowedMisses > 0 && task.terminationStatus == allowedMisses ? "" : nil
        } catch { return nil }
    }

    func checked(packages requested: [String] = []) -> ResolvedTools {
        var results = rows
        let script = "import sys; assert sys.version_info >= (3, 10); import pymupdf; print('PyMuPDF', pymupdf.__version__)"
        let flags = root == ToolPaths.bundledRoot ? ["-EsB"] : ["-E"]
        let version = probe(python, flags + ["-c", script])?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        let valid = version.hasPrefix("PyMuPDF ")
        results.append(ToolCheck(name: "PyMuPDF", detail: valid ? version : "Use Python 3.10 or newer with PyMuPDF installed.",
                                 ok: valid, required: true))

        // Only probe ordinary literal TeX filenames, never options, file paths
        // or arbitrary arguments provided by the document. kpsewhich returns
        // the number of missing files. Keep all successful matches.
        let packages = Self.packageFiles(requested)
        let listing = texBin.isEmpty ? nil : probe(texBin + "/kpsewhich", ["-progname=xelatex"] + packages,
                                                    allowedMisses: packages.count)
        if listing == nil, let index = results.firstIndex(where: { $0.name == "kpsewhich" && $0.ok }) {
            results[index] = ToolCheck(name: "kpsewhich", detail: "Package lookup failed. Check the TeX tools folder.",
                                       ok: false, required: true)
        }
        let files = listing?.components(separatedBy: .newlines) ?? []
        for package in packages {
            let path = files.first { $0.hasSuffix("/" + package) }
            if listing != nil {
                results.append(ToolCheck(name: package, detail: path ?? "Missing from this TeX installation.",
                                         ok: path != nil, required: false))
            }
        }
        return ResolvedTools(root: root, python: python, texBin: texBin, searchPath: searchPath, rows: results)
    }
}
