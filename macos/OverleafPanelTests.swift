#if INSITUTEX_SMOKE && OVERLEAF_PANEL_TESTS
// Standalone AppKit checks. Never run a modal loop, access the clipboard
// or use a live Keychain. Compile only alongside OverleafPanels.swift.
import AppKit

@main
@MainActor
struct OverleafPanelTests {
    static let demo = "https://git.overleaf.com/0123456789abcdef01234567"
    static let second = String(demo.dropLast()) + "8"
    static let first = NSApplication.ModalResponse.alertFirstButtonReturn
    static let local = NSApplication.ModalResponse.alertSecondButtonReturn
    static let third = NSApplication.ModalResponse.alertThirdButtonReturn

    static func main() throws {
        _ = NSApplication.shared
        NSApp.setActivationPolicy(.prohibited)
        addresses()
        credentials()
        automaticSync()
        choices()
        try conflicts()
        print("Passed native Overleaf address, token, automatic sync, trust, review, export, close and disconnect checks.")
    }

    static func controls(_ alert: NSAlert) -> [NSView] {
        alert.layout()
        guard let stack = alert.accessoryView as? NSStackView else { return [] }
        stack.layoutSubtreeIfNeeded()
        precondition(stack.frame.width > 300 && stack.frame.height > 10)
        precondition(stack.arrangedSubviews.allSatisfy { $0.frame.width > 300 && $0.frame.height > 10 })
        return stack.arrangedSubviews
    }

    static func addresses() {
        let id = String(demo.suffix(24))
        precondition(OverleafPanels.normalize(demo) == demo)
        precondition(OverleafPanels.normalize("https://git@git.overleaf.com/" + id.uppercased()) == demo)
        let web = "https://www.overleaf.com/project/" + id
        for raw in [demo, web, web + "/", "https://overleaf.com/project/" + id.uppercased(),
                    "https://git@git.overleaf.com/" + id] {
            precondition(OverleafPanels.projectAddress(raw) == demo)
        }
        for raw in ["https://overleaf.com.evil/project/" + id, "http://www.overleaf.com/project/" + id,
                    "https://user@overleaf.com/project/" + id, "https://www.overleaf.com/read/" + id,
                    web + "?q", web + "#", web + "/other", web + "\n", web + "/../" + id] {
            precondition(OverleafPanels.projectAddress(raw) == nil)
        }
        for raw in ["https://git.overleaf.com.evil/" + id, "https://git.overleaf.com@evil/" + id,
                    "https://git:secret@git.overleaf.com/" + id, "https://name@git.overleaf.com/" + id,
                    "https://git.overleaf.com:443/" + id, "https://git.overleaf.com/%30" + id.dropFirst(),
                    "http://git.overleaf.com/" + id, "file:///" + id, "ssh://git.overleaf.com/" + id,
                    "", String(demo.dropLast()), demo + "a", demo + "/", demo + "?q", demo + "#",
                    demo + "\n", demo + "\0", demo + " && false"] {
            precondition(OverleafPanels.normalize(raw) == nil)
            precondition(OverleafPanels.projectAddress(raw) == nil)
        }
        let sample = OverleafPanels(simulated: true)
        var calls = 0
        sample.testResponse = { alert in
            precondition(alert.informativeText.contains("Offline demonstration"))
            if calls == 0 {
                let field = controls(alert)[0] as! NSTextField
                precondition(field.stringValue == demo)
                field.stringValue = second
            } else {
                precondition(alert.informativeText.contains("git.overleaf.com"))
                precondition(alert.informativeText.contains(second.suffix(24)))
            }
            calls += 1
            return first
        }
        precondition(sample.destination() == second && calls == 2)
        precondition(sample.credential(for: second) == "offline-demo" && calls == 2)
        precondition(sample.backgroundCredential(for: second) == nil && calls == 2)
    }

    static func credentials() {
        let panels = OverleafPanels()
        var value = "fixture-secret"
        var remember = true
        var prompts = 0
        panels.testResponse = { alert in
            precondition(!alert.informativeText.contains(value))
            precondition(alert.messageText != "Can’t read the saved token")
            if let field = controls(alert).first as? NSSecureTextField {
                precondition(field.stringValue.isEmpty)
                precondition(alert.informativeText.contains("Project address confirmed"))
                prompts += 1
                field.stringValue = value
                let checkbox = controls(alert)[1] as! NSButton
                precondition(checkbox.state == .off)
                if remember { checkbox.state = .on }
            }
            return first
        }
        precondition(panels.backgroundCredential(for: demo) == nil)
        precondition(panels.credential(for: demo + "/") == nil && prompts == 0)
        precondition(panels.credential(for: demo) == value && prompts == 1)
        precondition(panels.backgroundCredential(for: demo) == nil)
        panels.authenticated(demo)
        precondition(panels.backgroundCredential(for: demo) == value)
        precondition(panels.backgroundCredential(for: demo + "/") == nil)
        precondition(panels.backgroundCredential(for: second) == nil)
        panels.clearSession(demo)
        panels.testKeychainLocked = true
        precondition(panels.backgroundCredential(for: demo) == nil)
        panels.testKeychainLocked = false
        precondition(panels.backgroundCredential(for: demo) == value)
        precondition(panels.credential(for: demo) == value && prompts == 1)
        value = "failed-replacement"
        precondition(panels.credential(for: demo, replace: true) == value && prompts == 2)
        precondition(panels.backgroundCredential(for: demo) == nil)
        precondition(panels.credential(for: demo) == value && prompts == 2)
        panels.clearSession(demo)
        precondition(panels.credential(for: demo) == "fixture-secret" && prompts == 2)
        value = "new-token"
        precondition(panels.credential(for: demo, replace: true) == value && prompts == 3)
        precondition(panels.credential(for: demo) == value && prompts == 3)
        panels.authenticated(demo)
        panels.clearSession(demo)
        precondition(panels.credential(for: demo) == value && prompts == 3)
        remember = false
        value = "session-only"
        precondition(panels.credential(for: second) == value && prompts == 4)
        panels.authenticated(second)
        precondition(panels.backgroundCredential(for: second) == value)
        precondition(panels.credential(for: second) == value && prompts == 4)
        panels.clearSession(second)
        precondition(panels.backgroundCredential(for: second) == nil)
        precondition(panels.credential(for: second) == value && prompts == 5)
        precondition(panels.forget(demo))
        precondition(panels.backgroundCredential(for: demo) == nil)
        value = "invalid token"
        precondition(panels.credential(for: demo) == nil && prompts == 6)
        value = "expired"
        remember = true
        precondition(panels.credential(for: demo) == value && prompts == 7)
        panels.authenticated(demo)
        panels.rejected(demo)
        precondition(panels.backgroundCredential(for: demo) == nil)
        value = "replacement"
        precondition(panels.credential(for: demo) == value && prompts == 8)
        panels.authenticated(demo)
        panels.clearSession(demo)
        precondition(panels.backgroundCredential(for: demo) == value)
        precondition(panels.credential(for: demo) == value && prompts == 8)
        value = second
        precondition(panels.credential(for: demo, replace: true) == nil && prompts == 9)
        value = "https://www.overleaf.com/project/" + demo.suffix(24)
        precondition(panels.credential(for: demo, replace: true) == nil && prompts == 10)
        value = "cancel-before-trust"
        precondition(panels.credential(for: second, replace: true) == value && prompts == 11)
        panels.discardUnconfirmed(second)
        value = "must-prompt-again"
        precondition(panels.credential(for: second) == value && prompts == 12)
        value = "offline-demo"
        precondition(panels.credential(for: second, replace: true) == nil && prompts == 13)
        precondition(panels.backgroundCredential(for: second) == nil)
        panels.rejected(demo)
        remember = false
        value = "accepted-for-session"
        precondition(panels.credential(for: demo) == value && prompts == 14)
        panels.authenticated(demo)
        panels.testResponse = { _ in preconditionFailure("Unexpected prompt from a scheduled check") }
        precondition(panels.backgroundCredential(for: demo) == value)
        panels.clearSession(demo)
        precondition(panels.backgroundCredential(for: demo) == nil)
    }

    static func automaticSync() {
        let sample = OverleafPanels(simulated: true)
        sample.testResponse = { alert in
            precondition(alert.informativeText.contains("Offline demonstration"))
            precondition(alert.informativeText.contains("tracked changes"))
            precondition(controls(alert).isEmpty)
            return first
        }
        precondition(sample.enableAutomatic(minutes: 10, firstSend: true))

        #if INSITUTEX_OVERLEAF
        let panels = OverleafPanels()
        let project = "Test paper\n" + demo
        var prompts = 0
        panels.testResponse = { alert in
            prompts += 1
            for text in [project, "15 minutes", "automatically send saved edits", "wait for your review",
                         "move or delete Overleaf comments and tracked changes"] {
                precondition(alert.informativeText.contains(text))
            }
            let consent = controls(alert).first as! NSButton
            let enable = alert.buttons[0]
            precondition(consent.title.contains("agreement permits background Git sync"))
            precondition(consent.state == .off && !enable.isEnabled && enable.keyEquivalent.isEmpty)
            if prompts == 1 { return first } // Even a scripted click cannot bypass consent.
            consent.performClick(nil)
            precondition(consent.state == .on && enable.isEnabled)
            return prompts == 2 ? local : first
        }
        precondition(!panels.enableAutomatic(minutes: 15, firstSend: true))
        precondition(!panels.enableAutomatic(minutes: 15, firstSend: true, project: demo + "/"))
        precondition(!panels.enableAutomatic(minutes: 15, firstSend: true, project: project))
        precondition(!panels.enableAutomatic(minutes: 15, firstSend: false, project: project))
        precondition(panels.enableAutomatic(minutes: 15, firstSend: false, project: project))
        precondition(prompts == 3)
        #endif
    }

    static func choices() {
        let panels = OverleafPanels(simulated: true)
        let roots = ["main.tex", "project/main.tex"]
        let paths = roots + ["figures/a.pdf", "style/unused.cls"]
        panels.testResponse = { alert in
            let views = controls(alert)
            let popup = views.last as! NSPopUpButton
            precondition(popup.indexOfSelectedItem == -1)
            popup.selectItem(at: 1)
            let list = (views[1] as! NSScrollView).documentView as! NSTextView
            precondition(!list.isEditable && list.string == paths.joined(separator: "\n"))
            return first
        }
        precondition(panels.trust(paths: paths, roots: roots) == roots[1])
        panels.testResponse = { alert in
            if alert.messageText == "Disconnect from Overleaf?" {
                #if INSITUTEX_OVERLEAF_PILOT
                precondition(alert.informativeText.contains("two original, unmodified test files"))
                #else
                precondition(!alert.informativeText.contains("This pilot"))
                #endif
            }
            return local
        }
        precondition(!panels.trustChanges(paths))
        precondition(!panels.disconnect())
        precondition(panels.warning() == .local && panels.close() == .local)
        panels.testResponse = { _ in third }
        precondition(panels.warning() == .cancel && panels.close() == .cancel)
        panels.testResponse = { _ in first }
        precondition(panels.warning() == .sync && panels.close() == .sync)
        precondition(panels.trustChanges(paths) && panels.disconnect())
    }

    static func conflicts() throws {
        let panels = OverleafPanels(simulated: true)
        let path = "manuscript/a.tex"
        let image = "plots/a.jpg"
        let paths = [path, image]
        let prefix = "\u{feff}% e\u{301} 🧪\r\n\\todo[inline]{Check}\r\n"
        let versions = ["12", "13", "14", "15", "16"].map { prefix + $0 + " units" }
        let text: [String: Any] = ["path": path, "binary": false, "reason": "Competing values",
                                   "base": versions[0], "mine": versions[1], "remote": versions[2],
                                   "resolution": ["choice": "combined", "text": versions[3]]]
        panels.testResponse = { alert in
            let views = controls(alert)
            let sources = views.compactMap { ($0 as? NSScrollView)?.documentView as? NSTextView }
            precondition(sources.count == 5)
            for (source, expected) in zip(sources.dropFirst(), versions) {
                precondition(source.string.utf8.elementsEqual(expected.utf8))
            }
            precondition(!sources.dropLast().contains(where: { $0.isEditable }))
            let result = sources.last!
            precondition(result.isEditable && !result.isRichText && !result.isAutomaticQuoteSubstitutionEnabled)
            result.string = versions[4]
            return third
        }
        let answer = panels.resolve(text, paths: paths)
        precondition(answer?["choice"] == "combined")
        precondition(answer?["text"]?.utf8.elementsEqual(versions[4].utf8) == true)
        let mine = Data()
        let remote = Data([0, 0xff, 0xd1])
        let binary: [String: Any] = ["path": image, "binary": true, "reason": "Both added a file",
                                     "base": NSNull(), "mine": mine.base64EncodedString(),
                                     "remote": remote.base64EncodedString()]
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: false)
        defer { try? FileManager.default.removeItem(at: folder) }
        var exported = [String]()
        panels.testExport = { name in
            precondition(!name.contains("/"))
            exported.append(name)
            return folder.appendingPathComponent(name)
        }
        panels.testResponse = { alert in
            _ = controls(alert)
            return exported.isEmpty ? third : local
        }
        precondition(panels.resolve(binary, paths: paths) == ["choice": "remote"])
        precondition(exported == ["Mine-a.jpg", "Overleaf-a.jpg"])
        let copies = try exported.map { try Data(contentsOf: folder.appendingPathComponent($0)) }
        precondition(copies == [mine, remote])
        panels.testResponse = { _ in .cancel }
        precondition(panels.resolve(text, paths: paths) == nil)
    }
}
#endif
