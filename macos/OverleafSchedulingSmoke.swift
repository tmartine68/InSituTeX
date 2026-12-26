#if INSITUTEX_SMOKE
import AppKit
import WebKit

// Exercise the menu, event source, editor and real private worker together.
// The first check uses a real Mac timer. Subsequent checks use a fake clock.
@MainActor func checkAutomatic(_ editor: Editor) async throws {
    let sync = editor.overleaf
    var enable = false, prompts = 0, trust = 0, reviews = 0, extra = 0
    sync.panels.testResponse = { panel in
        switch panel.messageText {
        case "Open from Overleaf", "Check the destination", "Trust and open this project?":
            break
        case "Enable automatic sync for this project?":
            prompts += 1
            if prompts == 1 && !panel.informativeText.contains("tracked changes") { extra += 1 }
            if !enable { return .alertSecondButtonReturn }
        case "Trust the changes from Overleaf?":
            trust += 1
        case let title where title.hasPrefix("Review file"):
            reviews += 1
            return .alertSecondButtonReturn
        default: extra += 1
        }
        return .alertFirstButtonReturn
    }
    func require(_ pass: Bool, _ detail: String) throws {
        if !pass { throw LaunchError("Automatic sync check failed at \(detail), \(editor.window.subtitle)") }
    }
    func menu(_ name: String) throws -> NSMenu {
        let group: NSMenu?
        if name == "Automatic Sync" {
            group = try menu("Overleaf").item(withTitle: name)?.submenu
        } else {
            group = NSApp.mainMenu?.item(withTitle: name)?.submenu
        }
        guard let group else { throw LaunchError("Missing menu \(name)") }
        group.update()
        return group
    }
    func ready(_ condition: String = "true", requests: Int = 0) async throws {
        for _ in 0..<400 {
            if let failure = sync.testError { throw LaunchError("Unexpected error at \(condition) \(failure)") }
            if editor.ready && !sync.busy && sync.testBackgroundRequests >= requests,
               try await editor.web.evaluateJavaScript(
                "document.body.dataset.state==='ready' && !!(\(condition))") as? Bool == true {
                return
            }
            try await Task.sleep(nanoseconds: 50_000_000)
        }
        let state = try? await editor.web.evaluateJavaScript("""
            [document.body.dataset.state,rendered,revision,!!selection,draft(),!!drag,
             $('editMenu')?.hidden,document.body.inert,document.querySelector('dialog[open]')!==null].join(',')
            """)
        throw LaunchError("Timed out at \(condition), \(sync.testBackgroundRequests) checks, " +
                          "\(editor.window.subtitle), \(sync.testSchedulingState), \(state as? String ?? "")")
    }
    func choose(_ title: String, _ name: String = "Overleaf", wait condition: String = "true") async throws {
        let group = try menu(name)
        guard let item = group.item(withTitle: title), item.isEnabled else {
            throw LaunchError("Missing or disabled \(title), \(editor.window.subtitle)")
        }
        group.performActionForItem(at: group.index(of: item))
        try await ready(condition)
    }
    func chosen(_ title: String) throws {
        let options = try menu("Automatic Sync")
        try require(options.items.filter { $0.state == .on }.map(\.title) == [title], "setting \(title)")
    }
    func js(_ script: String) async throws {
        _ = try await editor.web.evaluateJavaScript(script + "; true")
    }
    func quiet() async throws {
        try await ready("!window.localProject.dirty() && rendered===revision")
        try await Task.sleep(nanoseconds: 2_150_000_000)
    }
    func tick(_ seconds: TimeInterval, _ expected: Int, active: Bool = true) async throws {
        sync.advanceForTest(seconds, active: active)
        try await ready()
        try require(sync.testBackgroundRequests == expected, "expected \(expected) attempts after \(seconds)s")
    }
    let note = "!!pages.querySelector('.comment[data-file=\"chapters/a.tex\"]')"
    try await ready("doc.source===sample")
    try await choose("Open from Overleaf…", "File", wait: note)
    try chosen("Off")
    try await choose("Every 10 Minutes", "Automatic Sync")
    try chosen("Off")
    try await js("""
        activateFile('chapters/a.tex');
        $('spacing').value='2';
        $('spacing').dispatchEvent(new Event('change'))
        """)
    try await ready("doc.name==='chapters/a.tex' && $('spacing').value==='2'")
    try await js("change(doc.source.replace('blue','orange'))")
    try await ready("doc.source.includes('orange')")
    // A dialog in another application can keep the smoke window from
    // becoming key. Drive focus explicitly, just as we drive connectivity.
    // The clock and alarm remain real until the first send is confirmed.
    sync.testFocus = true
    enable = true
    try await choose("Every 10 Minutes", "Automatic Sync")
    try chosen("Every 10 Minutes")
    print("Armed timer. \(sync.testSchedulingState)")
    try require(prompts == 2 && extra == 0 && sync.testBackgroundRequests == 0, "consent and grace")
    try await ready(note, requests: 1)
    try require(editor.window.subtitle.contains("Synced at") && sync.testBackgroundRequests == 1,
                "first real timer receipt")
    print("Passed automatic opt-in, warning, cancellation and a real scheduled send of nested text and spacing.")

    try await tick(599, 1)
    try await tick(1, 2)
    try await choose("Every 30 Minutes", "Automatic Sync")
    try chosen("Every 30 Minutes")
    try await tick(900, 2, active: false)
    try await tick(901, 2, active: false)
    sync.testFocus = false
    try await tick(1, 2)
    sync.testFocus = true
    try await tick(0, 3)
    try await choose("Pause Sync")
    try await tick(7200, 3)
    try await choose("Resume Sync")
    try await choose("Simulate Going Offline")
    try await tick(7200, 3)
    try await choose("Simulate Reconnecting")
    try await tick(4, 3)
    try await tick(1, 4)
    try await choose("Every 10 Minutes", "Automatic Sync")
    print("Passed cadence, changed interval, idle, focus, pause and coalesced reconnect checks.")

    // A peer-only update must be found even with a clean editor, without
    // prompting or compiling it until an explicit author action.
    sync.testChapter = { $0.replacingOccurrences(of: "12 units", with: "14 units") }
    try await choose("Edit Simulated Collaborator’s Copy…")
    try await tick(600, 5)
    try require(trust == 0 && editor.window.subtitle.contains("Update waiting"), "incoming trust")
    try await ready("doc.source.includes('12 units')")
    try await tick(3600, 5)
    try await choose("Sync Now", wait: "doc.source.includes('14 units')")
    try require(trust == 1 && extra == 0, "explicit apply")
    try await js("change(doc.source.replace('orange','yellow'))")
    try await ready("doc.source.includes('yellow')")
    try await tick(600, 5)
    try await quiet()
    sync.testBeforeReply = {
        try await js("change(doc.source.replace('yellow','green'))")
    }
    try await tick(5, 6)
    try await quiet()
    try await ready("doc.source.includes('green')")
    try await tick(600, 7)
    try await tick(600, 8)
    try require(editor.window.subtitle.contains("Synced at"), "later typing retained")
    print("Passed remote-only checks, explicit trust, deferral during typing and recovery of an edit during send.")

    sync.testChapter = { $0.replacingOccurrences(of: "14 units", with: "15 units") }
    try await choose("Edit Simulated Collaborator’s Copy…")
    try await js("change(doc.source.replace('14 units','16 units'))")
    try await quiet()
    try await tick(600, 9)
    try require(reviews == 0 && editor.window.subtitle.contains("Review needed"), "quiet conflict")
    try await tick(3600, 9)
    try await choose("Review Changes…")
    try await tick(600, 9)
    try require(reviews == 1 && trust == 1, "resolution requires manual sync")
    try await choose("Sync Now", wait: "doc.source.includes('15 units')")
    try await choose("Return to Local Editor", "File", wait: "!window.localProject && doc.source===sample")
    try await tick(3600, 9)
    try await choose("Open from Overleaf…", "File", wait: note + " && $('spacing').value==='2'")
    try chosen("Every 10 Minutes")
    try await quiet()
    // Leave while the worker has replied but the editor has not seen the
    // receipt. The window must wait for that attempt, then detach its timer.
    sync.testBeforeReply = { sync.perform("return") }
    sync.advanceForTest(5)
    try await ready("!window.localProject && doc.source===sample", requests: 10)
    try await tick(3600, 10)
    try await choose("Open from Overleaf…", "File", wait: note)
    try chosen("Every 10 Minutes")
    try await choose("Off", "Automatic Sync")
    try await tick(3600, 10)
    try chosen("Off")
    try await choose("Simulate Going Offline")
    try await choose("Return to Local Editor", "File", wait: "!window.localProject && doc.source===sample")
    try await choose("Simulate Reconnecting")
    try await tick(3600, 10)
    try require(prompts == 2 && reviews == 1 && trust == 2 && extra == 0, "unexpected dialog")
    print("Passed quiet conflict handling, explicit resolution, switching during a check, closed-project exclusion, saved settings and opt-out.")
}
#endif
