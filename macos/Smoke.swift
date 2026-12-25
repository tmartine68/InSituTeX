#if INSITUTEX_SMOKE
import WebKit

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
