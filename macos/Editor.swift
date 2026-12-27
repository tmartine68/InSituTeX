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
    private(set) var activeTools: ResolvedTools?
    private(set) var project = LocalProject.selected()
    private var preview: ProjectChannel?
    private var saver: ProjectChannel?
    lazy var overleaf = OverleafController(self)
    lazy var updates = AppUpdates(self)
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

    func applicationDidBecomeActive(_ notification: Notification) {
        #if INSITUTEX_BUNDLED
        updates.schedule()
        #endif
    }

    @objc func showSettings() {
        guard !starting, window.attachedSheet == nil, !overleaf.busy, NSApp.modalWindow == nil else { return }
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
        #if INSITUTEX_BUNDLED && INSITUTEX_OVERLEAF
        if project != nil && !tools.usesBundledEditor {
            throw LaunchError("Return to the local editor before changing the editor folder or Python for local files.")
        }
        #endif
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
        preview = nil
        saver = nil
        _ = try await web.evaluateJavaScript("window.pageTeXDesktop.endSettingsChange(true)")
        window.makeKeyAndOrderFront(nil)
    }

    func switchProject(to next: LocalProject?) throws {
        let old = project
        project = next
        do { try showEditor() }
        catch { project = old; throw error }
        LocalProject.remember(next)
    }

    private func showEditor() throws {
        #if INSITUTEX_BUNDLED && INSITUTEX_OVERLEAF
        if project != nil && activeTools?.usesBundledEditor != true {
            throw LaunchError("To reopen this Overleaf project, clear the editor folder and Python path in Settings.")
        }
        #endif
        let config = WKWebViewConfiguration()
        config.websiteDataStore = .nonPersistent()
        let path = Bundle.main.resourceURL!.appendingPathComponent("desktop.js")
        var script = try String(contentsOf: path, encoding: .utf8)
        if project != nil {
            let local = Bundle.main.resourceURL!.appendingPathComponent("managed.js")
            script += "\n" + (try String(contentsOf: local, encoding: .utf8))
        }
        let controller = config.userContentController
        controller.addScriptMessageHandler(self, contentWorld: .page, name: "pageTeX")
        controller.addUserScript(WKUserScript(source: script, injectionTime: .atDocumentEnd,
                                               forMainFrameOnly: true))
        if let previous = web {
            previous.configuration.userContentController.removeScriptMessageHandler(forName: "pageTeX")
            previous.navigationDelegate = nil
            previous.uiDelegate = nil
            previous.stopLoading()
            mayReopen = true
            selectedFiles = []
            selectedFolder = nil
            ready = false
            field = false
            dialog = false
            disabled = []
            window.isDocumentEdited = false
        }
        preview = nil
        saver = nil
        web = WKWebView(frame: window.contentView!.bounds, configuration: config)
        overleaf.reset()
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
        guard webView === web else { return }
        starting = false
        ready = true
        #if INSITUTEX_BUNDLED
        updates.schedule()
        #endif
        if project?.linked == true { overleaf.refresh() }
        #if INSITUTEX_SMOKE
        guard !testing else { return }
        testing = true
        Task {
            do {
                #if INSITUTEX_OVERLEAF
                guard CommandLine.arguments.contains("--test-overleaf-projects") else {
                    throw LaunchError("Start the isolated Overleaf projects test.")
                }
                try await checkOverleafProjects(self)
                #else
                if CommandLine.arguments.contains("--test-updates") {
                    try await testAppUpdates(self)
                } else if CommandLine.arguments.contains("--test-automatic") {
                    try await checkAutomatic(self)
                } else if CommandLine.arguments.contains("--test-overleaf") {
                    try await checkOverleaf(self)
                } else if project != nil {
                    try await checkManagedProject(webView)
                } else if verifyRelaunch {
                    try await checkRelaunch(webView, window)
                    LastDocument.clearTestHistory()
                } else {
                    try await runSmoke(webView, window)
                    try await checkSettings(self)
                    try await checkFilePanels(self)
                }
                #endif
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
        guard window.attachedSheet == nil, settings?.applying != true, NSApp.modalWindow == nil,
              !overleaf.busy || overleaf.fetching else { return false }
        if project != nil && ready && !closing {
            guard !dialog else { NSSound.beep(); return false }
            overleaf.leave { [self] in
                closing = true
                window.close()
            }
            return false
        }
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
        overleaf.shutdown()
        settings?.close()
    }
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }
    func applicationWillTerminate(_ notification: Notification) {
        updates.willTerminate()
    }
    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        closing || canClose() ? .terminateNow : .terminateCancel
    }

    func webView(_ webView: WKWebView, runJavaScriptConfirmPanelWithMessage message: String,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping (Bool) -> Void) {
        guard frame.isMainFrame, webView === web, webView.url == editorURL else { return completionHandler(false) }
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
        guard frame.isMainFrame, webView === web, webView.url == editorURL else { return completionHandler(nil) }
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
        if let operation = request["managed"] as? [String: Any] {
            guard let project, let tools = activeTools,
                  let action = operation["op"] as? String,
                  ["open", "save", "render", "pdf", "archive"].contains(action),
                  let encoded = try? JSONSerialization.data(withJSONObject: operation) else {
                return replyHandler(nil, "Invalid local project request.")
            }
            if action == "render", preview == nil {
                preview = ProjectChannel(.preview, project, tools: tools)
            }
            if (action == "open" || action == "save"), saver == nil {
                let writer = ProjectChannel(.save, project, tools: tools)
                saver = writer
                if action == "open" {
                    // Load the save helper alongside initial project loading.
                    Task { try? await writer.prepare() }
                }
            }
            let channel = action == "render" ? preview : action == "save" ? saver : nil
            Task {
                do {
                    let data: Data
                    if let channel {
                        data = try await channel.request(encoded)
                    } else {
                        data = try await Task.detached { try project.run(encoded, tools: tools) }.value
                    }
                    guard message.webView === self.web, self.project?.id == project.id else {
                        return replyHandler(nil, "This project is no longer open.")
                    }
                    if action == "render" {
                        // WebKit can parse the worker's JSON directly. Avoid
                        // materializing thousands of native glyph objects.
                        guard let json = String(data: data, encoding: .utf8) else {
                            return replyHandler(nil, "Invalid preview response.")
                        }
                        return replyHandler(json, nil)
                    }
                    let result = try JSONSerialization.jsonObject(with: data)
                    #if INSITUTEX_SMOKE
                    if action == "save", operation["draft"] is String,
                       CommandLine.arguments.contains("--interrupt-managed-save"),
                       (result as? [String: Any])?["version"] != nil {
                        // Force an unclean exit before the editor gets its save receipt.
                        kill(getpid(), SIGKILL)
                    }
                    #endif
                    replyHandler(result, nil)
                } catch {
                    replyHandler(nil, error.localizedDescription)
                }
            }
            return
        }
        if request["reopen"] as? Bool == true && mayReopen && project == nil {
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
            guard project == nil else { return replyHandler(nil, "Open local files in another window.") }
            defer { selectedFiles = []; selectedFolder = nil }
            let root = request["projectRoot"] as? String ?? name
            guard (root as NSString).lastPathComponent == name,
                  let last = LastDocument(root: root, hashes: hashes, selected: selectedFiles, folder: selectedFolder)
            else { return replyHandler(nil, "Check the selected project folder and use regular files without symbolic links.") }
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
            if project?.linked == true, let generation = request["localGeneration"] as? Int {
                overleaf.saved(generation: generation, pending: request["localPending"] as? Bool == true)
            }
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
                if self.project == nil && (ext == "tex" || ext == "zip") {
                    LastDocument(saved: url, suggested: name, data: data,
                                 projectRoot: request["projectRoot"] as? String).remember()
                }
                replyHandler(true, nil)
            } catch {
                replyHandler(nil, error.localizedDescription)
            }
        }
    }
}
