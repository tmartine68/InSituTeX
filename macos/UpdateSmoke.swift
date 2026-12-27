#if INSITUTEX_SMOKE
import AppKit
import WebKit

// Exercise the actual Mac menu and sheets with a fake feed. No change to
// the release app's settings and no need for GitHub credentials or network.
@MainActor func testAppUpdates(_ editor: Editor) async throws {
    let updates = editor.updates
    let preferences = UpdatePreferences()
    preferences.automatic = true
    preferences.skipped = nil
    let date = Date(timeIntervalSinceReferenceDate: 1000000)
    preferences.record(date)
    precondition(preferences.delay(at: date) == 86400)
    precondition(preferences.delay(at: date.addingTimeInterval(86400)) == 0)
    precondition(preferences.delay(at: date.addingTimeInterval(-10)) == 0)

    func wait(_ step: String, _ done: () -> Bool) async throws {
        for _ in 0..<300 {
            if done() { return }
            try await Task.sleep(nanoseconds: 50_000_000)
        }
        throw LaunchError("Update test timed out at \(step).")
    }
    func button(_ title: String, in view: NSView?) -> NSButton? {
        if let button = view as? NSButton, button.title == title { return button }
        for child in view?.subviews ?? [] {
            if let match = button(title, in: child) { return match }
        }
        return nil
    }
    func press(_ title: String) async throws {
        try await wait(title) { button(title, in: editor.window.attachedSheet?.contentView) != nil }
        button(title, in: editor.window.attachedSheet?.contentView)?.performClick(nil)
    }
    func done() async throws {
        try await wait("sheet dismissal and editor focus") {
            updates.canCheck && editor.window.isKeyWindow && NSApp.isActive
        }
    }
    guard let menu = NSApp.mainMenu?.items.first?.submenu,
          let command = menu.item(withTitle: "Check for Updates…") else {
        throw LaunchError("Missing update command")
    }
    func manual() {
        menu.update()
        precondition(command.isEnabled)
        menu.performActionForItem(at: menu.index(of: command))
    }

    // Keep an unapplied source edit through all the update decisions.
    for _ in 0..<200 {
        if try await editor.web.evaluateJavaScript("document.body.dataset.state==='ready' && !!sample") as? Bool == true { break }
        try await Task.sleep(nanoseconds: 50_000_000)
    }
    _ = try await editor.web.evaluateJavaScript("""
        panel(true); input.value += '\\n% Leave this draft open'; input.dispatchEvent(new Event('input')); true
        """)
    try await wait("unsaved edit") { editor.window.isDocumentEdited }
    NSApp.activate()
    editor.window.makeKeyAndOrderFront(nil)
    try await done()
    var lookups = 0, downloads = 0
    let link = URL(string: "https://example.invalid/")!
    let candidate = AppRelease(version: "1.10.0", page: link, download: link, digest: "", size: 54000000)
    updates.testFeed = { lookups += 1; return candidate }
    updates.testDownload = { downloads += 1; throw UpdateInstaller.Failure.untrusted }

    preferences.automatic = false
    updates.check(manual: false)
    precondition(lookups == 0 && updates.canCheck)
    manual()
    updates.check(manual: true)
    try await press("Remind Me Later")
    try await done()
    precondition(lookups == 1 && downloads == 0 && preferences.skipped == nil)
    preferences.automatic = true
    preferences.record(date)
    updates.schedule()
    try await press("Skip This Version")
    try await done()
    precondition(preferences.skipped == "1.10.0" && lookups == 2 && downloads == 0)
    updates.check(manual: false)
    try await done()
    precondition(lookups == 3)
    manual()
    try await press("Download Update")
    try await press("OK")
    try await done()
    precondition(lookups == 4 && downloads == 1)
    updates.testFeed = { nil }
    manual()
    try await press("OK")
    try await done()
    updates.testFeed = { throw URLError(.notConnectedToInternet) }
    updates.check(manual: false)
    try await done()
    manual()
    try await press("OK")
    try await done()
    updates.testFeed = { try await Task.sleep(nanoseconds: 60_000_000_000); return nil }
    manual()
    try await press("Cancel")
    try await done()
    guard try await editor.web.evaluateJavaScript("draft() && input.value.endsWith('Leave this draft open')") as? Bool == true,
          editor.window.isDocumentEdited else { throw LaunchError("Update check disturbed the draft") }
    print("Passed daily interval, automatic opt-out, native manual check, duplicate prevention, skip, remind, download consent, failed validation, current version, offline checks, cancellation and draft preservation.")
}
#endif
