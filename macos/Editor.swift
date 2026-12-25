import AppKit
import WebKit
import UniformTypeIdentifiers

@MainActor
final class Editor: NSObject, NSApplicationDelegate, NSWindowDelegate, WKNavigationDelegate,
                    WKUIDelegate, WKScriptMessageHandlerWithReply {
    let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1250, height: 860),
                          styleMask: [.titled, .resizable, .closable, .miniaturizable],
                          backing: .buffered, defer: false)
    private(set) var web: WKWebView!
    private(set) var disabled = Set<String>()
    private(set) var lineSpacing = "original"
    private(set) var dialog = false
    private(set) var ready = false
    private(set) var field = false
    private var closing = false
    private var selectedFiles: [URL] = []
    private var selectedFolder: URL?
    private var mayReopen = true
    private(set) var settings: SettingsController?
    private(set) var settingsItem: NSStatusItem?
    private var activeTools: ResolvedTools?
    private var starting = true

    func applicationDidFinishLaunching(_ notification: Notification) {
        #if INSITUTEX_SMOKE
        if !verifyRelaunch {
            LastDocument.clearTestHistory()
            ToolPaths(texBin: testRecovery ? "invalid" : "").save()
        }
        #endif
        installMenus()
        let gear = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
        gear.button?.image = NSImage(systemSymbolName: "gearshape", accessibilityDescription: "In Situ TeX Settings")
        gear.button?.toolTip = "In Situ TeX Settings"
        gear.button?.target = self
        gear.button?.action = #selector(showSettings)
        settingsItem = gear
        window.delegate = self
        window.title = editorName
        window.minSize = NSSize(width: 760, height: 530)
        window.isReleasedWhenClosed = false
        window.tabbingMode = .disallowed
        window.center()
        window.setFrameAutosaveName("PageTeX Editor") // Keep the existing window position.
        Task {
            do {
                activeTools = try await ensureServer()
                try showEditor()
            } catch {
                starting = false
                failed(error)
            }
        }
    }

    @objc func showSettings() {
        guard !starting, window.attachedSheet == nil else { return }
        presentSettings()
    }

    private func presentSettings(problem: String? = nil) {
        NSApp.activate()
        if let settings {
            settings.window?.makeKeyAndOrderFront(nil)
            return
        }
        let controller = SettingsController(paths: ToolPaths.load(), problem: problem,
            loadPackages: { [weak self] in
                guard let self, self.ready, !self.closing else { return [] }
                let names = try? await self.web.evaluateJavaScript("window.pageTeXDesktop.packageNames()")
                return names as? [String] ?? []
            },
            apply: { [weak self] paths, tools in
                guard let self else { return }
                try await self.applyTools(tools)
                paths.save()
                self.settings = nil
            }, cancelled: { [weak self] in
                guard let self else { return }
                self.settings = nil
                if !self.ready { NSApp.terminate(nil) }
            })
        settings = controller
        controller.window?.center()
        controller.showWindow(nil)
        controller.window?.makeKeyAndOrderFront(nil)
    }

    private func applyTools(_ tools: ResolvedTools) async throws {
        if !ready {
            activeTools = try await ensureServer(tools, previous: activeTools)
            try showEditor()
            return
        }
        // Keep the loaded WebKit document (including drafts and undo history)
        // alive. Never switch the service in the middle of an editor action.
        guard window.attachedSheet == nil, !dialog,
              try await web.evaluateJavaScript("window.pageTeXDesktop.beginSettingsChange()") as? Bool == true else {
            throw LaunchError("Finish the current action or wait for typesetting, then click Apply again.")
        }
        do {
            activeTools = try await ensureServer(tools, previous: activeTools)
        } catch {
            _ = try? await web.evaluateJavaScript("window.pageTeXDesktop.endSettingsChange(false)")
            throw error
        }
        _ = try await web.evaluateJavaScript("window.pageTeXDesktop.endSettingsChange(true)")
        window.makeKeyAndOrderFront(nil)
    }

    private func showEditor() throws {
        let config = WKWebViewConfiguration()
        config.websiteDataStore = .nonPersistent()
        let path = Bundle.main.resourceURL!.appendingPathComponent("desktop.js")
        let script = try String(contentsOf: path, encoding: .utf8)
        let controller = config.userContentController
        controller.addScriptMessageHandler(self, contentWorld: .page, name: "pageTeX")
        controller.addUserScript(WKUserScript(source: script, injectionTime: .atDocumentEnd,
                                               forMainFrameOnly: true))
        web = WKWebView(frame: window.contentView!.bounds, configuration: config)
        web.uiDelegate = self
        web.navigationDelegate = self
        window.contentView = web
        window.makeKeyAndOrderFront(nil)
        NSApp.activate()
        window.makeFirstResponder(web)
        web.load(URLRequest(url: editorURL))
    }

    // Only the initial local document can host the bridge. Block navigation,
    // including dropped URLs and reloads that could discard an unsaved edit.
    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        let allowed = !ready && action.targetFrame?.isMainFrame == true &&
                      action.request.url == editorURL
        decisionHandler(allowed ? .allow : .cancel)
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        starting = false
        ready = true
        #if INSITUTEX_SMOKE
        guard !testing else { return }
        testing = true
        Task {
            do {
                if verifyRelaunch {
                    try await checkRelaunch(webView, window)
                    LastDocument.clearTestHistory()
                } else {
                    try await runSmoke(webView, window)
                    try await checkSettings(self)
                    try await checkFilePanels(self)
                }
                exit(0)
            } catch {
                failed(error)
            }
        }
        #endif
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!,
                 withError error: Error) { failed(error) }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!,
                 withError error: Error) { failed(error) }

    private func failed(_ error: Error) {
        starting = false
        #if INSITUTEX_SMOKE
        if testRecovery && !ready && ToolPaths.load().texBin == "invalid" {
            presentSettings(problem: error.localizedDescription)
            Task {
                do { try await checkStartupRecovery(self) }
                catch {
                    FileHandle.standardError.write(Data((error.localizedDescription + "\n").utf8))
                    exit(1)
                }
            }
            return
        }
        FileHandle.standardError.write(Data((error.localizedDescription + "\n").utf8))
        #else
        if !ready {
            presentSettings(problem: error.localizedDescription)
            return
        }
        let alert = NSAlert()
        alert.messageText = "Couldn’t load the editor"
        alert.informativeText = error.localizedDescription
        NSApp.activate()
        alert.runModal()
        if ready { return }
        #endif
        exit(1)
    }

    private func canClose() -> Bool {
        guard window.attachedSheet == nil, settings?.applying != true else { return false }
        guard window.isDocumentEdited || dialog else { return true }
        let alert = NSAlert()
        alert.messageText = "Discard changes to \(window.title)?"
        alert.informativeText = "Closing now will lose unsaved changes and any open drafts."
        alert.addButton(withTitle: "Keep Editing").keyEquivalent = "\r"
        alert.addButton(withTitle: "Discard Changes").hasDestructiveAction = true
        return alert.runModal() == .alertSecondButtonReturn
    }

    func windowShouldClose(_ sender: NSWindow) -> Bool { canClose() }
    func windowWillClose(_ notification: Notification) {
        closing = true
        settings?.close()
    }
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }
    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        closing || canClose() ? .terminateNow : .terminateCancel
    }

    func webView(_ webView: WKWebView, runJavaScriptConfirmPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping (Bool) -> Void) {
        guard frame.isMainFrame, webView.url == editorURL else { return completionHandler(false) }
        let opening = message.hasPrefix("Open")
        let alert = NSAlert()
        alert.messageText = opening ? "Open trusted LaTeX files?" : message
        if opening {
            alert.informativeText = "TeX runs locally without a sandbox. Only open files you trust." +
                (window.isDocumentEdited ? "\n\nYou have unsaved changes. Cancel to save a copy first." : "")
        }
        alert.addButton(withTitle: opening ? "Choose Files…" : "Discard")
        alert.addButton(withTitle: "Cancel")
        alert.beginSheetModal(for: window) { completionHandler($0 == .alertFirstButtonReturn) }
    }

    func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping ([URL]?) -> Void) {
        guard frame.isMainFrame, webView.url == editorURL else { return completionHandler(nil) }
        let panel = NSOpenPanel()
        panel.canChooseDirectories = parameters.allowsDirectories
        panel.canChooseFiles = !parameters.allowsDirectories
        panel.allowsMultipleSelection = parameters.allowsMultipleSelection && !parameters.allowsDirectories
        if parameters.allowsDirectories { panel.message = "Choose the folder containing the project files." }
        choose(panel) { urls in
            if let urls, !urls.isEmpty {
                if panel.canChooseDirectories {
                    self.selectedFolder = urls.first
                } else if panel.allowsMultipleSelection {
                    // The document chooser allows multiple files. Inserting
                    // an image or linking a bibliography uses a single file.
                    self.selectedFiles = urls
                    self.selectedFolder = nil
                }
            }
            completionHandler(urls)
        }
    }

    #if INSITUTEX_SMOKE
    var testChoice: ((NSSavePanel) -> [URL]?)?
    private let verifyRelaunch = CommandLine.arguments.contains("--verify-relaunch")
    private let testRecovery = CommandLine.arguments.contains("--test-recovery")
    private var testing = false
    func restartForSmoke() throws {
        web.configuration.userContentController.removeScriptMessageHandler(forName: "pageTeX")
        ready = false
        mayReopen = true
        selectedFiles = []
        selectedFolder = nil
        try showEditor()
    }
    #endif

    private func choose(_ panel: NSSavePanel, _ completion: @escaping ([URL]?) -> Void) {
        #if INSITUTEX_SMOKE
        if let testChoice { return completion(testChoice(panel)) }
        #endif
        panel.beginSheetModal(for: window) { result in
            guard result == .OK else { return completion(nil) }
            if let open = panel as? NSOpenPanel { completion(open.urls) }
            else { completion(panel.url.map { [$0] }) }
        }
    }

    func userContentController(_ userContentController: WKUserContentController,
                               didReceive message: WKScriptMessage,
                               replyHandler: @escaping (Any?, String?) -> Void) {
        guard message.frameInfo.isMainFrame, message.webView === web, web.url == editorURL,
              let request = message.body as? [String: Any] else {
            return replyHandler(nil, "Invalid editor request.")
        }
        if request["settings"] as? Bool == true {
            showSettings()
            return replyHandler(true, nil)
        }
        if request["reopen"] as? Bool == true && mayReopen {
            mayReopen = false
            Task {
                do {
                    guard let last = try LastDocument.previous() else { return replyHandler(false, nil) }
                    let files = try await Task.detached { try last.read() }.value
                    replyHandler(["root": last.root, "files": files, "archive": last.archive], nil)
                } catch {
                    replyHandler(nil, error.localizedDescription)
                }
            }
            return
        }
        guard let name = request["name"] as? String,
              name == (name as NSString).lastPathComponent else {
            return replyHandler(nil, "Invalid editor request.")
        }
        if let hashes = request["remember"] as? [String: String] {
            defer { selectedFiles = []; selectedFolder = nil }
            guard let last = LastDocument(root: name, hashes: hashes, selected: selectedFiles, folder: selectedFolder)
            else { return replyHandler(nil, "Couldn’t remember this document for next time.") }
            last.remember()
            return replyHandler(true, nil)
        }
        if let edited = request["edited"] as? Bool {
            window.title = name
            window.isDocumentEdited = edited
            dialog = request["dialog"] as? Bool ?? false
            field = request["field"] as? Bool ?? false
            lineSpacing = request["spacing"] as? String ?? "original"
            disabled = Set(request["disabled"] as? [String] ?? [])
            return replyHandler(true, nil)
        }
        // The page supplies suggested names and bytes only. The destination
        // always comes from the user's Mac save panel.
        let ext = (name as NSString).pathExtension.lowercased()
        guard ["tex","zip","pdf","bib"].contains(ext), let encoded = request["data"] as? String,
              let data = Data(base64Encoded: encoded), window.attachedSheet == nil else {
            return replyHandler(nil, "Couldn’t prepare the file for saving.")
        }
        let panel = NSSavePanel()
        panel.nameFieldStringValue = name
        panel.canCreateDirectories = true
        if let type = UTType(filenameExtension: ext) { panel.allowedContentTypes = [type] }
        choose(panel) { urls in
            guard let url = urls?.first else { return replyHandler(false, nil) }
            do {
                try data.write(to: url, options: .atomic)
                if ext == "tex" || ext == "zip" {
                    LastDocument(saved: url, suggested: name, data: data).remember()
                }
                replyHandler(true, nil)
            } catch {
                replyHandler(nil, error.localizedDescription)
            }
        }
    }
}
