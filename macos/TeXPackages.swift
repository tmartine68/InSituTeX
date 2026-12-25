import Foundation

// The document can suggest literal filenames only. An exact, unambiguous
// runtime file in the selected release's catalog supplies the install target.
struct TeXPackagePlan: Sendable {
    let year: Int
    let repository: String
    let tree: String
    let expiredKey: Bool
    let providers: [String: [String]]
    let unresolved: [String]

    init(year: Int, repository: String, tree: String, files: [String], catalog: String) throws {
        self.year = year
        self.repository = repository
        self.tree = tree
        let lines = catalog.split(whereSeparator: \.isNewline)
        let status = lines.first { $0.contains("package repository ") } ?? ""
        expiredKey = repository.hasSuffix("/tlnet-final") &&
            status.hasSuffix("(not verified: valid signature with expired key)")
        guard status.hasSuffix("(verified)") || expiredKey else {
            throw LaunchError("TeX Live could not verify the catalog. Check GnuPG and the TeX Live signing keys.")
        }
        struct Index: Decodable { let files: [String: [String]] }
        guard let start = catalog.firstIndex(of: "{"),
              let index = try? JSONDecoder().decode(Index.self, from: Data(catalog[start...].utf8)) else {
            throw LaunchError("TeX Live returned an unreadable catalog. Check the selected TeX installation.")
        }
        var matches = [String: Set<String>]()
        for (name, paths) in index.files {
            guard name.range(of: #"^[A-Za-z0-9][A-Za-z0-9._+-]{0,99}\z"#, options: .regularExpression) != nil,
                  !name.hasPrefix("scheme-"), !name.hasPrefix("collection-") else { continue }
            for path in paths {
                let parts = path.split(separator: "/")
                guard parts.count >= 4, ["texmf-dist", "RELOC"].contains(parts[0]),
                      let last = parts.last, files.contains(String(last)) else { continue }
                // Exclude source, documentation and development trees such as
                // latex-dev, which also provides article.cls and graphicx.sty.
                if last.hasSuffix(".bst") {
                    guard parts[1] == "bibtex", parts[2] == "bst" else { continue }
                } else {
                    guard parts[1] == "tex", ["latex", "generic", "xelatex", "xetex", "plain"].contains(parts[2]) else { continue }
                }
                matches[String(last), default: []].insert(name)
            }
        }
        var groups = [String: [String]](), unknown = [String]()
        for file in Set(files).sorted() {
            if let options = matches[file], options.count == 1, let name = options.first {
                groups[name, default: []].append(file)
            } else {
                unknown.append(file)
            }
        }
        providers = groups
        unresolved = unknown
    }
}

struct TeXPackageInstaller: Sendable {
    let tools: ResolvedTools
    var available: Bool {
        !tools.texBin.isEmpty && FileManager.default.isExecutableFile(atPath: tools.texBin + "/tlmgr")
    }

    // Use argument arrays and a neutral working directory. Redirect to a
    // private temporary file so a chatty command cannot block on a full pipe.
    private func run(_ tool: String, _ arguments: [String], timeout: Double) throws -> String {
        let temp = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        guard FileManager.default.createFile(atPath: temp.path, contents: nil, attributes: [.posixPermissions: 0o600]) else {
            throw LaunchError("Could not create a temporary log for TeX Live.")
        }
        defer { try? FileManager.default.removeItem(at: temp) }
        let log = try FileHandle(forUpdating: temp)
        defer { try? log.close() }
        let process = Process()
        process.executableURL = URL(fileURLWithPath: tools.texBin + "/" + tool)
        process.currentDirectoryURL = URL(fileURLWithPath: "/", isDirectory: true)
        process.arguments = arguments
        var env = ProcessInfo.processInfo.environment
        env["PATH"] = tools.searchPath
        env["LC_ALL"] = "C"
        process.environment = env
        process.standardInput = FileHandle.nullDevice
        process.standardOutput = log
        process.standardError = log
        let done = DispatchSemaphore(value: 0)
        process.terminationHandler = { _ in done.signal() }
        try process.run()
        guard done.wait(timeout: .now() + timeout) == .success else {
            if process.isRunning { process.terminate() }
            throw LaunchError("TeX Live took too long. Check your connection and recheck the package list before retrying.")
        }
        try log.seek(toOffset: 0)
        let output = String(decoding: try log.read(upToCount: 1_048_576) ?? Data(), as: UTF8.self)
        guard process.terminationReason == .exit, process.terminationStatus == 0 else {
            if output.contains("older than remote") || output.contains("not compatible") {
                throw LaunchError("The catalog and TeX Live versions differ. Check the selected TeX installation.")
            }
            if output.contains("could not get texlive.tlpdb") {
                throw LaunchError("Could not reach the TeX Live catalog. Check your connection and try again.")
            }
            let reason = output.split(whereSeparator: \.isNewline).suffix(4).joined(separator: " ")
            throw LaunchError("TeX Live could not finish. " + String(reason.prefix(600)))
        }
        return output
    }

    private func userTree() throws -> String {
        let path = try run("kpsewhich", ["-var-value=TEXMFHOME"], timeout: 5).trimmingCharacters(in: .whitespacesAndNewlines)
        let home = URL(fileURLWithPath: NSHomeDirectory()).resolvingSymlinksInPath().path
        guard path.hasPrefix("/"), !path.contains(":"), !path.contains("{"), !path.contains("}"),
              path.rangeOfCharacter(from: .controlCharacters) == nil,
              URL(fileURLWithPath: path).standardizedFileURL.resolvingSymlinksInPath().path.hasPrefix(home + "/") else {
            throw LaunchError("TeX Live needs a single personal TEXMFHOME folder inside your Mac home folder.")
        }
        return path
    }

    private func release() throws -> Int {
        let version = try run("tlmgr", ["--version"], timeout: 10)
        guard let line = version.split(whereSeparator: \.isNewline).first(where: { $0.hasPrefix("TeX Live ") }),
              let year = Int(line.suffix(4)), (2000...2099).contains(year) else {
            throw LaunchError("Could not identify the TeX Live release in this tools folder.")
        }
        return year
    }

    private func remote(_ repository: String) -> [String] {
        ["--repository", repository, "--verify-repo=all"]
    }

    func prepare() throws -> TeXPackagePlan {
        guard available else { throw LaunchError("Choose a TeX Live installation with tlmgr to install packages.") }
        let missing = tools.rows.filter(\.missingTeXFile).map(\.name)
        guard !missing.isEmpty, missing.count <= ResolvedTools.documentFileLimit + ResolvedTools.standardPackages.count
        else { throw LaunchError("Recheck the missing packages first.") }
        let year = try release(), destination = try userTree()
        let archive = "https://ftp.math.utah.edu/pub/tex/historic/systems/texlive/\(year)/tlnet-final"
        let live = "https://mirror.ctan.org/systems/texlive/tlnet"
        let now = Calendar(identifier: .gregorian).dateComponents([.year, .month], from: Date())
        // The previous year's release may still be current early in the year.
        let currentYear = now.year ?? year
        var repository = year < currentYear ? archive : live
        let pattern = "/(" + missing.map(NSRegularExpression.escapedPattern(for:)).joined(separator: "|") + ")$"
        func lookup(_ url: String) throws -> String {
            try run("tlmgr", remote(url) + ["search", "--global", "--file", "--json", pattern], timeout: 90)
        }
        let catalog: String
        do { catalog = try lookup(repository) }
        catch where year == currentYear - 1 && (now.month ?? 12) <= 5 {
            repository = live
            catalog = try lookup(repository)
        }
        return try TeXPackagePlan(year: year, repository: repository, tree: destination, files: missing, catalog: catalog)
    }

    // Only called after the user has reviewed the selected package names and
    // destination in a native sheet. No install command exists in the web API.
    func install(_ selected: [String], from plan: TeXPackagePlan) throws {
        guard !selected.isEmpty, selected.allSatisfy({ plan.providers[$0] != nil }),
              try release() == plan.year, try userTree() == plan.tree else {
            throw LaunchError("The selected tools or packages changed. Recheck before installing.")
        }
        let tree = ["--usertree", plan.tree]
        if !FileManager.default.fileExists(atPath: plan.tree + "/tlpkg/texlive.tlpdb") {
            _ = try run("tlmgr", tree + ["init-usertree"], timeout: 30)
        }
        let args = ["--usermode"] + tree + remote(plan.repository) + ["install"] + selected
        let output = try run("tlmgr", args, timeout: 300)
        if output.contains("not relocatable") {
            throw LaunchError("TeX Live needs a system installation for some packages. Check the remaining files in TeX Live Utility.")
        }
    }
}
