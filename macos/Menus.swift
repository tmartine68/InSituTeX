import AppKit
import WebKit

extension Editor: NSMenuItemValidation {
    func installMenus() {
        let bar = NSMenu()
        func menu(_ title: String) -> NSMenu {
            let menu = NSMenu(title: title)
            bar.addItem(withTitle: title, action: nil, keyEquivalent: "").submenu = menu
            return menu
        }
        func item(_ menu: NSMenu, _ title: String, _ key: String, _ action: Selector) {
            menu.addItem(withTitle: title, action: action, keyEquivalent: key)
        }
        func command(_ menu: NSMenu, _ title: String, _ id: String, _ key: String = "",
                     _ modifiers: NSEvent.ModifierFlags = .command) {
            let entry = menu.addItem(withTitle: title, action: #selector(performCommand), keyEquivalent: key)
            entry.keyEquivalentModifierMask = modifiers
            entry.representedObject = id
            entry.target = self
        }
        let app = menu(editorName)
        item(app, "About \(editorName)", "", #selector(NSApplication.orderFrontStandardAboutPanel(_:)))
        app.addItem(.separator())
        let preferences = app.addItem(withTitle: "Settings…", action: #selector(showSettings), keyEquivalent: ",")
        preferences.target = self
        preferences.image = NSImage(systemSymbolName: "gearshape", accessibilityDescription: nil)
        app.addItem(.separator())
        item(app, "Hide \(editorName)", "h", #selector(NSApplication.hide(_:)))
        item(app, "Show All", "", #selector(NSApplication.unhideAllApplications(_:)))
        app.addItem(.separator())
        item(app, "Quit \(editorName)", "q", #selector(NSApplication.terminate(_:)))
        let file = menu("File")
        command(file, "Open…", "openTex", "o")
        command(file, "Save As…", "saveTex", "s")
        command(file, "Export PDF…", "savePdf", "e", [.command, .shift])
        file.addItem(.separator())
        item(file, "Close", "w", #selector(NSWindow.performClose(_:)))
        let edit = menu("Edit")
        command(edit, "Undo", "undo", "z")
        command(edit, "Redo", "redo", "z", [.command, .shift])
        edit.addItem(.separator())
        command(edit, "Cut", "cut", "x")
        command(edit, "Copy", "copy", "c")
        command(edit, "Paste", "paste", "v")
        command(edit, "Select All", "selectAll", "a")
        edit.addItem(.separator())
        command(edit, "Styles…", "styles")
        command(edit, "Reference Library…", "library")
        let insert = menu("Insert")
        command(insert, "Equation…", "insertFormula")
        command(insert, "Figure…", "insertFigure")
        command(insert, "Table…", "insertTable")
        command(insert, "Comment…", "insertComment")
        command(insert, "Reference…", "insertRef")
        command(insert, "Citation…", "cite")
        let view = menu("View")
        command(view, "Toggle LaTeX Source", "sourceToggle", "l", [.command, .option])
        command(view, "Highlight Editable Text", "highlight")
        let spacing = NSMenu(title: "Line Spacing")
        view.addItem(withTitle: spacing.title, action: nil, keyEquivalent: "").submenu = spacing
        for (title, value) in [("Default", "original"), ("Single", "1"), ("1.5 Lines", "1.5"), ("Double", "2")] {
            command(spacing, title, "spacing:\(value)")
        }
        view.addItem(.separator())
        command(view, "Zoom In", "plus", "=")
        command(view, "Zoom Out", "minus", "-")
        command(view, "Fit to Width", "zoom", "0")
        let windows = menu("Window")
        item(windows, "Minimize", "m", #selector(NSWindow.performMiniaturize(_:)))
        item(windows, "Zoom", "", #selector(NSWindow.performZoom(_:)))
        let help = menu("Help")
        let source = help.addItem(withTitle: "Source Code and License…", action: #selector(showSource), keyEquivalent: "")
        source.target = self
        NSApp.windowsMenu = windows
        NSApp.mainMenu = bar
    }

    @objc private func showSource() {
        let version = Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? ""
        let base = "https://github.com/tmartine68/InSituTeX"
        let localBuild = Bundle.main.object(forInfoDictionaryKey: "InSituTeXLocalBuild") as? Bool == true
        let panel = NSAlert()
        panel.messageText = "In Situ TeX \(version)"
        panel.informativeText = "You can share and modify In Situ TeX under the GNU Affero General Public License, version 3. It comes without warranty. " +
            (localBuild ? "This local build may include changes beyond the latest public release." :
                "The release includes the corresponding source and build instructions.")
        panel.addButton(withTitle: localBuild ? "View Public Releases" : "View Release and Source")
        panel.addButton(withTitle: "Close")
        panel.addButton(withTitle: "View License")
        let choice = panel.runModal()
        if choice == .alertFirstButtonReturn {
            NSWorkspace.shared.open(URL(string: base + (localBuild ? "/releases" : "/releases/tag/v" + version))!)
        } else if choice == .alertThirdButtonReturn {
            let local = Bundle.main.resourceURL!.appendingPathComponent("Notices/LICENSE")
            NSWorkspace.shared.open(FileManager.default.fileExists(atPath: local.path)
                                    ? local : URL(string: base + "/blob/main/LICENSE")!)
        }
    }

    // Let native panels and WebKit text fields keep their own selection,
    // clipboard and undo stack. Page edits use the source transaction history.
    private func useResponder(_ id: String) -> Bool {
        (field || window.attachedSheet != nil || settings?.window?.isKeyWindow == true ||
            settings?.window?.attachedSheet != nil) &&
            ["copy","cut","paste","selectAll","undo","redo"].contains(id)
    }

    func validateMenuItem(_ item: NSMenuItem) -> Bool {
        guard let id = item.representedObject as? String else { return true }
        let spacing = id.hasPrefix("spacing:")
        if spacing { item.state = id == "spacing:\(lineSpacing)" ? .on : .off }
        guard settings?.applying != true else { return false }
        if useResponder(id) { return true }
        guard ready, settings?.window?.isKeyWindow != true, settings?.window?.attachedSheet == nil,
              window.attachedSheet == nil, id != "selectAll" else { return false }
        return !dialog && !disabled.contains(spacing ? "spacing" : id)
    }

    @objc private func performCommand(_ item: NSMenuItem) {
        guard let id = item.representedObject as? String, validateMenuItem(item) else { return }
        if useResponder(id) {
            NSApp.sendAction(Selector(id + ":"), to: nil, from: item)
            return
        }
        // Only a user-initiated Paste command can send text from the pasteboard.
        let text = id == "paste" ? NSPasteboard.general.string(forType: .string) ?? "" : ""
        web.callAsyncJavaScript("return window.pageTeXDesktop.command(id, text)",
                                arguments: ["id": id, "text": text], in: nil, in: .page,
                                completionHandler: nil)
    }
}
