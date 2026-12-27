#if INSITUTEX_SMOKE
import WebKit

// An isolated test launch either interrupts a managed save before its reply,
// or checks the same project's applied source, active chapter and draft.
@MainActor func checkManagedProject(_ web: WKWebView) async throws {
    let interrupt = CommandLine.arguments.contains("--interrupt-managed-save")
    for _ in 0..<600 {
        if try await web.evaluateJavaScript("document.body.dataset.state==='ready' && !!window.localProject") as? Bool == true {
            if interrupt {
                _ = try await web.evaluateJavaScript(#"""
                    activateFile('chapters/a.tex');
                    $('spacing').value='2';
                    $('spacing').dispatchEvent(new Event('change'));
                    panel(true);
                    input.value=doc.source.replace('Applied chapter', 'Unapplied draft');
                    input.dispatchEvent(new Event('input'));
                    true
                    """#)
                try await Task.sleep(nanoseconds: 12_000_000_000)
                throw LaunchError("Managed test save did not reach the interruption point.")
            }
            let ok = try await web.evaluateJavaScript(#"""
                doc.name==='chapters/a.tex' && doc.source.includes('Applied chapter') &&
                doc.project.files['appendix/a.tex'].includes('Untouched appendix') &&
                doc.project.files[doc.project.root].includes('\\doublespacing') &&
                $('spacing').value==='2' && draft() && input.value.includes('Unapplied draft') &&
                pages.querySelector('.comment[data-file="chapters/a.tex"]')!==null &&
                !window.localProject.dirty()
                """#)
            guard ok as? Bool == true else { throw LaunchError("Managed project failed recovery checks.") }
            print("Passed managed project recovery with selected chapter, note, spacing and unapplied draft.")
            return
        }
        if try await web.evaluateJavaScript("document.body.dataset.state==='error'") as? Bool == true {
            let problem = try await web.evaluateJavaScript("document.getElementById('notice').textContent")
            throw LaunchError("Managed test project failed: \(problem)")
        }
        try await Task.sleep(nanoseconds: 100_000_000)
    }
    throw LaunchError("Timed out waiting for the managed project.")
}

// Run only in the test build, on the initial sample in a new window.
@MainActor func runSmoke(_ web: WKWebView, _ window: NSWindow) async throws {
    func failure(_ reason: String) -> NSError {
        NSError(domain: "InSituTeXSmoke", code: 1, userInfo: [NSLocalizedDescriptionKey: reason])
    }
    func check(_ condition: String, edited: Bool? = nil) async throws {
        let script = "document.body.dataset.state === 'ready' && !!(\(condition))"
        for _ in 0..<200 {
            if try await web.evaluateJavaScript(script) as? Bool == true,
               edited == nil || edited == window.isDocumentEdited { return }
            if try await web.evaluateJavaScript("document.body.dataset.state") as? String == "error" { break }
            try await Task.sleep(nanoseconds: 50_000_000)
        }
        let info = try await web.evaluateJavaScript("[$('status').textContent, $('notice').textContent].join(' ')")
        throw failure("Failed \(condition), edited=\(window.isDocumentEdited). \(info ?? "")")
    }
    func editMenu(_ title: String) throws {
        guard let menu = NSApp.mainMenu?.item(withTitle: "Edit")?.submenu,
              let item = menu.item(withTitle: title) else { throw failure("Missing \(title)") }
        menu.update()
        guard item.isEnabled else { throw failure("\(title) is disabled") }
        menu.performActionForItem(at: menu.index(of: item))
    }

    guard Bundle.main.executableURL?.lastPathComponent == "In Situ TeX",
          let appMenu = NSApp.mainMenu?.items.first?.submenu,
          ["About", "Hide", "Quit"].allSatisfy({ appMenu.item(withTitle: "\($0) In Situ TeX") != nil })
    else { throw failure("Unexpected application name or menu titles") }
    // Never attach the desktop bridge to a stale server or an unrelated page.
    let title = "<title>In Situ TeX · Live editor</title>"
    let script = "<script src=\"/live.js\"></script>"
    for (page, code) in [(title, 200), (script, 200), (title + script, 302),
                         ("<title>PageTeX · Live editor</title>" + script, 200)] {
        do { try validateEditorPage(Data(page.utf8), status: code) }
        catch { continue }
        throw failure("Accepted a mismatched server response")
    }
    try await check("document.title === 'In Situ TeX · Live editor' && document.querySelector('.brand').textContent.trim() === 'In Situ TeX'")
    try await check("doc.name === 'sample.tex' && doc.source === sample && pages.querySelector('.hit')", edited: false)
    let image = try await web.takeSnapshot(configuration: nil)
    guard let tiff = image.tiffRepresentation,
          let png = NSBitmapImageRep(data: tiff)?.representation(using: .png, properties: [:]) else {
        throw failure("Could not capture the sample")
    }
    try png.write(to: URL(fileURLWithPath: ".local/mac-smoke.png"))

    guard let spacing = NSApp.mainMenu?.item(withTitle: "View")?.submenu?.item(withTitle: "Line Spacing")?.submenu,
          spacing.items.map(\.title) == ["Default", "Single", "1.5 Lines", "Double"]
    else { throw failure("Missing View → Line Spacing choices") }
    let presets = [("Single", "1", "setstretch{1}"), ("1.5 Lines", "1.5", "onehalfspacing"),
                   ("Double", "2", "doublespacing")]
    for (index, (title, value, command)) in presets.enumerated() {
        spacing.update()
        guard let item = spacing.item(withTitle: title), item.isEnabled, item.state == .off
        else { throw failure("Could not choose line spacing \(title)") }
        spacing.performActionForItem(at: spacing.index(of: item))
        try await check(#"""
            $('spacing').value === '\#(value)' && rendered === revision &&
            input.value === doc.source && undoStack.length === \#(index + 1) &&
            doc.source.split('\\usepackage{setspace}').length === 2 &&
            doc.source.split('\\begin{document}')[0].includes('\\\#(command)') &&
            doc.source.match(/\\(?:setstretch|onehalfspacing|doublespacing)\b/g)?.length === 1
            """#, edited: true)
        spacing.update()
        guard spacing.items.filter({ $0.state == .on }).map(\.title) == [title]
        else { throw failure("Incorrect line spacing checkmark") }
    }
    for (index, value) in ["1.5", "1", "original"].enumerated() {
        try editMenu("Undo")
        try await check("""
            $('spacing').value === '\(value)' && rendered === revision &&
            input.value === doc.source && undoStack.length === \(2 - index)
            """, edited: value != "original")
    }
    try await check("doc.source === sample && !undoStack.length", edited: false)
    spacing.update()
    guard spacing.items.filter({ $0.state == .on }).map(\.title) == ["Default"]
    else { throw failure("Undo did not restore the default spacing checkmark") }
    print("Passed native Line Spacing menu, source edits, checkmarks and exact undo.")

    // Use the mapped glyph box and dispatch only to this test window.
    let point = try await web.evaluateJavaScript("""
        (() => {
          const hit = pages.querySelector('.hit[data-offset="' + sample.indexOf('molecule') + '"]');
          hit.scrollIntoView({block:'nearest'});
          const box = hit.getBoundingClientRect();
          return [box.left + box.width / 4, box.top + box.height / 2];
        })()
        """)
    guard let xy = point as? [Double] else { throw failure("Missing glyph position") }
    let local = NSPoint(x: xy[0], y: web.isFlipped ? xy[1] : web.bounds.height - xy[1])
    let location = web.convert(local, to: nil)
    for type in [NSEvent.EventType.leftMouseDown, .leftMouseUp] {
        guard let event = NSEvent.mouseEvent(with: type, location: location, modifierFlags: [],
            timestamp: ProcessInfo.processInfo.systemUptime, windowNumber: window.windowNumber,
            context: nil, eventNumber: 1, clickCount: 1, pressure: 1) else { throw failure("Missing click") }
        window.sendEvent(event)
    }
    try await check("Number(pages.querySelector('.caret')?.dataset.offset) === sample.indexOf('molecule')")
    guard let insert = NSApp.mainMenu?.item(withTitle: "Insert")?.submenu,
          let comment = insert.item(withTitle: "Comment…") else { throw failure("Missing Insert → Comment") }
    insert.update()
    guard comment.isEnabled else { throw failure("Insert → Comment is disabled") }
    insert.performActionForItem(at: insert.index(of: comment))
    try await check("$('commentDialog').open && document.activeElement === $('commentInput')")
    _ = try await web.evaluateJavaScript("""
        $('commentInput').value = 'Check units.';
        $('commentInput').dispatchEvent(new Event('input', {bubbles:true}));
        $('commentApply').click()
        """)
    try await check("!$('commentDialog').open && pages.querySelector('.comment') && doc.source.includes('\\\\todo{Check units.}molecule')", edited: true)
    try editMenu("Undo")
    try await check("doc.source === sample && !pages.querySelector('.comment') && document.activeElement === canvas", edited: false)
    for type in [NSEvent.EventType.keyDown, .keyUp] {
        guard let event = NSEvent.keyEvent(with: type, location: location, modifierFlags: [],
            timestamp: ProcessInfo.processInfo.systemUptime, windowNumber: window.windowNumber,
            context: nil, characters: "x", charactersIgnoringModifiers: "x", isARepeat: false,
            keyCode: 7) else { throw failure("Missing key") }
        window.sendEvent(event)
    }
    let changed = "input.value === sample.replace('molecule','xmolecule')"
    try await check(changed, edited: true)
    try editMenu("Undo")
    try await check("input.value === sample", edited: false)
    try editMenu("Redo")
    try await check(changed, edited: true)
    _ = try await web.evaluateJavaScript("$('sourceToggle').click()")
    try await check("!$('sourcePanel').hidden && document.activeElement === input && \(changed)")
    // WebKit can retain the right offsets without painting a visible range.
    // Check the actual mark in each viewport while the source has focus.
    _ = try await web.evaluateJavaScript("""
        (() => {
          const i = input.value.indexOf('molecule');
          input.setSelectionRange(i, i+8, 'backward');
        })()
        """)
    try await check("""
        (() => {
          const i = input.value.indexOf('molecule');
          const mirror = sourceMirror.querySelector('.sourceRange');
          const mark = pages.querySelector('.selection');
          const visible = (node, view) => {
            const r = node.getBoundingClientRect(), box = view.getBoundingClientRect();
            return getComputedStyle(node).visibility === 'visible' && r.width > 0 &&
                   r.top >= box.top && r.bottom <= box.bottom;
          };
          return document.activeElement === input && mirror?.textContent === 'molecule' &&
                 selection?.a === i && selection.b === i+8 && visible(mirror,input) &&
                 mark && visible(mark,canvas);
        })()
        """)
    try editMenu("Select All")
    try await check("input.selectionStart===0 && input.selectionEnd===input.value.length")
    _ = try await web.evaluateJavaScript("input.setSelectionRange(input.value.indexOf('molecule'),input.value.indexOf('molecule')); input.click()")
    try await check("!selection && doc.cursor?.offset===input.value.indexOf('molecule')")
    _ = try await web.evaluateJavaScript("$('sourceToggle').click(); $('insertFormula').click()")
    try await check("$('formulaDialog').open && document.activeElement === $('formulaInput')")
    _ = try await web.evaluateJavaScript("$('formulaCancel').click()")
    try await check("!$('formulaDialog').open && document.activeElement === canvas")
    try editMenu("Undo")
    try await check("input.value === sample", edited: false)
    print("In Situ TeX passed naming, sample render, click, typing, Edit menu, source and equation checks.")
}

@MainActor func checkStartupRecovery(_ app: Editor) async throws {
    guard let panel = app.settings else { throw CocoaError(.fileReadUnknown) }
    for _ in 0..<150 where panel.checking { try await Task.sleep(nanoseconds: 50_000_000) }
    guard !panel.applyButton.isEnabled, panel.texBinField.stringValue == "invalid",
          !app.ready else { throw CocoaError(.fileReadUnknown) }
    panel.resetButton.performClick(nil)
    for _ in 0..<150 where panel.checking { try await Task.sleep(nanoseconds: 50_000_000) }
    guard panel.applyButton.isEnabled else { throw CocoaError(.fileReadUnknown) }
    panel.applyButton.performClick(nil)
    for _ in 0..<300 where app.settings != nil { try await Task.sleep(nanoseconds: 50_000_000) }
    guard app.settings == nil, ToolPaths.load() == ToolPaths() else { throw CocoaError(.fileReadUnknown) }
    print("Passed startup recovery with a missing TeX installation.")
}

// The installer test uses the normal native controls with two local stand-ins.
// Neither script invokes the actual package manager or accesses the network.
private func makePackageTools(_ directory: String, copying tools: ResolvedTools) throws {
    let files = FileManager.default
    for tool in ["xetex", "xelatex", "xdvipdfmx", "bibtex"] {
        try files.createSymbolicLink(atPath: directory + "/" + tool, withDestinationPath: tools.texBin + "/" + tool)
    }
    func script(_ name: String, _ body: String) throws {
        let path = directory + "/" + name
        let preamble = "#!/bin/sh\nset -eu\ntree=\"$(dirname \"$0\")/texmf\"\n"
        try (preamble + body).write(toFile: path, atomically: true, encoding: .utf8)
        try files.setAttributes([.posixPermissions: 0o700], ofItemAtPath: path)
    }
    try script("kpsewhich", #"""
        missing=0
        for arg do
          case "$arg" in
            *TEXMFHOME) echo "$tree"; exit 0 ;;
            -*) continue ;;
            another-missing-999.sty) missing=$((missing+1)); continue ;;
            missing-smoke-test-999.sty|supertabular.sty) test -f "$tree/$arg" || { missing=$((missing+1)); continue; } ;;
          esac
          echo "$tree/$arg"
        done
        exit "$missing"
        """#)
    try script("tlmgr", #"""
        case " $* " in
          *" --version "*) echo 'TeX Live (https://tug.org/texlive) version 2025' ;;
          *" search "*)
            case "$*" in *multirow*|*todonotes*) exit 1 ;; *supertabular*) ;; *) exit 1 ;; esac
            echo 'tlmgr: package repository https://example.invalid (verified)'
            echo '{"files":{"test-provider":["texmf-dist/tex/latex/foo/missing-smoke-test-999.sty"],"supertabular":["texmf-dist/tex/latex/supertabular/supertabular.sty"]},"packages":{}}' ;;
          *" --usertree $tree "*"init-usertree "*)
            mkdir -p "$tree/tlpkg"
            touch "$tree/tlpkg/texlive.tlpdb" ;;
          *" install supertabular test-provider ")
            case " $* " in *" --usermode "*) ;; *) exit 1 ;; esac
            case " $* " in *" --usertree $tree "*) ;; *) exit 1 ;; esac
            test -f "$tree/tlpkg/texlive.tlpdb"
            touch "$tree/missing-smoke-test-999.sty" "$tree/supertabular.sty" ;;
          *) exit 1 ;;
        esac
        """#)
}

@MainActor func checkSettings(_ app: Editor) async throws {
    func failure(_ reason: String) -> NSError {
        NSError(domain: "InSituTeXSmoke", code: 4, userInfo: [NSLocalizedDescriptionKey: reason])
    }
    func wait(_ label: String, _ matches: () async throws -> Bool) async throws {
        for _ in 0..<400 {
            if try await matches() { return }
            try await Task.sleep(nanoseconds: 50_000_000)
        }
        throw failure("Failed \(label). \(app.settings?.statusLabel.stringValue ?? "")")
    }
    try await Task.detached { try testToolPaths() }.value
    guard let gear = app.settingsItem?.button, let menu = NSApp.mainMenu?.items.first?.submenu,
          let entry = menu.item(withTitle: "Settings…"), entry.keyEquivalent == "," else {
        throw failure("Missing Settings command")
    }
    gear.performClick(nil)
    try await wait("menu bar gear") { app.settings?.checking == false }
    guard let panel = app.settings, panel.applyButton.isEnabled,
          panel.installButton.isHidden || !panel.installButton.isEnabled else { throw failure("Missing automatic paths") }
    func capture(_ window: NSWindow?, _ name: String) throws {
        guard let content = window?.contentView else { throw failure("Missing Settings view") }
        content.wantsLayer = true
        content.layer?.backgroundColor = NSColor.windowBackgroundColor.cgColor
        content.layoutSubtreeIfNeeded()
        if let bitmap = content.bitmapImageRepForCachingDisplay(in: content.bounds) {
            content.cacheDisplay(in: content.bounds, to: bitmap)
            try bitmap.representation(using: .png, properties: [:])?.write(to: URL(fileURLWithPath: ".local/" + name))
        }
    }
    try capture(panel.window, "settings.png")
    panel.texBinField.stringValue = "relative/bin"
    panel.checkButton.performClick(nil)
    try await wait("invalid path") {
        !panel.checking && !panel.applyButton.isEnabled && (panel.installButton.isHidden || !panel.installButton.isEnabled)
    }
    panel.resetButton.performClick(nil)
    try await wait("reset to automatic") { !panel.checking && panel.applyButton.isEnabled }
    panel.rootField.stringValue = "discard this"
    let originalPreference = UpdatePreferences().automatic
    panel.automaticUpdates.performClick(nil)
    panel.cancelButton.performClick(nil)
    guard UpdatePreferences().automatic == originalPreference else { throw failure("Cancel changed update checks") }
    guard app.settings == nil, ToolPaths.load() == ToolPaths() else { throw failure("Cancel changed the paths") }

    // Change the actual running service through the gear in the document.
    // Keep a source draft and an undoable page edit across both restarts.
    let auto = ToolPaths().resolve()
    let directory = auto.root + "/.local/Smoke TeX " + UUID().uuidString
    try FileManager.default.createSymbolicLink(atPath: directory, withDestinationPath: auto.texBin)
    defer { try? FileManager.default.removeItem(atPath: directory) }
    let web = app.web!
    _ = try await web.evaluateJavaScript("change(sample.replace('molecule','small molecule'))")
    try await wait("test change") {
        try await web.evaluateJavaScript("rendered===revision && !inFlight") as? Bool == true
    }
    _ = try await web.evaluateJavaScript("""
        if ($('sourcePanel').hidden) $('sourceToggle').click();
        input.value += '\\n\\\\usepackage{graphicx,missing-smoke-test-999,another-missing-999}\\n% \\\\usepackage{ignorecomment}\\n% unsaved draft';
        input.dispatchEvent(new Event('input'));
        $('toolSettings').click()
        """)
    try await wait("toolbar gear") { app.settings?.checking == false }
    guard let custom = app.settings, custom.rows.contains(where: { $0.name == "graphicx.sty" && $0.ok }),
          custom.rows.contains(where: { $0.name == "missing-smoke-test-999.sty" && !$0.ok }),
          !custom.rows.contains(where: { $0.name == "ignorecomment.sty" }),
          custom.applyButton.isEnabled else { throw failure("Document package checks failed") }
    let fixture = auto.root + "/.local/Smoke Packages " + UUID().uuidString
    try FileManager.default.createDirectory(atPath: fixture, withIntermediateDirectories: false)
    defer { try? FileManager.default.removeItem(atPath: fixture) }
    try makePackageTools(fixture, copying: auto)
    custom.texBinField.stringValue = fixture
    custom.controlTextDidChange(Notification(name: NSControl.textDidChangeNotification, object: custom.texBinField))
    try await wait("path preview") { !custom.checking && custom.checkButton.isEnabled }
    guard !custom.installButton.isEnabled || custom.installButton.isHidden else { throw failure("Stale installer action") }
    custom.checkButton.performClick(nil)
    try await wait("package check") { !custom.checking && custom.installButton.isEnabled && !custom.installButton.isHidden }
    // These packages are checked even though the draft never requests them.
    guard try await web.evaluateJavaScript("!input.value.includes('supertabular')") as? Bool == true,
          custom.rows.contains(where: { $0.name == "supertabular.sty" && !$0.ok }),
          custom.rows.contains(where: { $0.name == "multirow.sty" && $0.ok }),
          custom.rows.contains(where: { $0.name == "todonotes.sty" && $0.ok })
    else { throw failure("Expected built-in package checks independent of the manuscript") }
    try capture(custom.window, "settings-missing.png")

    func findButton(_ title: String, in view: NSView?) -> NSButton? {
        if let button = view as? NSButton, button.title == title { return button }
        for child in view?.subviews ?? [] {
            if let button = findButton(title, in: child) { return button }
        }
        return nil
    }
    for action in ["Cancel", "Install"] {
        guard custom.texBinField.stringValue == fixture,
              custom.rows.contains(where: { $0.name == "kpsewhich" && $0.detail == fixture + "/kpsewhich" }),
              custom.installButton.isEnabled else { throw failure("Expected isolated package tools") }
        custom.installButton.performClick(nil)
        try await wait("package confirmation") {
            findButton(action, in: custom.window?.attachedSheet?.contentView)?.isEnabled == true
        }
        guard !FileManager.default.fileExists(atPath: fixture + "/texmf"),
              let button = findButton(action, in: custom.window?.attachedSheet?.contentView)
        else { throw failure("Package installation began before confirmation") }
        guard findButton("supertabular   •   supertabular.sty", in: custom.window?.attachedSheet?.contentView)?.state == .on
        else { throw failure("Missing supertabular installation choice") }
        if action == "Cancel" { try capture(custom.window?.attachedSheet, "settings-review.png") }
        button.performClick(nil)
        try await wait("package " + action) {
            custom.window?.attachedSheet == nil && !custom.applying && !custom.checking
        }
        let installed = action == "Install"
        guard FileManager.default.fileExists(atPath: fixture + "/texmf/missing-smoke-test-999.sty") == installed,
              FileManager.default.fileExists(atPath: fixture + "/texmf/supertabular.sty") == installed,
              custom.rows.contains(where: { $0.name == "supertabular.sty" && $0.ok == installed }),
              custom.rows.contains(where: { $0.name == "missing-smoke-test-999.sty" && $0.ok == installed }),
              custom.rows.contains(where: { $0.name == "another-missing-999.sty" && !$0.ok }),
              custom.applyButton.isEnabled else { throw failure("Incorrect package state after " + action) }
    }
    print("Passed package confirmation, cancellation, provider-only install and automatic recheck with local fixtures.")
    custom.texBinField.stringValue = directory
    custom.automaticUpdates.performClick(nil)
    custom.applyButton.performClick(nil)
    try await wait("activate custom TeX path") { app.settings == nil }
    guard UpdatePreferences().automatic != originalPreference else { throw failure("Update preference was not applied") }
    guard ToolPaths.load().texBin == directory else { throw failure("Custom path was not saved") }
    try await wait("render under new path") {
        try await web.evaluateJavaScript("""
            rendered===revision && !inFlight && !document.body.inert && draft() &&
            input.value.endsWith('% unsaved draft') && doc.source.includes('small molecule')
            """) as? Bool == true
    }
    menu.performActionForItem(at: menu.index(of: entry))
    try await wait("settings shortcut") { app.settings?.checking == false }
    guard let restored = app.settings, restored.texBinField.stringValue == directory else {
        throw failure("Saved TeX path did not reopen")
    }
    restored.resetButton.performClick(nil)
    try await wait("automatic check") { !restored.checking && restored.applyButton.isEnabled }
    guard (restored.automaticUpdates.state == .on) != originalPreference else { throw failure("Update preference was not retained") }
    restored.automaticUpdates.performClick(nil)
    restored.applyButton.performClick(nil)
    try await wait("restore automatic service") { app.settings == nil }
    try await wait("re-render after reset") {
        try await web.evaluateJavaScript("rendered===revision && !inFlight && draft()") as? Bool == true
    }
    guard ToolPaths.load() == ToolPaths() else { throw failure("Automatic paths were not restored") }
    _ = try await web.evaluateJavaScript("input.value=doc.source; $('sourceToggle').click(); undo()")
    try await wait("undo after settings change") {
        try await web.evaluateJavaScript("doc.source===sample && rendered===revision && !inFlight") as? Bool == true
    }
    print("Passed native Settings, invalid paths, Cancel, custom service, reset, draft and undo preservation.")
}

// Exercise the real menu, file inputs, WK message replies and atomic writes.
// Substitute choices only for the affirmative file dialogs, keeping every
// test destination in a new temporary folder inside the project.
@MainActor func checkFilePanels(_ app: Editor) async throws {
    let window = app.window
    var web: WKWebView { app.web! }
    let dir = URL(fileURLWithPath: ".local").appendingPathComponent(UUID().uuidString, isDirectory: true)
    try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
    let main = dir.appendingPathComponent("article.tex")
    let chapter = dir.appendingPathComponent("chapter.tex")
    let single = dir.appendingPathComponent("My manuscript.tex")
    let archive = dir.appendingPathComponent("Revised project.zip")
    try "\\documentclass{article}\n\\begin{document}\n\\input{chapter}\n\\end{document}\n"
        .write(to: main, atomically: true, encoding: .utf8)
    try "A separate chapter.\n".write(to: chapter, atomically: true, encoding: .utf8)

    func wait(_ label: String, _ check: () async throws -> Bool) async throws {
        for _ in 0..<200 {
            if try await check() { return }
            try await Task.sleep(nanoseconds: 50_000_000)
        }
        let notice = try await web.evaluateJavaScript("$('notice').textContent")
        throw NSError(domain: "InSituTeXSmoke", code: 2,
                      userInfo: [NSLocalizedDescriptionKey: "Failed \(label). \(notice ?? "")"])
    }
    func file(_ title: String) {
        let menu = NSApp.mainMenu!.item(withTitle: "File")!.submenu!
        menu.update()
        menu.performActionForItem(at: menu.indexOfItem(withTitle: title))
    }
    // Start a fresh WebKit view. Only the isolated Mac history survives.
    func restart(_ label: String, expecting condition: String) async throws {
        try app.restartForSmoke()
        let script = """
            document.body.dataset.state === 'ready' && rendered === revision &&
            !$('saveTex').disabled && $('undo').disabled && !draft() && (\(condition))
            """
        try await wait(label) {
            guard app.ready, !window.isDocumentEdited else { return false }
            return (try? await web.evaluateJavaScript(script) as? Bool) == true
        }
    }
    let fallback = """
        doc.source === sample && !doc.project && !$('notice').hidden &&
        $('notice').textContent.includes('Open') && !$('openTex').disabled
        """
    _ = try await web.evaluateJavaScript("change(sample.replace('molecule','test molecule'))")
    try await wait("dirty state") { window.isDocumentEdited }
    // Keep Editing must cancel termination with unsaved work.
    let cancel = Timer(timeInterval: 0.15, repeats: false) { _ in
        MainActor.assumeIsolated { NSApp.stopModal(withCode: .alertFirstButtonReturn) }
    }
    RunLoop.main.add(cancel, forMode: .modalPanel)
    guard app.applicationShouldTerminate(NSApp) == .terminateCancel else { throw CocoaError(.userCancelled) }
    file("Save As…")
    try await wait("Save panel") { window.attachedSheet is NSSavePanel }
    (window.attachedSheet as? NSSavePanel)?.cancel(nil)
    try await wait("cancelled save") { window.attachedSheet == nil && window.isDocumentEdited }
    app.testChoice = { panel in
        if let open = panel as? NSOpenPanel { return open.canChooseDirectories ? [dir] : [main] }
        if panel.nameFieldStringValue.hasSuffix(".tex") { return [single] }
        if panel.nameFieldStringValue.hasSuffix(".zip") { return [archive] }
        return [dir.appendingPathComponent(panel.nameFieldStringValue)]
    }
    file("Save As…")
    try await wait("saved indicator") { !window.isDocumentEdited }
    let expected = try await web.evaluateJavaScript("sample.replace('molecule','test molecule')") as! String
    guard try Data(contentsOf: single) == Data(expected.utf8)
    else { throw CocoaError(.fileReadCorruptFile) }

    // Exercise the toolbar and a real native picker before supplying the
    // synthetic project through the File menu.
    let choices = app.testChoice
    app.testChoice = nil
    _ = try await web.evaluateJavaScript("$('openTex').click()")
    try await wait("Open button") {
        try await web.evaluateJavaScript("$('trustDialog').open") as? Bool == true
    }
    _ = try await web.evaluateJavaScript("$('chooseFiles').click()")
    try await wait("native file picker") { window.attachedSheet is NSOpenPanel }
    (window.attachedSheet as? NSOpenPanel)?.cancel(nil)
    try await wait("cancelled Open") { window.attachedSheet == nil && !app.dialog }
    try await restart("reopen renamed Save As after cancelled Open", expecting: """
        doc.name === 'My manuscript.tex' && !doc.project && !!pages.querySelector('.hit')
        """)
    guard try await web.evaluateJavaScript("doc.source") as? String == expected
    else { throw CocoaError(.fileReadCorruptFile) }
    try (expected + "% Changed externally\n").write(to: single, atomically: true, encoding: .utf8)
    try await restart("changed source fallback", expecting: fallback)

    app.testChoice = choices
    file("Open…")
    try await wait("trust prompt") {
        try await web.evaluateJavaScript("$('trustDialog').open") as? Bool == true
    }
    _ = try await web.evaluateJavaScript("$('chooseFiles').click()")
    try await wait("open from File menu") {
        try await web.evaluateJavaScript("$('folderDialog').open") as? Bool == true
    }
    _ = try await web.evaluateJavaScript("$('chooseFolder').click()")
    let mapped = """
        doc.project?.root === 'article.tex' && Object.keys(doc.project.files).length === 2 &&
        !!pages.querySelector('.hit[data-file="chapter.tex"]')
        """
    try await wait("folder import") {
        try await web.evaluateJavaScript("rendered === revision && \(mapped)") as? Bool == true
    }
    // An unrelated file in the selected folder must not become a dependency.
    try "Unrelated change".write(to: single, atomically: true, encoding: .utf8)
    try await restart("reopen mapped folder project", expecting: """
        \(mapped) && doc.project.files['chapter.tex'] === 'A separate chapter.\\n'
        """)
    _ = try await web.evaluateJavaScript("activateFile('chapter.tex'); change(doc.source.replace('separate','revised'))")
    try await wait("edit chapter") {
        guard window.isDocumentEdited else { return false }
        return try await web.evaluateJavaScript("rendered === revision && \(mapped)") as? Bool == true
    }
    app.testChoice = choices
    file("Save As…")
    try await wait("project ZIP") {
        !window.isDocumentEdited && (try? Data(contentsOf: archive).starts(with: [80,75])) == true
    }
    file("Export PDF…")
    try await wait("project PDF") { (try? Data(contentsOf: dir.appendingPathComponent("article.pdf")).starts(with: Data("%PDF".utf8))) == true }
    try "Different on disk.\n".write(to: chapter, atomically: true, encoding: .utf8)
    try await restart("reopen saved ZIP after PDF export", expecting: """
        \(mapped) && doc.project.files['chapter.tex'] === 'A revised chapter.\\n'
        """)
    try FileManager.default.moveItem(at: archive, to: dir.appendingPathComponent("moved.zip"))
    try await restart("missing archive fallback", expecting: fallback)
    // Leave a real Open (without Save As) for the next process to verify.
    try relaunchSource.write(to: single, atomically: true, encoding: .utf8)
    app.testChoice = { _ in [single] }
    file("Open…")
    try await wait("single-file trust prompt") {
        try await web.evaluateJavaScript("$('trustDialog').open") as? Bool == true
    }
    _ = try await web.evaluateJavaScript("$('chooseFiles').click()")
    try await wait("single-file Open") {
        try await web.evaluateJavaScript("rendered === revision && doc.name === 'My manuscript.tex'") as? Bool == true
    }

    // A separate database can be edited and exported without replacing
    // the last manuscript, which the following process will reopen.
    let bib = dir.appendingPathComponent("books.bib")
    let copy = dir.appendingPathComponent("revised.bib")
    let record = "@book{test, title={Original}, author={Doe, Jane}, year=2024}\r\n"
    try record.write(to: bib, atomically: true, encoding: .utf8)
    app.testChoice = { panel in panel is NSOpenPanel ? [bib] : [copy] }
    let edit = NSApp.mainMenu!.item(withTitle: "Edit")!.submenu!
    edit.update()
    edit.performActionForItem(at: edit.indexOfItem(withTitle: "Reference Library…"))
    try await wait("library menu") {
        try await web.evaluateJavaScript("$('libraryDialog').open") as? Bool == true
    }
    _ = try await web.evaluateJavaScript("$('libraryOpen').click()")
    try await wait("standalone BibTeX file") {
        try await web.evaluateJavaScript("$('libraryKey').textContent === 'test'") as? Bool == true
    }
    _ = try await web.evaluateJavaScript("""
        const titleField = $('libraryFields').querySelector('[name=title]');
        titleField.value='Revised';
        titleField.dispatchEvent(new Event('input'));
        $('librarySave').click();
        """)
    let expectedBib = Data(record.replacingOccurrences(of: "Original", with: "Revised").utf8)
    try await wait("save BibTeX copy") {
        guard (try? Data(contentsOf: copy)) == expectedBib else { return false }
        return try await web.evaluateJavaScript("$('libraryDialog').dataset.dirty === 'false'") as? Bool == true
    }
    _ = try await web.evaluateJavaScript("$('libraryClose').click()")
    try await wait("close library") { !app.dialog && !window.isDocumentEdited }
    guard try Data(contentsOf: bib) == Data(record.utf8) else { throw CocoaError(.fileReadCorruptFile) }
    print("Passed file panels, project reopening, ZIP, PDF, BibTeX editing and export in \(dir.path)")
}

private let relaunchSource = "\\documentclass{article}\r\n% café\r\n\\begin{document}\r\nOpen again.\r\n\\end{document}\r\n"

// Run the same test executable a second time with --verify-relaunch.
@MainActor func checkRelaunch(_ web: WKWebView, _ window: NSWindow) async throws {
    for _ in 0..<200 {
        if try await web.evaluateJavaScript("""
            document.body.dataset.state === 'ready' && !!pages.querySelector('.hit') &&
            $('undo').disabled && !$('saveTex').disabled && doc.source
            """) as? String == relaunchSource,
           window.title == "My manuscript.tex", !window.isDocumentEdited {
            print("Passed full app relaunch with the last opened file, UTF-8 and CRLF intact.")
            return
        }
        try await Task.sleep(nanoseconds: 50_000_000)
    }
    throw CocoaError(.fileReadCorruptFile)
}
#endif
