import AppKit

struct UpdatePreferences {
    let defaults: UserDefaults
    init(_ defaults: UserDefaults = .standard) { self.defaults = defaults }

    var automatic: Bool {
        get { defaults.object(forKey: "automaticAppUpdates") as? Bool ?? true }
        nonmutating set { defaults.set(newValue, forKey: "automaticAppUpdates") }
    }

    var skipped: String? {
        get { defaults.string(forKey: "skippedAppUpdate") }
        nonmutating set { defaults.set(newValue, forKey: "skippedAppUpdate") }
    }

    func delay(at now: Date) -> TimeInterval {
        guard let last = defaults.object(forKey: "lastAppUpdateCheck") as? Date,
              last <= now else { return 0 }
        return max(0, 86400 - now.timeIntervalSince(last))
    }

    func record(_ now: Date = Date()) {
        defaults.set(now, forKey: "lastAppUpdateCheck")
    }
}

@MainActor
final class AppUpdates: NSObject {
    private unowned let editor: Editor
    private let preferences = UpdatePreferences()
    private let version = Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? ""
    private let preview = Bundle.main.object(forInfoDictionaryKey: "InSituTeXSourceURL") != nil
    private var timer: Timer?
    private var checking = false
    private var offer: AppRelease?
    private var pending: UpdateInstaller.Pending?
    private var closing = false

    #if INSITUTEX_SMOKE
    // Synthetic responses only. The smoke app never contacts GitHub.
    var testFeed: () async throws -> AppRelease? = { nil }
    var testDownload: () async throws -> UpdateInstaller.Pending = { throw UpdateInstaller.Failure.unavailable }
    #endif

    init(_ editor: Editor) { self.editor = editor }

    var menuTitle: String {
        if let pending { return "Manage Update to \(pending.release.version)…" }
        return checking ? "Checking for Updates…" : "Check for Updates…"
    }

    private var available: Bool {
        !closing && editor.ready && !editor.dialog && editor.settings == nil &&
            editor.window.attachedSheet == nil && NSApp.modalWindow == nil && !editor.overleaf.busy
    }

    var canCheck: Bool { !checking && available }

    func schedule() {
        timer?.invalidate()
        timer = nil
        guard preferences.automatic, pending == nil, !closing else {
            offer = nil
            return
        }
        guard NSApp.isActive else { return }
        // A single wakeup survives long editing sessions and sleep. If the
        // window is hidden or a sheet is open, defer presenting the offer.
        let delay = offer == nil ? preferences.delay(at: Date()) : 0
        timer = Timer.scheduledTimer(timeInterval: max(delay, 10), target: self,
                                     selector: #selector(tick), userInfo: nil, repeats: false)
        timer?.tolerance = min(120, max(1, delay / 20))
    }

    @objc private func tick() {
        guard preferences.automatic, !closing else { return }
        guard canCheck, editor.window.isKeyWindow, NSApp.isActive,
              offer != nil || preferences.delay(at: Date()) == 0 else { return schedule() }
        check(manual: false)
    }

    private func lookup() async throws -> AppRelease? {
        preferences.record()
        #if INSITUTEX_SMOKE
        return try await testFeed()
        #else
        return try await UpdateFeed.check(current: version, preview: preview)
        #endif
    }

    func check(manual: Bool) {
        guard canCheck, manual || preferences.automatic else { return }
        checking = true
        timer?.invalidate()
        Task {
            defer {
                checking = false
                schedule()
            }
            if let pending {
                await manage(pending)
                return
            }
            do {
                let release: AppRelease?
                if !manual, let offer {
                    release = offer
                } else {
                    offer = nil
                    if manual {
                        release = try await progress("Checking for updates…",
                            "Looking for a newer release on GitHub.") { try await self.lookup() }
                    } else {
                        release = try await lookup()
                    }
                }
                guard !closing, manual || preferences.automatic else { return }
                guard let release else {
                    if manual && available {
                        await message("You’re up to date", "In Situ TeX \(version) is installed. There’s no newer release on GitHub.")
                    }
                    return
                }
                guard manual || preferences.skipped != release.version else { return }
                guard available, manual || (editor.window.isKeyWindow && NSApp.isActive) else {
                    offer = release
                    return
                }
                offer = nil
                await present(release)
            } catch is CancellationError {
                return
            } catch {
                if manual && available {
                    await message("Couldn’t check for updates", "Check your internet connection and try again later.", link: URL(string: "https://github.com/tmartine68/InSituTeX/releases"))
                }
            }
        }
    }

    private func message(_ title: String, _ detail: String, link: URL? = nil) async {
        let panel = NSAlert()
        panel.messageText = title
        panel.informativeText = detail
        panel.addButton(withTitle: "OK")
        if link != nil { panel.addButton(withTitle: "View on GitHub") }
        if await panel.beginSheetModal(for: editor.window) == .alertSecondButtonReturn, let link {
            NSWorkspace.shared.open(link)
        }
    }

    private func present(_ release: AppRelease) async {
        let panel = NSAlert()
        panel.messageText = "In Situ TeX \(release.version) is available"
        let size = ByteCountFormatter.string(fromByteCount: release.size, countStyle: .file)
        let current = version == release.version ? "You have a preview of this release." : "You have version \(version)."
        panel.informativeText = "\(current) Download the update from GitHub (\(size)) and install it when you quit? You can keep working until then."
        panel.addButton(withTitle: "Download Update").keyEquivalent = ""
        panel.addButton(withTitle: "Remind Me Later").keyEquivalent = "\u{1b}"
        panel.addButton(withTitle: "Skip This Version")
        let notes = NSButton(title: "View Release Notes ↗", target: self, action: #selector(showNotes(_:)))
        notes.identifier = NSUserInterfaceItemIdentifier(release.version)
        notes.sizeToFit()
        panel.accessoryView = notes
        switch await panel.beginSheetModal(for: editor.window) {
        case .alertFirstButtonReturn:
            preferences.skipped = nil
            await download(release)
        case .alertThirdButtonReturn: preferences.skipped = release.version
        default:
            if preferences.skipped == release.version { preferences.skipped = nil }
        }
    }

    @objc private func showNotes(_ button: NSButton) {
        guard let version = button.identifier?.rawValue, UpdateFeed.isNewer(version, than: self.version) || (preview && version == self.version),
              let url = URL(string: "https://github.com/tmartine68/InSituTeX/releases/tag/v" + version) else { return }
        NSWorkspace.shared.open(url)
    }

    private func progress<T>(_ title: String, _ detail: String,
                             discarded: (T) -> Void = { _ in },
                             action: @escaping @MainActor () async throws -> T) async throws -> T {
        let panel = NSAlert()
        panel.messageText = title
        panel.informativeText = detail
        let bar = NSProgressIndicator(frame: NSRect(x: 0, y: 0, width: 304, height: 14))
        bar.style = .bar
        bar.isIndeterminate = true
        bar.startAnimation(nil)
        panel.accessoryView = bar
        panel.addButton(withTitle: "Cancel").keyEquivalent = "\u{1b}"
        let work = Task {
            defer {
                if panel.window.sheetParent === editor.window {
                    editor.window.endSheet(panel.window, returnCode: .stop)
                }
            }
            return try await action()
        }
        let result = await panel.beginSheetModal(for: editor.window)
        if result != .stop || closing {
            work.cancel()
            if case .success(let value) = await work.result { discarded(value) }
            throw CancellationError()
        }
        return try await work.value
    }

    private func download(_ release: AppRelease) async {
        do {
            let update: UpdateInstaller.Pending = try await progress("Downloading In Situ TeX \(release.version)…",
                "In Situ TeX will check the download and verify the developer’s signature and Apple notarization.",
                discarded: { $0.cancel() }) {
                #if INSITUTEX_SMOKE
                return try await self.testDownload()
                #else
                let installer = try UpdateInstaller.running()
                let support = try FileManager.default.url(for: .applicationSupportDirectory, in: .userDomainMask,
                                                           appropriateFor: nil, create: true)
                return try await installer.prepare(release, backups: support.appendingPathComponent("In Situ TeX/Previous Versions"))
                #endif
            }
            pending = update
            await manage(update)
        } catch is CancellationError {
            return
        } catch {
            guard !closing else { return }
            let detail: String
            switch error {
            case UpdateInstaller.Failure.incompatible:
                detail = "This release requires a different version of macOS."
            case UpdateInstaller.Failure.untrusted, UpdateInstaller.Failure.changed:
                detail = "The copy of In Situ TeX or the download didn’t pass verification."
            case UpdateInstaller.Failure.unavailable:
                detail = "Make sure the signed app is in a writable folder on your Mac. You can also install the disk image from GitHub manually."
            default:
                detail = "The download could not be completed or verified. Check your connection and available space, then try again."
            }
            await message("Update unavailable", detail + " Your app is unchanged.", link: release.page)
        }
    }

    private func manage(_ update: UpdateInstaller.Pending) async {
        let panel = NSAlert()
        panel.messageText = "In Situ TeX \(update.release.version) is ready"
        panel.informativeText = "The update will install when you quit. Reopen In Situ TeX to use it. A backup will stay in Library → Application Support → In Situ TeX → Previous Versions."
        panel.addButton(withTitle: "Keep Working")
        panel.addButton(withTitle: "Quit and Install")
        panel.addButton(withTitle: "Cancel Update")
        switch await panel.beginSheetModal(for: editor.window) {
        case .alertSecondButtonReturn: NSApp.terminate(nil)
        case .alertThirdButtonReturn:
            update.cancel()
            pending = nil
        default: break
        }
    }

    func willTerminate() {
        closing = true
        timer?.invalidate()
        guard let pending else { return }
        do {
            let others = NSRunningApplication.runningApplications(withBundleIdentifier: Bundle.main.bundleIdentifier ?? "")
            guard !others.contains(where: { $0.processIdentifier != getpid() }) else {
                throw UpdateInstaller.Failure.unavailable
            }
            try pending.install()
        } catch {
            pending.cancel()
            let alert = NSAlert()
            alert.messageText = "Couldn’t install In Situ TeX \(pending.release.version)"
            alert.informativeText = "The current app is unchanged. Close other copies and try Check for Updates again, or install the release from GitHub."
            alert.runModal()
        }
    }
}
