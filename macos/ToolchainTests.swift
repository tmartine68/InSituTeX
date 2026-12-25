#if INSITUTEX_SMOKE
import Foundation

// Use the smoke build's checkout and a private fixture. Do not edit PATH or
// depend on document contents, a network connection or the user's preferences.
func testToolPaths() throws {
    func check(_ ok: Bool, _ reason: String) throws {
        if !ok {
            throw NSError(domain: "InSituTeXSmoke", code: 3, userInfo: [NSLocalizedDescriptionKey: reason])
        }
    }
    let auto = ToolPaths().resolve()
    try check(auto.issues.isEmpty, auto.issues.joined(separator: "\n"))
    try check(auto.python == auto.root + "/.venv/bin/python", "Lost the project virtual environment")
    let verified = auto.checked()
    try check(verified.issues.isEmpty, verified.issues.joined(separator: "\n"))
    for name in ["article.cls", "amsmath.sty", "geometry.sty", "PyMuPDF"] {
        try check(verified.rows.contains { $0.name == name && $0.ok }, "Missing " + name)
    }
    let standard = ["supertabular.sty", "multirow.sty", "todonotes.sty"]
    for name in standard {
        try check(verified.rows.filter { $0.name == name }.count == 1, "Missing automatic check for " + name)
    }
    let repeated = ResolvedTools.packageFiles(["book.cls", "multirow.sty", "multirow.sty", "supertabular.sty"])
    try check(repeated == standard + ["book.cls"], "Standard packages repeated or replaced a document class")
    let full = (1...64).map { "document-\($0).sty" }
    try check(ResolvedTools.packageFiles(full + ["extra.sty"]) == standard + full,
              "Standard checks changed the document file limit")
    print("Passed standard package coverage, deduplication and 64-file document limit.")
    for path in [".", "relative/texbin", "/tmp:/bin", "/tmp\nother", "/tmp\u{0}file"] {
        let invalid = ToolPaths(texBin: path, python: path, root: path).resolve()
        try check(!invalid.issues.isEmpty && invalid.root.isEmpty && invalid.python.isEmpty && invalid.texBin.isEmpty,
                  "Accepted an unsafe path")
        try check(!invalid.searchPath.split(separator: ":", omittingEmptySubsequences: false).contains(""),
                  "PATH would search the manuscript folder")
    }

    let files = FileManager.default
    let dir = auto.root + "/.local/TeX tools " + UUID().uuidString
    try files.createDirectory(atPath: dir, withIntermediateDirectories: false)
    defer { try? files.removeItem(atPath: dir) }
    try files.createSymbolicLink(atPath: dir + "/app root", withDestinationPath: auto.root)
    for tool in ["xetex", "xelatex", "xdvipdfmx"] {
        try files.createSymbolicLink(atPath: dir + "/" + tool, withDestinationPath: auto.texBin + "/" + tool)
    }
    // An installation missing one sample package returns partial results.
    let probe = dir + "/kpsewhich"
    try """
        #!/bin/sh
        test "${PATH%%:*}/kpsewhich" = "$0" || exit 2
        printf '%s\\n' /tex/supertabular.sty /tex/multirow.sty /tex/todonotes.sty /tex/article.cls '' /tex/amsmath.sty
        exit 1
        """.write(toFile: probe, atomically: true, encoding: .utf8)
    try files.setAttributes([.posixPermissions: 0o700], ofItemAtPath: probe)
    let manual = ToolPaths(texBin: dir + "/", python: auto.python, root: dir + "/app root").resolve().checked()
    try check(manual.texBin == dir && manual.issues.isEmpty, "Explicit paths with spaces failed")
    for name in ["bibtex", "geometry.sty"] {
        try check(manual.rows.contains { $0.name == name && !$0.ok && !$0.required }, "Missing optional " + name)
    }
    try check(manual.rows.contains { $0.name == "amsmath.sty" && $0.ok }, "Discarded a partial package match")
    try check(!ToolPaths(python: dir).resolve().issues.isEmpty, "A folder is not a Python interpreter")
    let failed = dir + "/python"
    try "#!/bin/sh\necho 'PyMuPDF 1.28.2'\nexit 1\n".write(toFile: failed, atomically: true, encoding: .utf8)
    try files.setAttributes([.posixPermissions: 0o700], ofItemAtPath: failed)
    try check(!ToolPaths(python: failed).resolve().checked().issues.isEmpty, "Accepted a failed Python probe")
    try check(!TeXPackageInstaller(tools: manual).available, "Looked outside the selected TeX folder for tlmgr")
    let missing = auto.checked(packages: ["insitu-missing-999.sty"])
    try check(missing.issues.isEmpty && missing.rows.contains { $0.name == "insitu-missing-999.sty" && $0.missingTeXFile },
              "A single missing file was mistaken for a failed lookup")
    try check(["../file.sty", "a.bst\n", "--all.cls", "a|b.sty", "file.tex"].allSatisfy { !ToolCheck.isTeXFile($0) },
              "Accepted a path, option or pattern from the document")
    print("Passed tool discovery, invalid and custom paths, Python and partial TeX package checks.")
    let json = #"""
    {"files":{
        "pgf":["texmf-dist/tex/latex/pgf/tikz.sty","texmf-dist/tex/latex/pgf/pgf.sty"],
        "docs":["texmf-dist/doc/samples/tikz.sty"],
        "revtex":["texmf-dist/tex/latex/revtex/revtex4-2.cls"],
        "dev":["texmf-dist/tex/latex-dev/revtex/revtex4-2.cls"],
        "natbib":["texmf-dist/bibtex/bst/natbib/plainnat.bst"],
        "one":["texmf-dist/tex/latex/one/ambiguous.sty"],
        "two":["texmf-dist/tex/latex/two/ambiguous.sty"],
        "--all":["texmf-dist/tex/latex/evil/bad.sty"]
    }}
    """#
    func sample(_ status: String, _ repo: String = "https://example.invalid") throws -> TeXPackagePlan {
        try TeXPackagePlan(year: 2025, repository: repo, tree: dir,
            files: ["tikz.sty","pgf.sty","revtex4-2.cls","plainnat.bst","ambiguous.sty","bad.sty","unknown.sty"],
            catalog: "tlmgr: package repository \(repo) (\(status))\n" + json)
    }
    let plan = try sample("verified")
    try check(plan.providers == ["pgf": ["pgf.sty", "tikz.sty"], "revtex": ["revtex4-2.cls"], "natbib": ["plainnat.bst"]]
              && plan.unresolved == ["ambiguous.sty", "bad.sty", "unknown.sty"], "Unexpected provider matches")
    let expired = "not verified: valid signature with expired key"
    try check(try sample(expired, "https://example.invalid/tlnet-final").expiredKey, "Expected an archive warning")
    for status in [expired, "not verified", "invalid signature"] {
        try check((try? sample(status)) == nil, "Unverified live catalog accepted")
    }
    print("Passed package matching, ambiguous files, invalid names and catalog verification checks.")
}

// Explicit network integration test only, launched by test-package-install.sh.
// Never target the real personal tree, even if the test environment is wrong.
func testPackageInstall() throws {
    // No package declaration from the document. All three should still be offered.
    let expected = ["supertabular", "multirow", "todonotes"]
    let filenames = expected.map { $0 + ".sty" }
    let tools = ToolPaths().resolve().checked(packages: ["article.cls"])
    let root = tools.root + "/.local/package-test."
    let env = ProcessInfo.processInfo.environment
    guard let home = env["HOME"], home.hasPrefix(root), home.hasSuffix("/home"),
          env["TEXMFHOME"] == home + "/texmf", env["TEXINPUTS"] == home + "/texmf/tex//:" + home + "/base",
          !FileManager.default.fileExists(atPath: home + "/texmf"),
          tools.issues.isEmpty, tools.rows.filter(\.missingTeXFile).map(\.name) == filenames else {
        throw LaunchError("Expected an isolated, empty TeX search path. No install attempted.")
    }
    let installer = TeXPackageInstaller(tools: tools)
    let plan = try installer.prepare()
    guard plan.tree == home + "/texmf", plan.providers == Dictionary(uniqueKeysWithValues: zip(expected, filenames.map { [$0] })) else {
        throw LaunchError("Unexpected test destination or catalog result.")
    }
    print("Looked up all three standard packages for TeX Live \(plan.year), expired signing key warning: \(plan.expiredKey).")
    try installer.install(expected, from: plan)
    let result = ToolPaths().resolve().checked(packages: ["article.cls"])
    for file in filenames {
        guard result.rows.contains(where: { $0.name == file && $0.ok && $0.detail.hasPrefix(plan.tree + "/") })
        else { throw LaunchError("XeLaTeX did not find the installed " + file) }
    }
    print("Passed real package lookup, user-mode installation and recheck in the temporary test folder.")
}
#endif
