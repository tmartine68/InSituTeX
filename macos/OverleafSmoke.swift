#if INSITUTEX_SMOKE
import AppKit
import WebKit

// Run with an empty private store. All panels use scripted answers, all
// editor and exchange calls are the same ones used by the native menus.
@MainActor func checkOverleaf(_ editor: Editor) async throws {
    let sync = editor.overleaf
    var warnings = 0, trusts = 0, conflicts = 0, closes = 0, credentials = 0, forgotten = false
    var closeChoice = NSApplication.ModalResponse.alertThirdButtonReturn
    var allow = false, accept = true, second = false
    func require(_ value: Bool, _ reason: String) throws {
        if !value { throw LaunchError("Offline sync test failed at " + reason) }
    }
    sync.panels.testResponse = { panel in
        let title = panel.messageText
        if title == "Open from Overleaf",
           let field = panel.window.initialFirstResponder as? NSTextField {
            field.stringValue = "https://git.overleaf.com/0123456789abcdef0123456" + (second ? "8" : "7")
        }
        if let token = panel.window.initialFirstResponder as? NSSecureTextField {
            credentials += 1
            token.stringValue = "native-fixture-only-" + String(credentials)
            let views = (panel.accessoryView as? NSStackView)?.arrangedSubviews
            (views?.last as? NSButton)?.state = .on
        }
        if title.hasPrefix("Forget this project") { forgotten = true }
        if title.hasPrefix("Allow sending") {
            warnings += 1
            return allow ? .alertFirstButtonReturn : .alertSecondButtonReturn
        }
        if title.hasPrefix("Trust the changes") {
            trusts += 1
            return accept ? .alertFirstButtonReturn : .alertSecondButtonReturn
        }
        if title.hasPrefix("Review file") {
            conflicts += 1
            return .alertSecondButtonReturn
        }
        if title.hasPrefix("Changes are waiting") {
            closes += 1
            return closeChoice
        }
        return .alertFirstButtonReturn
    }
    func wait(_ condition: String) async throws {
        for _ in 0..<600 {
            if let code = sync.testError { throw LaunchError("Unexpected exchange error " + code) }
            if editor.ready, !sync.busy,
               try await editor.web.evaluateJavaScript("document.body.dataset.state==='ready' && !!(\(condition))") as? Bool == true {
                return
            }
            try await Task.sleep(nanoseconds: 60_000_000)
        }
        throw LaunchError("Timed out at " + condition + " (" + editor.window.subtitle + ")")
    }
    func action(_ title: String, _ menu: String = "Overleaf") throws {
        guard let group = NSApp.mainMenu?.item(withTitle: menu)?.submenu else { throw LaunchError("Missing " + menu) }
        group.update()
        guard let item = group.item(withTitle: title), item.isEnabled else {
            throw LaunchError("Unavailable " + title + " (" + editor.window.subtitle + ")")
        }
        group.performActionForItem(at: group.index(of: item))
    }
    func js(_ code: String) async throws {
        _ = try await editor.web.evaluateJavaScript(code + "; true")
    }
    func open() throws { try action("Open from Overleaf…", "File") }
    func peer(_ from: String, _ to: String) async throws {
        sync.testChapter = { $0.replacingOccurrences(of: from, with: to) }
        try action("Edit Simulated Collaborator’s Copy…")
        try await wait("true")
    }
    let chapter = "doc.name==='chapters/a.tex'"
    let note = "!!pages.querySelector('.comment[data-file=\"chapters/a.tex\"]')"
    try await wait("sample && doc.name==='sample.tex'")
    try open()
    try await wait("window.localProject && \(note) && typeof window.localProject.sync==='undefined'")
    let first = editor.project?.id
    try require(first != nil && credentials == 1, "pinned first project")
    try action("Replace Token…")
    try await wait(note)
    try require(credentials == 2, "replace token")
    try await js(#"""
        activateFile('chapters/a.tex');
        $('spacing').value='2';
        $('spacing').dispatchEvent(new Event('change'))
        """#)
    try await wait(chapter + " && $('spacing').value==='2'")
    // Exercise the actual WebKit view, not just a synthetic JS selection.
    // Keep these events inside the isolated test window.
    try await js("panel(true)")
    try await wait("!!pages.querySelector('.hit[data-file=\"chapters/a.tex\"]') && rendered===revision")
    let bounds = try await editor.web.evaluateJavaScript(#"""
        (() => {
          const start=doc.source.indexOf('blue');
          const box=i=>pages.querySelector('.hit[data-file="chapters/a.tex"][data-offset="'+i+'"]').getBoundingClientRect();
          const a=box(start), b=box(start+3);
          return [a.left+1,b.right-1,a.top+a.height/2];
        })()
        """#)
    guard let xy = bounds as? [Double], let web = editor.web else { throw LaunchError("Missing chapter glyphs") }
    let y = web.isFlipped ? xy[2] : web.bounds.height - xy[2]
    for (step, kind) in [NSEvent.EventType.leftMouseDown, .leftMouseDragged, .leftMouseDragged, .leftMouseUp].enumerated() {
        let x = xy[0] + (xy[1]-xy[0]) * min(1, Double(step)/2)
        let location = web.convert(NSPoint(x:x, y:y), to:nil)
        guard let event = NSEvent.mouseEvent(with: kind, location: location, modifierFlags: [],
            timestamp: ProcessInfo.processInfo.systemUptime, windowNumber: editor.window.windowNumber,
            context: nil, eventNumber: step+1, clickCount: 1, pressure: 1) else { throw LaunchError("Missing drag") }
        editor.window.sendEvent(event)
        try await Task.sleep(nanoseconds: 50_000_000)
    }
    try await wait(#"""
        !drag && selection?.safe && doc.source.slice(selection.a,selection.b)==='blue' &&
        document.querySelector('#sourceMirror .sourceRange')?.textContent==='blue'
        """#)
    try await js("clearSelection(); panel(false)")
    print("Passed native drag selection and mirrored source range in the linked chapter.")
    try await js("change(doc.source.replace('blue','orange'))")
    try await wait("doc.source.includes('orange') && " + note)
    try action("Sync Now")
    try await wait(chapter)
    try require(warnings == 1 && editor.window.subtitle.contains("Paused"), "work locally")
    try action("Resume Sync")
    try await wait(chapter)
    allow = true
    try await peer("12 units", "123 units")
    try await js("doc.cursor=anchor(doc.source.indexOf('orange')); paint()")
    try action("Sync Now")
    try await wait(chapter + " && doc.source.includes('123 units') && doc.source.includes('orange') && " + note)
    try require(warnings == 2 && trusts == 1 && editor.window.subtitle.contains("Synced at"), "reviewed merge")
    try await js("undo()")
    try await wait("undoStack.length===0 && redoStack.length===0 && doc.cursor?.offset===doc.source.indexOf('orange') && $('spacing').value==='2'")
    print("Passed offline open, warning, local pause, resume, nested comment, line spacing, merge, caret and undo boundary.")
    try await peer("123 units", "150 units")
    try await js("change(doc.source.replace('123 units','145 units'))")
    try await wait("doc.source.includes('145 units')")
    try action("Sync Now")
    try await wait("doc.source.includes('145 units')")
    try require(conflicts == 1 && editor.window.subtitle.contains("Review saved"), "durable review")
    accept = false
    try action("Sync Now")
    try await wait("doc.source.includes('145 units')")
    try require(trusts == 2, "declined apply")
    accept = true
    try action("Sync Now")
    try await wait("doc.source.includes('150 units') && !doc.source.includes('<<<<') && " + note)
    try require(warnings == 2 && conflicts == 1 && trusts == 3, "rechecked resolution")
    print("Passed three-way conflict review, declining incoming files and applying a saved choice on retry.")
    try await peer("orange", "\\badDemoCommand{}")
    try action("Sync Now")
    for _ in 0..<300 {
        if let error = sync.testError { throw LaunchError("Stale render check failed with " + error) }
        if !sync.busy, try await editor.web.evaluateJavaScript(
            "document.body.dataset.state==='error'") as? Bool == true { break }
        try await Task.sleep(nanoseconds: 50_000_000)
    }
    let retained = try await editor.web.evaluateJavaScript(#"""
        doc.source.includes('\\badDemoCommand') && rendered!==revision &&
        $('savePdf').disabled && $('status').textContent.includes('Previous page') &&
        pages.children.length===2 && !doc.cursor && !window.localProject.dirty()
        """#)
    try require(retained as? Bool == true, "retained stale page")
    sync.testChapter = { $0.replacingOccurrences(of: "\\badDemoCommand{}", with: "orange") }
    try action("Edit Simulated Collaborator’s Copy…")
    while sync.busy { try await Task.sleep(nanoseconds: 50_000_000) }
    try action("Sync Now")
    try await wait("doc.source.includes('orange') && revision===rendered && " + note)
    print("Passed incoming compile error, disabled stale geometry and exact render recovery.")
    try await js("change(doc.source.replace('orange','green'))")
    try await wait("doc.source.includes('green')")
    try action("Return to Local Editor", "File")
    try await wait("doc.source.includes('green') && !document.body.inert")
    try require(closes == 1, "cancel leaving")
    closeChoice = .alertSecondButtonReturn
    second = true
    try open()
    try await wait("doc.source.includes('Second manuscript')")
    try require(closes == 2 && editor.project?.id != first, "close locally")
    second = false
    // Hold a completed request until another project has replaced its view.
    var switched = false
    sync.testBeforeReply = {
        try open()
        for _ in 0..<200 {
            if editor.project?.id == first { switched = true; return }
            try await Task.sleep(nanoseconds: 50_000_000)
        }
        throw LaunchError("Could not switch documents during a fetch")
    }
    try action("Sync Now")
    try await wait(chapter + " && doc.source.includes('green') && " + note)
    try require(switched && editor.window.subtitle.contains("waiting"), "late result ignored")
    closeChoice = .alertFirstButtonReturn
    try action("Return to Local Editor", "File")
    try await wait("!window.localProject && doc.name==='sample.tex'")
    try require(closes == 3, "sync and close")
    try open()
    try await wait(chapter + " && doc.source.includes('green') && $('spacing').value==='2'")
    try action("Disconnect…")
    try await wait("!document.body.inert && " + note)
    try require(editor.window.subtitle.contains("Disconnected · Saved locally"), "disconnect")
    try action("Forget Saved Token…")
    try await wait(note)
    try require(forgotten && credentials == 3, "independent credential removal")
    print("Passed cancel, close locally, switch during exchange, reopen pending edits, sync and close, and disconnect.")
}
#endif
