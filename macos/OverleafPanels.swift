import AppKit
import LocalAuthentication
import Security

// The service and account are fixed by native code. Forgetting a project
// removes only this app's local entry, even if the same account-wide token
// happens to have been used for another manuscript.
private struct OverleafKeychain {
    private enum Failure: Error { case unavailable }
    #if INSITUTEX_SMOKE
    private var memory: [String: String] = [:]
    var locked = false
    func read(_ url: String, interactive: Bool = true) throws -> String? {
        if locked {
            precondition(!interactive, "Unexpected Keychain unlock prompt")
            throw Failure.unavailable
        }
        return memory[url]
    }
    mutating func write(_ value: String?, for url: String) throws { memory[url] = value }
    #else
    #if INSITUTEX_OVERLEAF && !INSITUTEX_BUNDLED
    private let service = "local.pagetex.overleaf.git.overleaf.com"
    #elseif INSITUTEX_OVERLEAF_PILOT
    private let service = "local.pagetex.overleaf-pilot.git.overleaf.com"
    #else
    private let service = "io.github.tmartine68.InSituTeX.git.overleaf.com"
    #endif
    private func query(_ url: String) -> [CFString: Any] {
        [kSecClass: kSecClassGenericPassword,
         kSecAttrService: service,
         kSecAttrAccount: url, kSecAttrSynchronizable: false]
    }

    func read(_ url: String, interactive: Bool = true) throws -> String? {
        var item = query(url)
        item[kSecReturnData] = true
        item[kSecMatchLimit] = kSecMatchLimitOne
        var result: CFTypeRef?
        let status: OSStatus
        if interactive {
            status = SecItemCopyMatching(item as CFDictionary, &result)
        } else {
            let context = LAContext()
            context.interactionNotAllowed = true
            item[kSecUseAuthenticationContext] = context
            // LAContext covers the data protection keychain. Existing Mac
            // login keychains also need the legacy UI switch. Keep its scope
            // to a single synchronous lookup on the main actor.
            var allowed: DarwinBoolean = false
            guard SecKeychainGetUserInteractionAllowed(&allowed) == errSecSuccess,
                  SecKeychainSetUserInteractionAllowed(false) == errSecSuccess else {
                throw Failure.unavailable
            }
            defer { SecKeychainSetUserInteractionAllowed(allowed.boolValue) }
            status = SecItemCopyMatching(item as CFDictionary, &result)
        }
        if status == errSecItemNotFound { return nil }
        guard status == errSecSuccess, let data = result as? Data,
              let token = String(data: data, encoding: .utf8) else { throw Failure.unavailable }
        return token
    }

    func write(_ value: String?, for url: String) throws {
        let item = query(url) as CFDictionary
        guard let value else {
            let status = SecItemDelete(item)
            guard status == errSecSuccess || status == errSecItemNotFound else { throw Failure.unavailable }
            return
        }
        var new = query(url)
        new[kSecValueData] = Data(value.utf8)
        new[kSecAttrLabel] = "In Situ TeX • git.overleaf.com • \(url.suffix(24))"
        new[kSecAttrAccessible] = kSecAttrAccessibleWhenUnlockedThisDeviceOnly
        var status = SecItemAdd(new as CFDictionary, nil)
        if status == errSecDuplicateItem {
            let update = [kSecValueData: Data(value.utf8)]
            status = SecItemUpdate(item, update as CFDictionary)
        }
        guard status == errSecSuccess else { throw Failure.unavailable }
    }
    #endif
}

@MainActor
final class OverleafPanels {
    enum Choice { case sync, local, cancel }
    private let simulated: Bool
    private var keychain = OverleafKeychain()
    private var session: [String: String] = [:]
    private var pending: [String: (value: String, remember: Bool)] = [:]
    private var refused = Set<String>()

    #if INSITUTEX_SMOKE
    var testResponse: ((NSAlert) -> NSApplication.ModalResponse)?
    var testExport: ((String) -> URL?)?
    var testKeychainLocked: Bool {
        get { keychain.locked }
        set { keychain.locked = newValue }
    }
    #endif

    init(simulated: Bool = false) { self.simulated = simulated }

    // Match the transport's entire URL grammar. No URL decoding, redirects,
    // passwords, ports, query strings, trailing slashes or Unicode lookalikes.
    static func normalize(_ raw: String) -> String? {
        let prefix = "https://git.overleaf.com/"
        guard raw.utf8.count <= 53, raw.utf8.allSatisfy({ $0 < 128 }),
              raw.range(of: #"\Ahttps://(?:git@)?git\.overleaf\.com/[0-9a-fA-F]{24}\z"#,
                        options: .regularExpression) != nil else { return nil }
        return prefix + raw.suffix(24).lowercased()
    }

    // A browser address is a convenience at the native input field only.
    // Never pass it to Git or use arbitrary URL components in the destination.
    static func projectAddress(_ raw: String) -> String? {
        if let url = normalize(raw) { return url }
        guard raw.utf8.count <= 64, raw.utf8.allSatisfy({ $0 < 128 }),
              raw.range(of: #"\Ahttps://(?:www\.)?overleaf\.com/project/[0-9a-fA-F]{24}/?\z"#,
                        options: .regularExpression) != nil else { return nil }
        let path = raw.hasSuffix("/") ? raw.dropLast() : raw[...]
        return normalize("https://git.overleaf.com/" + path.suffix(24))
    }

    private static func valid(_ token: String) -> Bool {
        (1...4096).contains(token.utf8.count) && token != "offline-demo" && !token.contains("://") &&
            token.utf8.allSatisfy { (33...126).contains($0) }
    }

    private func panel(_ title: String, _ detail: String, _ actions: [String] = ["OK"]) -> NSAlert {
        let alert = NSAlert()
        alert.messageText = title
        alert.informativeText = simulated ? "Offline demonstration\n\n" + detail : detail
        for action in actions {
            let button = alert.addButton(withTitle: action)
            if action == "Cancel" { button.keyEquivalent = "\u{1b}" }
        }
        return alert
    }

    // Require an explicit click for trust, sending edits, and conflict choices.
    @discardableResult
    private func show(_ alert: NSAlert, views: [NSView] = [], width: CGFloat = 450,
                      focus: NSView? = nil, explicit: Bool = false) -> NSApplication.ModalResponse {
        if !views.isEmpty {
            let stack = NSStackView(views: views)
            stack.orientation = .vertical
            stack.alignment = .leading
            stack.spacing = 7
            for view in views { view.widthAnchor.constraint(equalToConstant: width).isActive = true }
            stack.setFrameSize(stack.fittingSize)
            alert.accessoryView = stack
        }
        if explicit { alert.buttons.first?.keyEquivalent = "" }
        if let focus { alert.window.initialFirstResponder = focus }
        #if INSITUTEX_SMOKE
        if let testResponse { return testResponse(alert) }
        #endif
        return alert.runModal()
    }

    func destination() -> String? {
        let field = NSTextField()
        field.usesSingleLineMode = true
        field.placeholderString = "https://git.overleaf.com/…"
        field.setAccessibilityLabel("Overleaf project Git URL")
        let demo = "https://git.overleaf.com/0123456789abcdef01234567"
        if simulated { field.stringValue = demo }
        #if INSITUTEX_OVERLEAF
        field.placeholderString = "https://www.overleaf.com/project/…"
        field.setAccessibilityLabel("Overleaf project address")
        let detail = "Sync is experimental and starts in manual mode. Try a duplicate project first. Sending changes can affect Overleaf review comments and tracked changes.\n\nPaste the project address from your browser or Overleaf’s HTTPS Git address. Enter the token separately. Existing links open from this Mac."
        #elseif INSITUTEX_OVERLEAF_PILOT
        let detail = "Use only the new private project created from the test ZIP. Paste its Git address here. Enter your token separately in the next window. This pilot syncs only on request."
        #else
        let detail = simulated
            ? "This uses a sample project on this Mac. No connection to Overleaf or token is needed. Change the last digit to 8 for the second sample."
            : "Paste the HTTPS Git URL from your project’s Git integration panel. Keep your token separate."
        #endif
        let alert = panel("Open from Overleaf", detail, ["Continue", "Cancel"])
        guard show(alert, views: [field], focus: field) == .alertFirstButtonReturn else { return nil }
        #if INSITUTEX_OVERLEAF
        let destination = Self.projectAddress(field.stringValue.trimmingCharacters(in: .whitespacesAndNewlines))
        let help = "Paste the full https://www.overleaf.com/project/… or https://git.overleaf.com/… address with its 24-character project ID. Omit extra options, invitation links and passwords."
        #else
        let destination = Self.normalize(field.stringValue)
        let help = "Use https://git.overleaf.com/ followed by the 24-character project ID. Only the optional git@ username is allowed."
        #endif
        guard let url = destination,
              !simulated || url == demo || url == demo.dropLast() + "8" else {
            show(panel("Check the project address", simulated
                ? "Choose one of the two sample project addresses."
                : help))
            return nil
        }
        let address = "Host     git.overleaf.com\nProject     \(url.suffix(24))"
        #if INSITUTEX_OVERLEAF_PILOT
        let confirm = panel("Confirm the test project", address +
            "\n\nThis reserves the pilot on this Mac for this project, even after disconnecting. Check the ID before continuing.",
            ["Use This Project", "Cancel"])
        #else
        let confirm = panel("Check the destination", address, [simulated ? "Open Sample" : "Download", "Cancel"])
        #endif
        return show(confirm, explicit: true) == .alertFirstButtonReturn ? url : nil
    }

    // Timers must never present a token dialog, unlock Keychain or try
    // an unverified replacement. Only a foreground exchange can do that.
    func backgroundCredential(for url: String) -> String? {
        guard !simulated, Self.normalize(url) == url, pending[url] == nil else { return nil }
        if let value = session[url] { return value }
        guard !refused.contains(url), let value = try? keychain.read(url, interactive: false),
              Self.valid(value) else { return nil }
        return value
    }

    func credential(for url: String, replace: Bool = false) -> String? {
        guard Self.normalize(url) == url else { return nil }
        if simulated { return "offline-demo" }
        if replace { clearSession(url) }
        if let staged = pending[url] { return staged.value }
        if let value = session[url] { return value }
        if !replace && !refused.contains(url) {
            do {
                if let value = try keychain.read(url), Self.valid(value) {
                    session[url] = value
                    return value
                }
            } catch {
                show(panel("Can’t read the saved token", "Unlock your login keychain or enter a token for this session."))
            }
        }
        let field = NSSecureTextField()
        field.placeholderString = "Paste the secret Git token here"
        field.setAccessibilityLabel("Overleaf Git token")
        defer { field.stringValue = "" }
        let remember = NSButton(checkboxWithTitle: "Remember for this project in Keychain", target: nil, action: nil)
        let message = "Project address confirmed. Paste your token from Overleaf’s Account Settings → Git integration below.\n\n" +
            "The token can access other projects. This app uses it only for project \(url.suffix(24)) on git.overleaf.com."
        let alert = panel(replace ? "Replace the Overleaf Git token" : "Enter your Overleaf Git token",
                          message, ["Continue", "Cancel"])
        guard show(alert, views: [field, remember], focus: field) == .alertFirstButtonReturn else { return nil }
        let token = field.stringValue
        guard Self.valid(token) else {
            show(panel("Check the token", "The project address is already set. Paste only the secret Git token, without spaces or line breaks."))
            return nil
        }
        pending[url] = (token, remember.state == .on)
        return token
    }

    // Never replace a saved credential until the worker confirms access.
    func authenticated(_ url: String) {
        guard let token = pending.removeValue(forKey: url) else { return }
        session[url] = token.value
        if token.remember {
            do {
                try keychain.write(token.value, for: url)
                refused.remove(url)
            }
            catch {
                show(panel("Can’t save the token in Keychain",
                           "You can continue working. You may need to enter the token again next time."))
            }
        }
    }

    func clearSession(_ url: String) {
        pending[url] = nil
        session[url] = nil
    }

    func discardUnconfirmed(_ url: String) { pending[url] = nil }

    // A first download can fail before a linked project exists. Prompt
    // again even when the rejected credential came from Keychain.
    func rejected(_ url: String) {
        clearSession(url)
        refused.insert(url)
    }

    @discardableResult
    func forget(_ url: String) -> Bool {
        guard Self.normalize(url) == url else { return false }
        let message = "This removes the saved token for git.overleaf.com/\(url.suffix(24)) on this Mac. " +
            "The token stays valid on Overleaf. Other projects keep their own saved entries."
        guard show(panel("Forget this project’s token?", message, ["Forget Token", "Cancel"]),
                   explicit: true) == .alertFirstButtonReturn else { return false }
        clearSession(url)
        if simulated { return true }
        do { try keychain.write(nil, for: url); return true }
        catch {
            show(panel("Can’t remove the saved token", "Unlock your login keychain and try again."))
            return false
        }
    }

    private func source(_ value: String, label: String, height: CGFloat,
                        editable: Bool = false) -> NSScrollView {
        let scroll = NSTextView.scrollableTextView()
        let text = scroll.documentView as! NSTextView
        text.isRichText = false
        text.isEditable = editable
        text.isSelectable = true
        text.allowsUndo = editable
        text.isAutomaticQuoteSubstitutionEnabled = false
        text.isAutomaticDashSubstitutionEnabled = false
        text.isAutomaticSpellingCorrectionEnabled = false
        text.isAutomaticTextReplacementEnabled = false
        text.isAutomaticLinkDetectionEnabled = false
        text.isAutomaticTextCompletionEnabled = false
        text.font = .monospacedSystemFont(ofSize: 12, weight: .regular)
        text.textContainerInset = NSSize(width: 3, height: 5)
        text.string = value
        text.setAccessibilityLabel(label)
        scroll.borderType = .bezelBorder
        scroll.heightAnchor.constraint(equalToConstant: height).isActive = true
        return scroll
    }

    #if INSITUTEX_OVERLEAF
    // The Git tree has no project display name. A nickname belongs to one
    // local copy, including after disconnect. Never write it to the paper.
    #if INSITUTEX_SMOKE
    private var nameKeys: [String: String] = [:]
    #endif
    func rememberName(_ name: String, id: String) {
        let label = String(name.trimmingCharacters(in: .whitespacesAndNewlines).prefix(64))
        guard !label.isEmpty, label.rangeOfCharacter(from: .controlCharacters) == nil else { return }
        #if INSITUTEX_SMOKE
        nameKeys[id] = label
        #else
        UserDefaults.standard.set(label, forKey: "OverleafName." + id)
        #endif
    }

    func name(_ id: String) -> String? {
        #if INSITUTEX_SMOKE
        return nameKeys[id]
        #else
        return UserDefaults.standard.string(forKey: "OverleafName." + id)
        #endif
    }

    func savedProject(_ projects: [[String: Any]], current: String?, unavailable: Int) -> String? {
        let popup = NSPopUpButton()
        popup.setAccessibilityLabel("Saved projects on this Mac")
        var ids: [String] = []
        for project in projects {
            guard let id = project["id"] as? String,
                  id.range(of: #"\A[0-9a-f]{32}\z"#, options: .regularExpression) != nil,
                  let url = project["destination"] as? String, Self.normalize(url) == url,
                  let root = project["root"] as? String,
                  let connected = project["connected"] as? Bool,
                  let pending = project["pending"] as? Bool else { continue }
            let label = name(id) ?? String(root.suffix(60))
            let state = connected ? (pending ? "Changes waiting" : "Linked") : "Disconnected · \(id.prefix(6))"
            let title = "\(label) · …\(url.suffix(8)) · \(state)" + (id == current ? " · Open" : "")
            // NSMenu accepts duplicate titles and preserves a one-to-one
            // row index even for identically named local manuscripts.
            popup.menu?.addItem(withTitle: title, action: nil, keyEquivalent: "")
            popup.lastItem?.toolTip = "\(root)\n\(url)"
            ids.append(id)
        }
        let warning = unavailable > 0 ? "\n\nSome saved copies couldn’t be verified. Their files remain on this Mac." : ""
        if ids.isEmpty {
            show(panel("Saved Overleaf Projects", "Use File → Open from Overleaf… to add your first project." + warning))
            return nil
        }
        popup.selectItem(at: ids.firstIndex(where: { $0 != current }) ?? 0)
        let alert = panel("Saved Overleaf Projects",
                          "Open a local copy. If you enabled automatic sync for that project, checks resume while you work." + warning,
                          ["Open", "Cancel"])
        guard show(alert, views: [popup], width: 530, focus: popup) == .alertFirstButtonReturn,
              ids.indices.contains(popup.indexOfSelectedItem) else { return nil }
        return ids[popup.indexOfSelectedItem]
    }
    #endif

    func trust(paths: [String], roots: [String], named: ((String) -> Void)? = nil,
               parent: String? = nil, customLocation: ((Bool) -> Void)? = nil) -> String? {
        let tree = source(paths.joined(separator: "\n"), label: "Project files", height: 185)
        guard !roots.isEmpty else {
            show(panel("No main document found", "Check that the project has a supported main .tex file."),
                 views: [tree])
            return nil
        }
        let popup = NSPopUpButton()
        popup.addItems(withTitles: roots)
        popup.setAccessibilityLabel("Main LaTeX file")
        if roots.count > 1 { popup.selectItem(at: -1) }
        let alert = panel("Trust and open this project?",
                          "TeX and local packages can execute code with your permissions. Review the files and choose the main document. Only compile projects you trust.",
                          ["Trust and Open", "Cancel"])
        var labels: [NSView] = [NSTextField(labelWithString: "\(paths.count) project files"), tree]
        #if INSITUTEX_OVERLEAF
        let name = NSTextField()
        name.usesSingleLineMode = true
        name.placeholderString = "Project name on this Mac"
        name.setAccessibilityLabel("Project name on this Mac")
        labels += [NSTextField(labelWithString: "Local name (optional)"), name]
        let custom = NSButton(checkboxWithTitle: "Choose a different parent folder…", target: nil, action: nil)
        if let parent {
            let location = NSTextField(labelWithString: "New project folder inside " + parent)
            location.lineBreakMode = .byTruncatingMiddle
            location.toolTip = parent
            location.font = .systemFont(ofSize: 12)
            location.textColor = .secondaryLabelColor
            labels += [location, custom]
        }
        #endif
        labels += [NSTextField(labelWithString: "Main LaTeX file"), popup]
        guard show(alert, views: labels, explicit: true) == .alertFirstButtonReturn else { return nil }
        guard roots.indices.contains(popup.indexOfSelectedItem) else {
            show(panel("Choose a main document", "Open the project again and select its main .tex file."))
            return nil
        }
        #if INSITUTEX_OVERLEAF
        named?(name.stringValue)
        customLocation?(custom.state == .on)
        #endif
        return roots[popup.indexOfSelectedItem]
    }

    #if INSITUTEX_OVERLEAF
    func trustFolder(_ paths: [String], folder: String, recovery: Bool, automatic: Bool) -> Bool {
        var message = folder + "\n\nOnly reload files you trust. TeX can run code on this Mac. Reloading clears Undo."
        if recovery {
            message += " First save a ZIP of the editor contents, including your draft if present. Reloading will replace those edits with the files on disk."
        }
        if automatic { message += " Automatic sync will turn off for this paper." }
        let alert = panel("Reload changes made outside In Situ TeX?", message,
                          [recovery ? "Save a Copy and Reload…" : "Trust and Reload", "Cancel"])
        let list = source(paths.joined(separator: "\n"), label: "Changed files", height: 165)
        return show(alert, views: [list], explicit: true) == .alertFirstButtonReturn
    }

    func unchangedFolder(_ folder: String) {
        show(panel("Your project folder is up to date", folder))
    }
    #endif

    func trustChanges(_ paths: [String]) -> Bool {
        let alert = panel("Trust the changes from Overleaf?",
                          "TeX and local packages can execute code with your permissions. Only accept changes from contributors you trust. Cancel keeps your current local files. Edits already sent to Overleaf stay there.",
                          ["Trust and Apply", "Cancel"])
        let changes = source(paths.joined(separator: "\n"), label: "Changed files", height: 160)
        return show(alert, views: [changes], explicit: true) == .alertFirstButtonReturn
    }

    func warning(project: String = "") -> Choice {
        let alert = panel("Allow sending edits for this project?",
                          (project.isEmpty ? "" : project + "\n\n") +
                          "Sending edits through Git can move or delete Overleaf comments and tracked changes. If you need to keep that review history, use a copy or keep syncing off.",
                          ["Allow Sending", "Work Locally", "Cancel"])
        switch show(alert, explicit: true) {
        case .alertFirstButtonReturn: return .sync
        case .alertSecondButtonReturn: return .local
        default: return .cancel
        }
    }

    #if INSITUTEX_OVERLEAF
    private final class AutomaticConsent: NSButton {
        weak var enableButton: NSButton?
        @objc func changed() { enableButton?.isEnabled = state == .on }
    }
    #endif

    func enableAutomatic(minutes: Int, firstSend: Bool, project: String = "") -> Bool {
        let scope = (project.isEmpty ? "" : project + "\n\n") +
            "While you’re working, In Situ TeX will check this project about every \(minutes) minutes " +
            "and automatically send saved edits, including comments and spacing. " +
            "Incoming changes wait for your review before they are applied on this Mac. " +
            "You can pause sync or turn it off in the Overleaf menu."
        let warning = "\n\nSending edits through Git can move or delete Overleaf comments and tracked changes. " +
            "If you need to keep that review history, use a copy or keep syncing off."
        let alert = panel("Enable automatic sync for this project?", scope + (firstSend || !simulated ? warning : ""),
                          ["Enable Automatic Sync", "Cancel"])
        #if INSITUTEX_OVERLEAF
        if !simulated {
            guard let url = project.components(separatedBy: "\n").last, Self.normalize(url) == url else { return false }
            let consent = AutomaticConsent(checkboxWithTitle: "My Overleaf agreement permits background Git sync.",
                                           target: nil, action: #selector(AutomaticConsent.changed))
            consent.target = consent
            consent.enableButton = alert.buttons[0]
            consent.changed()
            return show(alert, views: [consent], explicit: true) == .alertFirstButtonReturn && consent.state == .on
        }
        #endif
        return show(alert, explicit: true) == .alertFirstButtonReturn
    }

    func close(project: String = "") -> Choice {
        let alert = panel("Changes are waiting to send",
                          (project.isEmpty ? "" : project + "\n\n") +
                          "Close with a local copy to keep changes on this Mac and sync them later.",
                          ["Sync and Close", "Close with Local Copy", "Cancel"])
        switch show(alert, explicit: true) {
        case .alertFirstButtonReturn: return .sync
        case .alertSecondButtonReturn: return .local
        default: return .cancel
        }
    }

    func disconnect() -> Bool {
        var detail = "Your local copy and pending work stay on this Mac. The project on Overleaf is unchanged. Removing a saved token is a separate action."
        #if INSITUTEX_OVERLEAF_PILOT
        detail += "\n\nThis pilot can only reconnect to the two original, unmodified test files. To keep this connection for later, cancel and choose Pause Sync or simply quit the app."
        #elseif INSITUTEX_OVERLEAF
        detail += "\n\nYou can reopen this copy through Saved Overleaf Projects. Opening the address again creates a separate link. To resume sending these edits later, choose Pause Sync instead."
        #endif
        let alert = panel("Disconnect from Overleaf?", detail, ["Disconnect", "Cancel"])
        return show(alert, explicit: true) == .alertFirstButtonReturn
    }

    // Review one file per decision. The controller durably records the
    // choice before moving on to the next path, and rechecks both tips
    // before acting on it. No markers or placeholders enter the source.
    func resolve(_ entry: [String: Any], paths: [String]) -> [String: String]? {
        let keys = ["base", "mine", "remote"]
        guard let name = entry["path"] as? String, let index = paths.firstIndex(of: name),
              let binary = entry["binary"] as? Bool,
              keys.allSatisfy({ entry[$0] is String || entry[$0] is NSNull }) else { return nil }
        let contents = keys.map { entry[$0] as? String }
        let previous = entry["resolution"] as? [String: String]
        let saved = ["mine": "Mine", "remote": "Overleaf", "combined": "Combined"][previous?["choice"] ?? ""]
        let detail = (entry["reason"] as? String ?? "Both versions changed") + "." +
            (saved.map { " Saved choice — " + $0 + "." } ?? "") +
            "\nChoose a complete version of the file. Cancel to return later."
        let actions = [contents[1] == nil ? "Delete as in Mine" : "Keep Mine",
                       contents[2] == nil ? "Delete as in Overleaf" : "Keep Overleaf",
                       binary ? "Export Copies…" : "Use Combined", "Cancel"]
        let title = "Review file \(index + 1) of \(paths.count)"
        let labels = ["Base", "Mine", "Overleaf"]
        let listing = paths.enumerated().map { ($0.offset == index ? "→ " : "  ") + $0.element }
        let files = source(listing.joined(separator: "\n"), label: "Files to review",
                           height: paths.count == 1 ? 38 : 60)
        let position = listing.prefix(index).reduce(0) { $0 + $1.utf16.count + 1 }
        if binary {
            let copies = contents.map { $0.flatMap { Data(base64Encoded: $0) } }
            guard zip(contents, copies).allSatisfy({ ($0 == nil) == ($1 == nil) }) else { return nil }
            let sizes = zip(labels, copies).map { label, bytes in
                label + "    " + (bytes.map { "\($0.count) bytes" } ?? "Absent")
            }
            while true {
                let alert = panel(title, detail, actions)
                let description = NSTextField(labelWithString: sizes.joined(separator: "\n"))
                reveal(position, in: files)
                switch show(alert, views: [files, description], width: 570, explicit: true) {
                case .alertFirstButtonReturn: return ["choice": "mine"]
                case .alertSecondButtonReturn: return ["choice": "remote"]
                case .alertThirdButtonReturn:
                    for i in [1, 2] {
                        guard let bytes = copies[i] else { continue }
                        let leaf = (name as NSString).lastPathComponent
                        if !export(bytes, name: labels[i] + "-" + leaf) { break }
                    }
                default: return nil
                }
            }
        }

        // Show full files. Align the panes at their earliest difference in
        // UTF-16 units (including decomposed accents and CRLF). This is only
        // a reading aid, never the basis for a merge or a source rewrite.
        let existing = contents.compactMap { $0 }
        guard let first = existing.first else { return nil }
        var offset = first.utf16.count
        for other in existing.dropFirst() {
            var shared = 0
            for (a, b) in zip(first.utf16, other.utf16) {
                if shared == offset || a != b { break }
                shared += 1
            }
            offset = shared
        }
        var views: [NSView] = [files]
        for (label, value) in zip(labels, contents) {
            let status = value == nil ? " • absent" : value == "" ? " • empty" : ""
            let pane = source(value ?? "", label: label, height: 61)
            views.append(NSTextField(labelWithString: label + status))
            views.append(pane)
            reveal(offset, in: pane)
        }
        let initial = previous?["text"] ?? contents[1] ?? contents[2] ?? ""
        let combined = source(initial, label: "Combined source", height: 92, editable: true)
        views.append(NSTextField(labelWithString: "Combined • edit the result here"))
        views.append(combined)
        reveal(position, in: files)
        reveal(offset, in: combined)
        switch show(panel(title, detail, actions), views: views, width: 580, explicit: true) {
        case .alertFirstButtonReturn: return ["choice": "mine"]
        case .alertSecondButtonReturn: return ["choice": "remote"]
        case .alertThirdButtonReturn:
            guard let editor = combined.documentView as? NSTextView else { return nil }
            return ["choice": "combined", "text": editor.string]
        default: return nil
        }
    }

    private func reveal(_ offset: Int, in pane: NSScrollView) {
        // AppKit sizes the text containers when the alert lays out.
        DispatchQueue.main.async { [weak pane] in
            guard let text = pane?.documentView as? NSTextView else { return }
            let value = text.string as NSString
            let start = min(value.length, offset)
            let range = start == value.length ? NSRange(location: start, length: 0)
                : value.rangeOfComposedCharacterSequence(at: start)
            text.scrollRangeToVisible(range)
        }
    }

    private func export(_ bytes: Data, name: String) -> Bool {
        let url: URL?
        #if INSITUTEX_SMOKE
        url = testExport?(name)
        #else
        let save = NSSavePanel()
        save.message = "Choose where to save a copy. Only open files you trust."
        save.nameFieldStringValue = name
        save.canCreateDirectories = true
        url = save.runModal() == .OK ? save.url : nil
        #endif
        guard let url else { return false }
        do {
            try bytes.write(to: url, options: .atomic)
            return true
        } catch {
            show(panel("Couldn’t export a copy", "Check the destination and available space."))
            return false
        }
    }
}
