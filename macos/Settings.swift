import AppKit

/// Paths stay in the native app. Nothing from the manuscript or web view
/// can set an executable or trigger a check of an arbitrary path.
@MainActor
final class SettingsController: NSWindowController, NSWindowDelegate, NSTextFieldDelegate,
                                NSTableViewDataSource, NSTableViewDelegate {
    let texBinField = NSTextField()
    let pythonField = NSTextField()
    let rootField = NSTextField()
    #if INSITUTEX_OVERLEAF
    let projectsField = NSTextField()
    #endif
    let resetButton = NSButton(title: "Use Automatic Paths", target: nil, action: nil)
    let automaticUpdates = NSButton(checkboxWithTitle: "Check GitHub for In Situ TeX updates daily", target: nil, action: nil)
    let checkButton = NSButton(title: "Recheck", target: nil, action: nil)
    let installButton = NSButton(title: "Install Missing Packages…", target: nil, action: nil)
    private var installer: TeXPackageInstaller?
    private var reviewedPaths: ToolPaths?
    let cancelButton = NSButton(title: "Cancel", target: nil, action: nil)
    let applyButton = NSButton(title: "Apply", target: nil, action: nil)
    let statusLabel = NSTextField(wrappingLabelWithString: "")
    private(set) var checking = false
    private(set) var applying = false
    private var applied = false
    private var checkTask: Task<Void, Never>?
    private var browseButtons: [NSButton] = []
    private let table = NSTableView()
    private let spinner = NSProgressIndicator()
    private(set) var rows: [ToolCheck] = []
    private let listTitle = NSTextField(labelWithString: "Tools and packages")
    private let loadPackages: () async -> [String]
    private var packages: [String] = []
    private let apply: (ToolPaths, ResolvedTools) async throws -> Void
    private let cancelled: () -> Void

    init(paths: ToolPaths, problem: String?, loadPackages: @escaping () async -> [String],
         apply: @escaping (ToolPaths, ResolvedTools) async throws -> Void,
         cancelled: @escaping () -> Void) {
        self.apply = apply
        self.loadPackages = loadPackages
        self.cancelled = cancelled
        let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 740, height: 668),
                              styleMask: [.titled, .closable, .resizable], backing: .buffered, defer: false)
        super.init(window: window)
        window.title = "In Situ TeX Settings"
        window.delegate = self
        window.isReleasedWhenClosed = false
        window.tabbingMode = .disallowed
        window.contentMinSize = NSSize(width: 590, height: 460)
        layout(in: window.contentView!)
        setPaths(paths)
        check(.verify, problem: problem)
    }

    required init?(coder: NSCoder) { fatalError("Settings requires a tool configuration") }

    private var fields: [NSTextField] {
        #if INSITUTEX_OVERLEAF
        [texBinField, pythonField, rootField, projectsField]
        #else
        [texBinField, pythonField, rootField]
        #endif
    }
    private var paths: ToolPaths {
        ToolPaths(texBin: texBinField.stringValue, python: pythonField.stringValue, root: rootField.stringValue)
    }

    private func setPaths(_ paths: ToolPaths) {
        texBinField.stringValue = paths.texBin
        pythonField.stringValue = paths.python
        rootField.stringValue = paths.root
    }

    private func layout(in content: NSView) {
        let stack = NSStackView()
        stack.orientation = .vertical
        stack.alignment = .leading
        stack.spacing = 12
        stack.translatesAutoresizingMaskIntoConstraints = false
        content.addSubview(stack)
        NSLayoutConstraint.activate([
            stack.topAnchor.constraint(equalTo: content.topAnchor, constant: 18),
            stack.bottomAnchor.constraint(equalTo: content.bottomAnchor, constant: -18),
            stack.leadingAnchor.constraint(equalTo: content.leadingAnchor, constant: 22),
            stack.trailingAnchor.constraint(equalTo: content.trailingAnchor, constant: -22)
        ])
        func add(_ view: NSView) {
            stack.addArrangedSubview(view)
            view.widthAnchor.constraint(equalTo: stack.widthAnchor).isActive = true
        }
        func button(_ button: NSButton, _ action: Selector) {
            button.target = self
            button.action = action
            button.setContentHuggingPriority(.required, for: .horizontal)
        }
        let heading = NSTextField(labelWithString: "Typesetting tools")
        heading.font = .systemFont(ofSize: 18, weight: .semibold)
        button(resetButton, #selector(resetPaths))
        add(NSStackView(views: [heading, NSView(), resetButton]))
        let hint = NSTextField(wrappingLabelWithString:
            "Leave a field blank for automatic detection. Choose only trusted tools and source folders.")
        hint.textColor = .secondaryLabelColor
        hint.font = .systemFont(ofSize: 12)
        add(hint)
        let options = [
            ("TeX tools folder", "Choose the folder containing xelatex, kpsewhich and the other TeX programs."),
            ("Python executable", "Choose the Python executable with PyMuPDF installed."),
            ("In Situ TeX folder", "Choose the In Situ TeX source folder containing the editor and its built engines."),
            ("Overleaf Projects Folder", "Choose a parent folder for new projects. Each paper gets its own subfolder.")
        ]
        let grid = NSGridView()
        for (index, field) in fields.enumerated() {
            field.delegate = self
            field.usesSingleLineMode = true
            field.lineBreakMode = .byTruncatingMiddle
            field.placeholderString = "Automatic"
            let (name, description) = options[index]
            field.toolTip = description
            field.setAccessibilityLabel(name)
            field.setContentHuggingPriority(.defaultLow, for: .horizontal)
            field.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
            let browse = NSButton(title: "Choose…", target: self, action: #selector(choose(_:)))
            browse.tag = index
            browse.toolTip = description
            browse.setAccessibilityLabel("Choose " + name)
            browseButtons.append(browse)
            grid.addRow(with: [NSTextField(labelWithString: name), field, browse])
        }
        grid.column(at: 0).xPlacement = .trailing
        grid.column(at: 1).xPlacement = .fill
        grid.yPlacement = .center
        grid.rowSpacing = 8
        add(grid)
        #if INSITUTEX_OVERLEAF
        projectsField.stringValue = OverleafFolders.preference
        projectsField.placeholderString = OverleafFolders.defaultParent
        let projectsHint = NSTextField(wrappingLabelWithString:
            "This folder applies to new projects. For an existing paper, use Overleaf → Change Project Folder.")
        projectsHint.font = .systemFont(ofSize: 12)
        projectsHint.textColor = .secondaryLabelColor
        add(projectsHint)
        #endif

        listTitle.font = .boldSystemFont(ofSize: 13)
        spinner.style = .spinning
        spinner.controlSize = .small
        spinner.isDisplayedWhenStopped = false
        button(checkButton, #selector(recheck))
        add(NSStackView(views: [listTitle, NSView(), spinner, checkButton]))
        let scroll = NSScrollView()
        scroll.hasVerticalScroller = true
        scroll.borderType = .bezelBorder
        let name = NSTableColumn(identifier: .init("tool"))
        name.width = 210
        name.resizingMask = []
        table.addTableColumn(name)
        table.addTableColumn(NSTableColumn(identifier: .init("detail")))
        table.headerView = nil
        table.style = .fullWidth
        table.rowHeight = 21
        table.usesAlternatingRowBackgroundColors = true
        table.columnAutoresizingStyle = .lastColumnOnlyAutoresizingStyle
        table.allowsColumnReordering = false
        table.delegate = self
        table.dataSource = self
        scroll.documentView = table
        scroll.setContentHuggingPriority(.defaultLow, for: .vertical)
        scroll.heightAnchor.constraint(greaterThanOrEqualToConstant: 80).isActive = true
        add(scroll)

        #if INSITUTEX_BUNDLED || INSITUTEX_SMOKE
        automaticUpdates.state = UpdatePreferences().automatic ? .on : .off
        automaticUpdates.toolTip = "Only check for new releases. You choose whether to download and install an update."
        add(automaticUpdates)
        #endif

        statusLabel.font = .systemFont(ofSize: 12)
        statusLabel.maximumNumberOfLines = 3
        statusLabel.lineBreakMode = .byTruncatingTail
        statusLabel.heightAnchor.constraint(greaterThanOrEqualToConstant: 30).isActive = true
        add(statusLabel)
        button(installButton, #selector(installPackages))
        installButton.isHidden = true
        installButton.toolTip = "Look up missing files online and review the TeX Live packages before installing."
        button(cancelButton, #selector(cancelSettings))
        button(applyButton, #selector(applySettings))
        applyButton.keyEquivalent = "\r"
        cancelButton.keyEquivalent = "\u{1b}"
        add(NSStackView(views: [installButton, NSView(), cancelButton, applyButton]))
    }

    func numberOfRows(in tableView: NSTableView) -> Int { rows.count }

    func tableView(_ tableView: NSTableView, viewFor column: NSTableColumn?, row: Int) -> NSView? {
        let item = rows[row]
        let state = item.ok ? "Available" : item.required || item.missingTeXFile ? "Missing" : "Optional"
        let tip = "\(item.name) • \(state)\n\(item.detail)"
        if column?.identifier.rawValue == "tool" {
            let symbol = item.ok ? "checkmark.circle.fill" :
                item.required ? "exclamationmark.circle.fill" : "exclamationmark.triangle.fill"
            let icon = NSImageView()
            icon.setContentCompressionResistancePriority(.required, for: .horizontal)
            icon.image = NSImage(systemSymbolName: symbol, accessibilityDescription: state)
            icon.contentTintColor = item.ok ? .systemGreen : item.required ? .systemRed : .systemOrange
            let name = NSTextField(labelWithString: item.name)
            name.lineBreakMode = .byTruncatingMiddle
            name.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
            name.font = .systemFont(ofSize: 12, weight: .medium)
            let cell = NSStackView(views: [icon, name])
            if ResolvedTools.standardPackages.contains(item.name) {
                let note = NSTextField(labelWithString: "Always checked")
                note.font = .systemFont(ofSize: 10)
                note.textColor = .secondaryLabelColor
                cell.addArrangedSubview(note)
            }
            cell.addArrangedSubview(NSView())
            cell.spacing = 6
            cell.toolTip = tip
            return cell
        }
        let detail = NSTextField(labelWithString: item.detail)
        detail.font = .systemFont(ofSize: 12)
        detail.textColor = item.ok ? .secondaryLabelColor : .labelColor
        detail.lineBreakMode = .byTruncatingMiddle
        detail.toolTip = tip
        return detail
    }

    @objc private func choose(_ sender: NSButton) {
        guard let window, window.attachedSheet == nil, !applying else { return }
        let field = fields[sender.tag]
        let panel = NSOpenPanel()
        panel.message = field.toolTip
        panel.prompt = "Choose"
        panel.canChooseFiles = field === pythonField
        panel.canChooseDirectories = !panel.canChooseFiles
        #if INSITUTEX_OVERLEAF
        panel.canCreateDirectories = field === projectsField
        #endif
        panel.showsHiddenFiles = panel.canChooseFiles
        panel.resolvesAliases = false
        let current = field.stringValue.isEmpty ? field.placeholderString ?? "" : field.stringValue
        let path = (current as NSString).expandingTildeInPath
        if path.hasPrefix("/") {
            let url = URL(fileURLWithPath: path)
            panel.directoryURL = panel.canChooseFiles ? url.deletingLastPathComponent() : url
        }
        panel.beginSheetModal(for: window) { [weak self] response in
            guard response == .OK, let url = panel.url else { return }
            field.stringValue = url.path
            self?.check(.preview)
        }
    }

    @objc private func resetPaths() {
        window?.makeFirstResponder(nil)
        setPaths(ToolPaths())
        check(.verify)
    }

    @objc private func recheck() { check(.verify) }
    @objc private func applySettings() { check(.apply) }
    @objc private func cancelSettings() { if !applying { close() } }

    func windowShouldClose(_ sender: NSWindow) -> Bool { !applying && sender.attachedSheet == nil }
    func windowWillClose(_ notification: Notification) {
        checkTask?.cancel()
        if !applied { cancelled() }
    }

    func controlTextDidChange(_ obj: Notification) { check(.preview) }

    private func message(_ text: String, error: Bool = false) {
        statusLabel.stringValue = text
        statusLabel.toolTip = text
        statusLabel.textColor = error ? .systemRed : .secondaryLabelColor
    }

    private func setBusy(checking: Bool, applying: Bool, valid: Bool = false) {
        self.checking = checking
        self.applying = applying
        if checking || applying { spinner.startAnimation(nil) } else { spinner.stopAnimation(nil) }
        fields.forEach { $0.isEnabled = !applying }
        browseButtons.forEach { $0.isEnabled = !applying }
        resetButton.isEnabled = !applying
        automaticUpdates.isEnabled = !applying
        cancelButton.isEnabled = !applying
        installButton.isEnabled = !applying && !checking && installer?.available == true
        checkButton.isEnabled = !applying && !checking
        applyButton.isEnabled = !applying && !checking && valid
        window?.standardWindowButton(.closeButton)?.isEnabled = !applying
    }

    // This sheet belongs to the native app. No script message or page key
    // binding can approve an install, set a repository or provide arguments.
    private func review(_ plan: TeXPackagePlan, in window: NSWindow) async -> [String] {
        let alert = NSAlert()
        alert.messageText = "Install TeX Live packages?"
        var detail = "TeX Live \(plan.year) will install the selected packages and their dependencies for your account. Other TeX apps can use them too.\n\n\(plan.tree)"
        if plan.expiredKey {
            alert.alertStyle = .warning
            detail += "\n\nThe archived catalog has a valid signature, but the signing key has expired. Cancel if you prefer to update TeX Live first."
        }
        if !plan.unresolved.isEmpty {
            let skipped = plan.unresolved.count == 1 ? plan.unresolved[0] : "\(plan.unresolved.count) files"
            detail += "\n\nTeX Live found no unique match for " + skipped + ". These entries will stay marked as missing."
        }
        alert.informativeText = detail
        let names = plan.providers.keys.sorted()
        let height = CGFloat(names.count) * 26
        let list = NSView(frame: NSRect(x: 0, y: 0, width: 376, height: height))
        var boxes = [NSButton]()
        for (index, name) in names.enumerated() {
            let label = name + "   •   " + (plan.providers[name] ?? []).joined(separator: ", ")
            let box = NSButton(checkboxWithTitle: label, target: nil, action: nil)
            box.toolTip = label
            box.state = .on
            box.frame = NSRect(x: 4, y: height - CGFloat(index + 1) * 26, width: 354, height: 24)
            box.cell?.lineBreakMode = .byTruncatingTail
            list.addSubview(box)
            boxes.append(box)
        }
        let view = NSScrollView(frame: NSRect(x: 0, y: 0, width: 376, height: min(182, height)))
        view.hasVerticalScroller = height > 182
        view.documentView = list
        view.contentView.scroll(to: NSPoint(x: 0, y: max(0, height - 182)))
        alert.accessoryView = view
        alert.addButton(withTitle: "Install").keyEquivalent = ""
        alert.addButton(withTitle: "Cancel").keyEquivalent = "\u{1b}"
        guard await alert.beginSheetModal(for: window) == .alertFirstButtonReturn else { return [] }
        return zip(names, boxes).compactMap { $1.state == .on ? $0 : nil }
    }

    @objc private func installPackages() {
        guard let window, window.attachedSheet == nil, !applying, !checking,
              let installer, installer.available, reviewedPaths == paths else { return }
        setBusy(checking: true, applying: false)
        message("Looking up missing files in the TeX Live catalog…")
        checkTask = Task { [self] in
            do {
                let plan = try await Task.detached { try installer.prepare() }.value
                guard !Task.isCancelled, reviewedPaths == paths else { return }
                guard !plan.providers.isEmpty else {
                    throw LaunchError("TeX Live found no unique package for " + plan.unresolved.joined(separator: ", ") +
                                      ". Check the spelling or ask the author for the missing files.")
                }
                setBusy(checking: false, applying: true)
                spinner.stopAnimation(nil)
                message("Review the package names and destination before installing.")
                let choices = await review(plan, in: window)
                guard !choices.isEmpty else {
                    message("No packages were installed.")
                    setBusy(checking: false, applying: false, valid: installer.tools.issues.isEmpty)
                    return
                }
                spinner.startAnimation(nil)
                message("Installing " + choices.joined(separator: ", ") + " for your account…")
                let expected = choices.flatMap { plan.providers[$0] ?? [] }
                var failure: String?
                do {
                    try await Task.detached { try installer.install(choices, from: plan) }.value
                } catch { failure = error.localizedDescription }
                // A partial install can change what's available even on failure.
                // Always ask the same XeLaTeX installation what it can see.
                setBusy(checking: false, applying: false)
                check(.verify, problem: failure, installed: expected)
            } catch {
                guard !Task.isCancelled else { return }
                message(error.localizedDescription, error: true)
                setBusy(checking: false, applying: false, valid: installer.tools.issues.isEmpty)
            }
        }
    }

    private enum Mode { case preview, verify, apply }

    private func check(_ mode: Mode, problem: String? = nil, installed: [String] = []) {
        guard !applying else { return }
        checkTask?.cancel()
        installer = nil
        reviewedPaths = nil
        installButton.isHidden = true
        let input = paths
        let previous = packages
        let readPackages = loadPackages
        setBusy(checking: true, applying: mode == .apply)
        message("Checking tool locations…")
        checkTask = Task { [weak self] in
            // Never execute a program while the user is typing its path.
            if mode == .preview {
                do { try await Task.sleep(nanoseconds: 200_000_000) } catch { return }
            }
            // An open Settings window can outlive a document or a failed build.
            // Verify the original selection immediately after an installation.
            let names = mode == .preview || !installed.isEmpty ? previous : await readPackages()
            guard !Task.isCancelled else { return }
            let tools = await Task.detached(priority: .userInitiated) {
                let result = input.resolve()
                return mode == .preview ? result : result.checked(packages: names)
            }.value
            guard let self, !Task.isCancelled, input == self.paths else { return }
            for (field, path) in zip(self.fields, [tools.texBin, tools.python, tools.root]) {
                field.placeholderString = path.isEmpty ? "Automatic" : path
            }
            self.packages = names
            self.listTitle.stringValue = names.isEmpty ? "Tools and LaTeX packages" : "Tools, standard packages and document files"
            self.table.setAccessibilityLabel(self.listTitle.stringValue)
            self.rows = tools.rows.sorted { !$0.ok && $1.ok }
            self.table.reloadData()
            if !self.rows.isEmpty { self.table.scrollRowToVisible(0) }
            let missing = tools.rows.filter(\.missingTeXFile).map(\.name)
            if !missing.isEmpty {
                self.installer = TeXPackageInstaller(tools: tools)
                self.reviewedPaths = input
                self.installButton.isHidden = false
            }
            if let failure = tools.issues.first {
                self.message(failure, error: true)
                self.setBusy(checking: false, applying: false)
                return
            }
            if mode != .apply {
                if let problem { self.message(problem, error: true) }
                else if mode == .preview { self.message("Recheck or Apply to test the selected tools and packages.") }
                else if !installed.isEmpty {
                    if let file = missing.first(where: installed.contains) {
                        self.message("TeX still cannot find \(file). Check whether this package needs a system installation in TeX Live Utility.", error: true)
                    } else {
                        self.message(missing.isEmpty ? "The selected packages are ready. Click Apply to typeset again." :
                                     "The selected packages are ready. Some files are still missing. Check the list above.")
                    }
                } else if !missing.isEmpty {
                    if self.installer?.available == true {
                        self.message("TeX cannot find \(missing.count == 1 ? "one file" : "\(missing.count) files"). Choose Install Missing Packages to review available downloads.")
                    } else {
                        self.message("The selected TeX folder has no tlmgr. Choose a TeX Live installation or install the missing files separately.", error: true)
                    }
                } else if tools.rows.contains(where: { !$0.ok }) {
                    self.message("Required tools are ready. Some optional features are unavailable.")
                } else { self.message("All checks passed. Apply to use these paths in the local editor.") }
                self.setBusy(checking: false, applying: false, valid: true)
                return
            }
            self.setBusy(checking: false, applying: true)
            self.message("Applying changes to the local editor…")
            do {
                #if INSITUTEX_OVERLEAF
                let folder = try OverleafFolders.validate(self.projectsField.stringValue)
                #endif
                try await self.apply(input, tools)
                #if INSITUTEX_BUNDLED || INSITUTEX_SMOKE
                UpdatePreferences().automatic = self.automaticUpdates.state == .on
                #if INSITUTEX_BUNDLED
                (NSApp.delegate as? Editor)?.updates.schedule()
                #endif
                #endif
                #if INSITUTEX_OVERLEAF
                OverleafFolders.preference = folder
                #endif
                self.applied = true
                self.setBusy(checking: false, applying: false)
                self.close()
            } catch {
                self.message(error.localizedDescription, error: true)
                self.setBusy(checking: false, applying: false, valid: true)
            }
        }
    }
}
