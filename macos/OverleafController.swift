import AppKit
import WebKit

private typealias Fields = [String: Any]

private struct ExchangeProblem: LocalizedError {
    let code: String
    let detail: String?
    let retryAfter: TimeInterval?
    init(_ code: String, _ detail: String? = nil, retryAfter: TimeInterval? = nil) {
        self.code = code
        self.detail = detail
        self.retryAfter = retryAfter
    }

    var errorDescription: String? {
        switch code {
        case "auth": return "The token was refused. Replace it in the Overleaf menu, then resume sync."
        case "readOnly": return "This project is read-only. Check your editing permission before resuming."
        case "missingGit": return "Overleaf sync requires Git from Apple’s Command Line Tools or Xcode. Install the tools with xcode-select --install in Terminal. Local editing and saving remain available."
        case "customTools": return "Overleaf projects require the built-in editor and Python. Clear the In Situ TeX folder and Python path in Settings, then quit and reopen the app."
        case "offline": return "Overleaf is unreachable. Changes stay on this Mac. Use Sync Now to retry."
        case "rateLimited": return "Sync is temporarily limited. Check the Overleaf menu for the next available time."
        case "server": return "The service is temporarily unavailable. Changes stay on this Mac."
        case "invalidHost": return "Use the HTTPS Git address from this project’s Overleaf integration panel."
        case "pilotProject": return "This pilot is reserved for one disposable project. Use its original Git address."
        case "pilotSeed": return "The project must contain exactly the two original test files. Check the uploaded ZIP before trying again."
        case "openAuth": return "Overleaf refused this token. Choose Open from Overleaf again to enter a new Git token."
        case "openAccess": return "Overleaf denied this download. Check the project address and whether you have Git access to this project."
        case "mainFile": return "The main LaTeX file is missing. Check for a rename or deletion."
        case "trust": return "The files changed during review. Review the new version before opening it."
        case "unsupported": return detail ?? "Check the branch, file paths and UTF-8 source before syncing."
        case "history": return "The shared project history changed. Review both copies before continuing."
        case "encoding": return "This project contains a source file that isn’t UTF-8. No files were converted."
        case "paused": return "Resume sync in the Overleaf menu first."
        case "busy": return "Another exchange is running. Wait for it to finish."
        case "draft": return "Apply or discard your source draft first. It is saved separately on this Mac."
        case "stale": return "The project changed during sync. Your edits are saved locally. Choose Sync Now to retry."
        case "review": return "Use Review Changes in the Overleaf menu to resolve the remaining differences."
        case "editing": return "Finish the current edit or dialog, then try again."
        case "external": return "Files changed outside In Situ TeX. Choose Overleaf → Review Folder Changes before saving or syncing."
        case "folder": return "Check the project folder and its permissions. Use Overleaf → Change Project Folder to select a writable location."
        case "volume": return "This disk can’t safely replace project files. Choose a folder on an APFS disk. Your saved project is still available in File → Saved Overleaf Projects."
        case "recovery": return "Couldn’t save the recovery ZIP. Choose a location outside the project folder. Both versions are still available."
        case "save": return "Couldn’t finish the local save. Check the editor message before leaving this project."
        case "reload": return "Reopen the saved project to load the latest files before continuing to edit."
        case "demo": return "Choose one of the sample projects for this offline demonstration."
        default: return "Couldn’t verify the exchange. Check the local copy and try Sync Now again."
        }
    }
}

// This controller is the only owner of sync operations. Page scripts know
// only the pinned local editor, its revision and the accepted render subset.
@MainActor
final class OverleafController {
    private unowned let editor: Editor
    #if INSITUTEX_OVERLEAF || INSITUTEX_OVERLEAF_PILOT
    #if INSITUTEX_OVERLEAF
    static let mode = "Overleaf"
    #else
    static let mode = "Manual pilot"
    #endif
    private static let live = true
    private let simulated = false
    #else
    static let mode = "Offline demo"
    private static let live = false
    // Never ask for real credentials in the demo. The scripted Mac check
    // can exercise the complete credential flow with a memory-only keychain.
    #if INSITUTEX_SMOKE
    private let simulated = !CommandLine.arguments.contains("--test-overleaf")
    #else
    private let simulated = true
    #endif
    #endif
    #if INSITUTEX_OVERLEAF_PILOT
    private static let supportsScheduling = false
    #else
    private static let supportsScheduling = true
    #endif
    lazy var panels = OverleafPanels(simulated: simulated)
    private let schedule: OverleafSchedule
    private lazy var timer = OverleafTimer(window: editor.window, schedule: schedule) { [weak self] in
        self?.checkWhenDue()
    }
    private var closed = false
    private var backgroundCheck: Task<Void, Never>?
    private var needsAttention = false
    private var status: Fields = [:]
    private var generation = 0
    private var locallyPending = false
    private var activity = ""
    private var problem: String?
    private var folderNotice: String?
    #if INSITUTEX_OVERLEAF
    private var folderPath: String?
    private var folderWatch: FolderWatch?
    private var folderCheck: Task<Void, Never>?
    private var lastReview: String?
    #if INSITUTEX_SMOKE
    var testChooseFolder: (() -> String?)?
    var testReveal: ((URL) -> Void)?
    var testRecoveryURL: URL?
    #endif
    #endif
    #if INSITUTEX_SMOKE
    var testError: String?
    var testBeforeReply: (() async throws -> Void)?
    var testChapter: ((String) -> String)?
    var testBackgroundRequests = 0
    var testFocus: Bool? {
        get { timer.testVisible }
        set { timer.testVisible = newValue; timer.arm() }
    }
    var testSchedulingState: String {
        "Visible \(timer.visible), active \(NSApp.isActive), key \(editor.window.isKeyWindow), " +
        "allowed \(mayCheck), firings \(timer.firings), \(nextCheck)"
    }
    private let testClock = DemoClock()
    private final class DemoClock {
        var frozen: TimeInterval?
        var now: TimeInterval { frozen ?? Date().timeIntervalSince1970 }
    }

    // The smoke test lets the first Mac timer really fire. After that it
    // advances the same policy through hours of simulated editor activity.
    func advanceForTest(_ seconds: TimeInterval, active: Bool = true) {
        testClock.frozen = testClock.now + seconds
        timer.useTestClock = true
        timer.arm()
        if active { timer.activity() }
        checkWhenDue()
    }
    #endif
    private var leaving = false
    private(set) var locked = false
    var busy: Bool { leaving || !activity.isEmpty }
    // Closing during a scheduled send waits for its receipt in prepareLeave.
    // Manual sends in the live client keep the window until they finish.
    var fetching: Bool { (!Self.live || backgroundCheck != nil) && !leaving && activity == "fetch" }
    private var canOpen: Bool { !busy || (!Self.live && fetching) }
    private var id: String? { editor.project?.id }
    private var url: String? { status["destination"] as? String }
    private var connected: Bool { status["connected"] as? Bool == true }
    private var paused: Bool { status["paused"] as? Bool == true }
    private var review: Bool { status["reviewID"] is String }
    private var incoming: Bool { !(status["changes"] as? [String] ?? []).isEmpty }
    private var automatic: Bool { Self.supportsScheduling && connected && status["automatic"] as? Bool == true }
    private var interval: Int { status["intervalMinutes"] as? Int ?? 10 }
    private var pending: Bool {
        if generation > (status["generation"] as? Int ?? 0), !review, !(status["ticket"] is String) {
            return locallyPending
        }
        return status["pending"] as? Bool == true
    }

    init(_ editor: Editor) {
        self.editor = editor
        #if INSITUTEX_SMOKE
        let clock = testClock
        schedule = OverleafSchedule(now: { clock.now }, jitter: { 0 })
        #else
        schedule = .shared
        #endif
    }

    func shutdown() {
        closed = true
        #if INSITUTEX_OVERLEAF
        stopFolderWatch()
        #endif
        timer.stop()
    }

    func reset() {
        timer.stop()
        #if INSITUTEX_OVERLEAF
        stopFolderWatch()
        #endif
        closed = false
        needsAttention = false
        activity = ""
        problem = nil
        status = [:]
        generation = 0
        locallyPending = false
        leaving = false
        locked = false
        display()
    }

    private var lastSync: String {
        guard let timestamp = status["lastSuccess"] as? TimeInterval else { return "" }
        let date = Date(timeIntervalSince1970: timestamp)
        return "Synced at " + DateFormatter.localizedString(from: date,
            dateStyle: Calendar.current.isDateInToday(date) ? .none : .short, timeStyle: .short)
    }

    private var offline: Bool { !schedule.isOnline || (automatic && !timer.networkAvailable) }

    private var summary: String {
        if activity == "open" { return "Opening project…" }
        if let folderNotice { return folderNotice }
        if !connected { return url == nil ? "Saved locally" : "Disconnected · Saved locally" }
        if activity == "fetch" || activity == "sync" { return "Syncing…" }
        if offline { return pending ? "Offline · Local changes saved" : "Offline" }
        if let until = schedule.retryUntil(window: timer.id) { return "Retry after " + when(until) }
        if let problem { return problem }
        if paused { return pending ? "Paused · Changes waiting to send" : "Paused" }
        if review { return status["ready"] as? Bool == true ? "Review saved · Sync Now" : "Review needed · Review Changes…" }
        if incoming { return "Update waiting · Sync Now" }
        if needsAttention { return "Sync Now to continue" }
        if status["ticket"] is String { return "Confirmation pending · Sync Now" }
        if pending { return "Changes waiting to send" }
        return lastSync
    }

    private func when(_ timestamp: TimeInterval) -> String {
        let date = Date(timeIntervalSince1970: timestamp)
        return DateFormatter.localizedString(from: date,
            dateStyle: Calendar.current.isDateInToday(date) ? .none : .short, timeStyle: .medium)
    }

    private var nextCheck: String {
        if !connected || !automatic { return "Automatic Sync Off" }
        if paused { return "Automatic Sync Paused" }
        if folderNotice != nil { return "Waiting for project folder review" }
        if offline { return "Waiting to reconnect" }
        if review || incoming { return "Waiting for review" }
        if needsAttention { return "Automatic sync needs attention · Sync Now" }
        if busy { return "Automatic sync every \(interval) minutes" }
        guard let next = schedule.nextCheck(window: timer.id) else { return "Waiting for activity" }
        return next <= schedule.time ? "Waiting for a break in editing" : "Next check at " + when(next)
    }

    private func display() {
        #if INSITUTEX_BUNDLED
        if editor.project == nil { editor.window.subtitle = ""; return }
        #endif
        if editor.project?.linked == true {
            let cadence = schedule.automaticEnabled(window: timer.id) ? " · Auto every \(interval) min" : ""
            editor.window.subtitle = modeLabel + " · " + summary + cadence
        } else {
            editor.window.subtitle = Self.live ? Self.mode : ""
        }
    }

    private var modeLabel: String {
        #if INSITUTEX_OVERLEAF
        guard let id, let url else { return Self.mode }
        let label = panels.name(id) ?? Self.mode
        let branch = status["branch"] as? String ?? ""
        return "\(label) · …\(url.suffix(8))" + (["main", "master"].contains(branch) ? " · " + branch : "")
        #else
        guard Self.live, let branch = status["branch"] as? String,
              ["main", "master"].contains(branch) else { return Self.mode }
        return Self.mode + " · " + branch
        #endif
    }

    private var projectNotice: String {
        guard Self.live, let url else { return "" }
        return modeLabel + "\n" + url
    }

    func saved(generation: Int, pending: Bool) {
        self.generation = generation
        locallyPending = pending
        display()
    }

    func validate(_ item: NSMenuItem, _ command: String) -> Bool {
        guard Self.allowed(command) else { return false }
        if command == "next" {
            item.title = nextCheck
            return false
        }
        if command.hasPrefix("interval.") {
            item.state = command == "interval.\(automatic ? interval : 0)" ? .on : .off
            return connected && !busy
        }
        if command == "connection" {
            item.title = schedule.isOnline ? "Simulate Going Offline" : "Simulate Reconnecting"
            // The simulated network is shared. Reconnection must also be
            // available after leaving or disconnecting the last project.
            return !busy && (connected || !schedule.isOnline)
        }
        if command == "status" {
            if connected {
                item.title = modeLabel + " · " + (summary == lastSync ? summary : summary + " · " + lastSync)
            } else {
                item.title = url == nil ? Self.mode : modeLabel + " · Disconnected"
            }
            return false
        }
        if command == "open" || command == "projects" { return canOpen }
        if ["reveal", "relocate", "folderReview"].contains(command) {
            return editor.project?.linked == true && !busy
        }
        if command == "return" { return id != nil && (!busy || fetching) }
        if command == "pause" { item.title = connected && paused ? "Resume Sync" : "Pause Sync" }
        if command == "forget" { return !simulated && url != nil && !busy }
        if command == "replace" { return !simulated && connected && !busy }
        guard connected, !busy else { return false }
        if command == "review" { return review }
        if command == "sync" {
            return folderNotice == nil && !paused && !schedule.isSleeping && schedule.isOnline && schedule.retryUntil(window: timer.id) == nil
        }
        return true
    }

    private func request(_ op: String, _ fields: Fields = [:], for projectID: String? = nil) async throws -> Fields {
        guard !closed, let tools = editor.activeTools, let web = editor.web, web.url == editorURL else {
            throw ExchangeProblem("failed")
        }
        #if INSITUTEX_BUNDLED && INSITUTEX_OVERLEAF
        guard tools.usesBundledEditor else { throw ExchangeProblem("customTools") }
        #endif
        var message = fields
        message["op"] = op
        message["id"] = projectID ?? id
        #if INSITUTEX_SMOKE
        if op == "sync", message["background"] as? Bool == true { testBackgroundRequests += 1 }
        #endif
        let encoded = try JSONSerialization.data(withJSONObject: message)
        let task = Task.detached { try LocalProject.exchange(encoded, tools: tools) }
        let result = await task.result
        #if INSITUTEX_SMOKE
        if op == "sync", let pause = testBeforeReply {
            testBeforeReply = nil
            try await pause()
        }
        #endif
        guard !closed, editor.web === web, web.url == editorURL else { throw CancellationError() }
        guard let data = try JSONSerialization.jsonObject(with: result.get()) as? Fields else {
            throw ExchangeProblem("failed")
        }
        if let code = data["error"] as? String {
            if code == "auth", let address = fields["url"] as? String {
                panels.rejected(address)
                if Self.live && (op == "inspect" || op == "connect") {
                    throw ExchangeProblem("openAuth")
                }
            }
            if code == "readOnly" && (op == "inspect" || op == "connect") {
                throw ExchangeProblem("openAccess")
            }
            throw ExchangeProblem(code, data["detail"] as? String, retryAfter: data["retryAfter"] as? TimeInterval)
        }
        return data
    }

    private func accept(_ data: Fields) throws {
        guard let project = id, data["id"] as? String == project,
              let address = data["destination"] as? String,
              OverleafPanels.normalize(address) == address else { throw ExchangeProblem("invalidHost") }
        status = data
        status.removeValue(forKey: "editor")
        problem = nil
        configureSchedule()
        display()
    }

    private func configureSchedule() {
        guard !closed, connected, let id, editor.project?.linked == true else { timer.stop(); return }
        schedule.configure(window: timer.id, project: id, automatic: automatic, minutes: interval,
                           paused: paused, blocked: review || incoming || needsAttention || folderNotice != nil,
                           retryUntil: status["retryUntil"] as? TimeInterval,
                           lastSuccess: Self.live ? status["lastSuccess"] as? TimeInterval : nil,
                           nextAutomatic: Self.live ? status["nextAutomatic"] as? TimeInterval : nil)
        if Self.supportsScheduling {
            timer.pathChanged = { [weak self] in self?.display() }
            timer.attach()
            timer.arm()
        }
    }

    func refresh() {
        #if INSITUTEX_OVERLEAF
        let view = editor.web
        activity = "folders"
        #endif
        Task {
            #if INSITUTEX_OVERLEAF
            defer { if editor.web === view { activity = ""; display() } }
            #endif
            do { try accept(await request("status")) }
            catch is CancellationError { return }
            catch { problem = "Check local copy"; display() }
            #if INSITUTEX_OVERLEAF
            guard editor.web === view, !closed else { return }
            await checkFolder()
            #endif
        }
    }

    private func report(_ error: Error, background: Bool = false, opening: Bool = false) async {
        if closed || error is CancellationError { return }
        let code = (error as? ExchangeProblem)?.code ?? "failed"
        if background && ["editing", "draft"].contains(code) { return }
        // A failed download of another project says nothing about this one.
        if !opening, editor.project?.linked == true {
            let view = editor.web
            if let state = try? await request("status") { try? accept(state) }
            guard !closed, view === editor.web else { return }
            switch code {
            case "offline": problem = "Offline · Sync Now to retry"
            case "server": problem = "Service unavailable · Saved locally"
            case "rateLimited": problem = "Sync limited · Saved locally"
            case "credentialNeeded": problem = "Token needed · Sync Now"
            case "auth": problem = "Paused · Replace token"
            case "readOnly": problem = "Paused · Read-only access"
            case "missingGit": problem = "Git unavailable · Saved locally"
            case "warning": problem = "Sending needs approval · Sync Now"
            case "editing", "stale", "draft", "review", "disabled", "paused", "disconnected", "busy": break
            default: problem = "Check sync · Local copy retained"
            }
            display()
        }
        if background { return }
        #if INSITUTEX_SMOKE
        testError = code
        return
        #else
        let alert = NSAlert()
        alert.messageText = "In Situ TeX couldn’t finish this action"
        alert.informativeText = (error as? ExchangeProblem)?.localizedDescription ??
            ExchangeProblem("failed").localizedDescription
        alert.runModal()
        #endif
    }

    private static func allowed(_ command: String) -> Bool {
        #if INSITUTEX_OVERLEAF
        if ["projects", "reveal", "relocate", "folderReview"].contains(command) { return true }
        #else
        if command == "projects" { return false }
        #endif
        if command == "next" || command == "interval.0" ||
            OverleafSchedule.minutes.contains(where: { command == "interval.\($0)" }) {
            return supportsScheduling
        }
        if command == "peer" || command == "connection" { return !live }
        return ["open", "return", "status", "sync", "review", "pause",
                "replace", "forget", "disconnect"].contains(command)
    }

    func perform(_ command: String) {
        guard Self.allowed(command), !closed,
              !busy || (command == "return" && fetching) || (command == "open" && canOpen) else { return }
        timer.activity()
        let view = editor.web
        let opening = command == "open" || command == "projects"
        let switching = opening || command == "return"
        if switching { leaving = true }
        else { activity = command }
        display()
        Task {
            defer {
                if editor.web === view {
                    if switching { leaving = false } else { activity = "" }
                    display()
                }
            }
            do {
                switch command {
                case "open":
                    guard let destination = panels.destination() else { return }
                    try await open(destination)
                #if INSITUTEX_OVERLEAF
                case "reveal": try await revealFolder()
                case "relocate": try await relocateFolder()
                case "folderReview": try await reviewFolder(try await readFolder(), explicit: true)
                case "projects":
                    let response = try await request("projects")
                    guard let projects = response["projects"] as? [Fields] else { throw ExchangeProblem("failed") }
                    guard let selected = panels.savedProject(projects, current: id,
                                    unavailable: response["unavailable"] as? Int ?? 0), selected != id else { return }
                    if try await prepareLeave() {
                        try editor.switchProject(to: LocalProject(id: selected, linked: true))
                    }
                #endif
                case "return":
                    if try await prepareLeave() { try editor.switchProject(to: nil) }
                case "sync": try await sync()
                case "review": try await reviewChanges()
                case "pause": try accept(await request("configure", ["paused": !paused]))
                case "connection":
                    schedule.setOnline(!schedule.isOnline)
                    timer.arm()
                case let value where value.hasPrefix("interval."):
                    if let minutes = Int(value.dropFirst("interval.".count)) {
                        try await setInterval(minutes)
                    }
                case "disconnect":
                    if panels.disconnect(), let url {
                        try accept(await request("configure", ["disconnect": true]))
                        panels.clearSession(url)
                    }
                case "forget":
                    if let url, panels.forget(url), automatic { requireSignIn() }
                case "replace":
                    if let url, panels.credential(for: url, replace: true) != nil, automatic {
                        requireSignIn(replacement: true)
                    }
                case "peer": try await editPeer()
                default: return
                }
            } catch {
                if switching && editor.web === view && locked {
                    locked = false
                    _ = try? await view?.evaluateJavaScript("document.body.inert=false")
                }
                if view === editor.web { await report(error, opening: opening) }
            }
        }
    }

    private func requireSignIn(replacement: Bool = false) {
        needsAttention = true
        problem = paused ? "Paused · Resume Sync, then Sync Now" :
            (replacement ? "Sync Now to verify the new token" : "Token needed · Sync Now")
        configureSchedule()
    }

    private func setInterval(_ minutes: Int) async throws {
        guard connected, minutes == 0 || OverleafSchedule.minutes.contains(minutes) else { return }
        var options: Fields = ["automatic": minutes > 0]
        if minutes > 0 {
            options["intervalMinutes"] = minutes
            let firstSend = status["allowPush"] as? Bool != true
            if !automatic || firstSend {
                guard panels.enableAutomatic(minutes: minutes, firstSend: firstSend, project: projectNotice) else { return }
                if firstSend { options["allowPush"] = true }
            }
        }
        let configured = try await request("configure", options)
        needsAttention = false
        try accept(configured)
    }

    private func open(_ destination: String) async throws {
        guard OverleafPanels.normalize(destination) == destination else { throw ExchangeProblem("invalidHost") }
        #if INSITUTEX_OVERLEAF_PILOT
        // Native destination confirmation must happen before binding. The
        // worker refuses any subsequent change, even after disconnecting.
        _ = try await request("bindPilot", ["url": destination])
        #endif
        var data = try await request("lookup", ["url": destination])
        if data["new"] as? Bool == true {
            guard schedule.isOnline else { throw ExchangeProblem("offline") }
            guard let token = panels.credential(for: destination) else { return }
            defer { panels.discardUnconfirmed(destination) }
            let fields = ["url": destination, "token": token]
            data = try await request("inspect", fields)
            if let paths = data["paths"] as? [String], let roots = data["roots"] as? [String],
               let approval = data["approval"] as? [String] {
                var label = ""
                #if INSITUTEX_OVERLEAF
                var custom = false
                var parent = OverleafFolders.parent
                guard let root = panels.trust(paths: paths, roots: roots, named: { label = $0 },
                                              parent: parent, customLocation: { custom = $0 }) else { return }
                if custom {
                    guard let selected = chooseParent(current: nil) else { return }
                    parent = selected
                }
                #else
                guard let root = panels.trust(paths: paths, roots: roots, named: { label = $0 }) else { return }
                #endif
                data = try await request("connect", ["url": destination, "token": token, "root": root,
                                                     "approval": approval, "trusted": true])
                guard let pid = data["id"] as? String, data["destination"] as? String == destination else {
                    throw ExchangeProblem("invalidHost")
                }
                panels.authenticated(destination)
                #if INSITUTEX_OVERLEAF
                if !label.contains(token) { panels.rememberName(label, id: pid) }
                _ = try await request("folder", folderOptions(pid, parent: parent), for: pid)
                #endif
            }
        }
        guard let pid = data["id"] as? String, data["destination"] as? String == destination else {
            throw ExchangeProblem("failed")
        }
        if pid == id { try accept(data); return }
        guard try await prepareLeave() else { return }
        try editor.switchProject(to: LocalProject(id: pid, linked: true))
    }

    private func capture(lock: Bool, background: Bool = false) async throws -> Int {
        // Do not interrupt a render, drag, dialog or input method. Poll
        // only the local editor, for at most a few seconds on manual apply.
        let web = editor.web!
        for _ in 0..<(lock && !background ? 60 : 1) {
            guard !closed, editor.web === web else { throw CancellationError() }
            let reply = try await web.callAsyncJavaScript("""
                if (draft()) return {draft:true};
                return await window.localProject.captureSync(lock, background);
                """, arguments: ["lock": lock, "background": background], in: nil, contentWorld: .page)
            if let values = reply as? Fields {
                if values["draft"] as? Bool == true { throw ExchangeProblem("draft") }
                if let version = values["version"] as? Int {
                    locked = lock
                    return version
                }
            }
            if lock && !background { try await Task.sleep(nanoseconds: 80_000_000) }
        }
        throw ExchangeProblem("editing")
    }

    private var mayCheck: Bool {
        guard Self.supportsScheduling, !closed, !leaving, editor.ready, editor.project?.linked == true, connected, automatic, !paused,
              !review, !incoming, !needsAttention, folderNotice == nil, !editor.dialog, editor.settings == nil,
              NSApp.modalWindow == nil, editor.window.attachedSheet == nil,
              !offline, !schedule.isSleeping else { return false }
        return timer.visible
    }

    // Timers never launch Git or present alerts on their own. They enter
    // the same per-project gate as Sync Now, with stricter UI checks.
    func checkWhenDue() {
        guard !busy, mayCheck, let next = schedule.nextCheck(window: timer.id),
              next <= schedule.time else { return }
        let view = editor.web
        activity = "checking"
        backgroundCheck = Task {
            guard !closed, editor.web === view else { return }
            defer {
                if editor.web === view {
                    backgroundCheck = nil
                    activity = ""
                    display()
                    timer.arm()
                }
            }
            do { try await sync(background: true) }
            catch { if editor.web === view { await report(error, background: true) } }
        }
    }

    private func sync(whileLeaving: Bool = false, background: Bool = false) async throws {
        guard Self.supportsScheduling || !background else { throw ExchangeProblem("disabled") }
        guard !closed else { throw CancellationError() }
        guard connected, !paused else { throw ExchangeProblem("paused") }
        guard schedule.isOnline else { throw ExchangeProblem("offline") }
        guard schedule.retryUntil(window: timer.id) == nil else { throw ExchangeProblem("rateLimited") }
        guard let attempt = schedule.begin(window: timer.id, manual: !background,
                                           eligible: !background || mayCheck) else {
            if background { return }
            throw ExchangeProblem("busy")
        }
        let web = editor.web
        var outcome: OverleafSchedule.Outcome = .deferred
        defer {
            schedule.finish(attempt, outcome)
            timer.arm()
        }
        do {
            try await exchange(whileLeaving: whileLeaving, background: background)
            if !background { needsAttention = false; configureSchedule() }
            outcome = background && status["deferred"] as? Bool == true ? .deferred : .success
        } catch {
            let failure = error as? ExchangeProblem
            switch failure?.code {
            case "auth", "readOnly", "paused": outcome = .paused
            case "server", "rateLimited", "offline", "stale":
                outcome = .transient(retryAfter: failure?.retryAfter)
            case "draft", "editing", "busy": break
            case "review", "disabled", "disconnected": outcome = .blocked
            default:
                if !(error is CancellationError), editor.web === web {
                    needsAttention = true
                    outcome = .blocked
                }
            }
            throw error
        }
    }

    private func exchange(whileLeaving: Bool, background: Bool) async throws {
        guard let url, connected, !paused else { throw ExchangeProblem("paused") }
        let captured = try await capture(lock: false, background: background)
        var fields: Fields = ["url": url, "background": background, "version": captured]
        if background {
            guard mayCheck else { throw ExchangeProblem("editing") }
            #if INSITUTEX_OVERLEAF
            guard let token = panels.backgroundCredential(for: url) else {
                throw ExchangeProblem("credentialNeeded")
            }
            fields["token"] = token
            #elseif INSITUTEX_OVERLEAF_PILOT
            throw ExchangeProblem("disabled")
            #else
            fields["token"] = "offline-demo"
            #endif
        } else {
            guard let token = panels.credential(for: url) else { throw CancellationError() }
            fields["token"] = token
        }
        for _ in 0..<(background ? 1 : 3) {
            activity = "fetch"
            display()
            let result: Fields
            do {
                result = try await request("sync", fields)
            } catch let error as ExchangeProblem where !background && error.code == "warning" {
                activity = "sync"
                if leaving && !whileLeaving { throw CancellationError() }
                switch panels.warning(project: projectNotice) {
                case .local: try accept(await request("configure", ["paused": true])); return
                case .cancel: throw CancellationError()
                case .sync:
                    try accept(await request("configure", ["allowPush": true]))
                    fields["version"] = try await capture(lock: false)
                    continue
                }
            }
            activity = "sync"
            if leaving && !whileLeaving { throw CancellationError() }
            if !background { panels.authenticated(url) }
            try accept(result)
            if background && result["deferred"] as? Bool == true { return }
            if review {
                if !background && status["ready"] as? Bool != true { try await reviewChanges() }
                return
            }
            guard let ticket = result["ticket"] as? String else { return }
            let changes = result["changes"] as? [String] ?? []
            if !changes.isEmpty && (background || !panels.trustChanges(changes)) { return }
            if background && !mayCheck { return }
            let web = editor.web!
            let version: Int
            do { version = try await capture(lock: true, background: background) }
            catch let error as ExchangeProblem where background && ["editing", "draft"].contains(error.code) {
                // A send may already be confirmed. Keep its durable receipt
                // for the next cycle rather than polling while the user types.
                return
            }
            do {
                if version != result["version"] as? Int || (background && !mayCheck) {
                    _ = try await web.evaluateJavaScript("window.localProject.releaseSync()")
                    locked = false
                    if background { return }
                    // The locked capture above flushed this exact version.
                    fields["version"] = version
                    continue
                }
                let accepted = try await request("apply", ["version": version, "ticket": ticket,
                                                           "background": background, "trusted": !background])
                try accept(accepted)
                // The only bridge payload is an editor projection identical
                // to local reopen. Never pass the worker response through.
                guard let next = accepted["version"] as? Int else { throw ExchangeProblem("reload") }
                _ = try await web.callAsyncJavaScript("return window.localProject.didSync(next, state, waiting)",
                    arguments: ["next": next, "state": accepted["editor"] ?? NSNull(), "waiting": pending],
                    in: nil, contentWorld: .page)
                locked = false
                return
            } catch {
                // An interrupted receipt can mean the durable pointer has
                // already advanced. The old view is quiescent and saved.
                // Reload it from disk before accepting any further typing.
                if editor.web === web { try editor.switchProject(to: editor.project) }
                locked = false
                throw error
            }
        }
        throw ExchangeProblem("stale")
    }

    private func reviewChanges() async throws {
        let data = try await request("review")
        guard let reviewID = data["reviewID"] as? String, let entries = data["conflicts"] as? [Fields]
        else { throw ExchangeProblem("review") }
        let paths = entries.compactMap { $0["path"] as? String }
        for entry in entries {
            guard let path = entry["path"] as? String, let choice = panels.resolve(entry, paths: paths)
            else { return }
            try accept(await request("resolve", ["reviewID": reviewID, "choices": [path: choice]]))
        }
        // A resolution is saved locally. Sending it is another explicit
        // Sync Now, which verifies both sides again before using it.
    }

    func leave(_ close: @escaping @MainActor () -> Void) {
        guard !leaving else { return }
        leaving = true
        Task {
            defer { leaving = false }
            do { if try await prepareLeave() { close() } }
            catch { await report(error) }
        }
    }

    private func prepareLeave(allowSync: Bool = true) async throws -> Bool {
        let web = editor.web!
        // Once a background send starts, wait for its journal receipt before
        // closing. The view stays editable during this wait. The leaving flag
        // prevents application and any new automatic check.
        if let backgroundCheck {
            await backgroundCheck.value
            guard !closed, editor.web === web else { throw CancellationError() }
        }
        var keepLocked = false
        locked = true
        defer {
            if !keepLocked {
                locked = false
                web.evaluateJavaScript("document.body.inert=false", completionHandler: nil)
            }
        }
        guard !editor.dialog, editor.window.attachedSheet == nil else { throw ExchangeProblem("editing") }
        if id != nil, try await web.evaluateJavaScript("!!window.localProject?.loaded()") as? Bool != true {
            // Before the first successful open the page is read-only. There
            // is no editable state to flush, including after a failed open.
            keepLocked = true
            return true
        }
        let safe = try await web.callAsyncJavaScript("""
            if (exporting || openingFile || pendingKeys.length || document.querySelector('dialog[open]'))
                return false;
            document.body.inert=true;
            if (window.localProject) {
                try { return await window.localProject.finish(); } catch { return false; }
            }
            return saved===(doc.project?.files??doc.source) && !draft();
            """, arguments: [:], in: nil, contentWorld: .page)
        if safe as? Bool != true {
            if id != nil { throw ExchangeProblem(folderNotice == nil ? "save" : "external") }
            let alert = NSAlert()
            alert.messageText = "Save your edits before switching documents"
            alert.informativeText = "Finish this edit and save a copy. Then choose Open from Overleaf again."
            alert.runModal()
            return false
        }
        if editor.project?.linked == true {
            try accept(await request("status"))
            if connected && pending && folderNotice == nil {
                guard allowSync else { throw ExchangeProblem("stale") }
                switch panels.close(project: projectNotice) {
                case .cancel: return false
                case .local: break
                case .sync:
                    guard activity.isEmpty else { throw ExchangeProblem("busy") }
                    locked = false
                    _ = try await web.evaluateJavaScript("document.body.inert=false")
                    activity = "sync"
                    defer { activity = ""; display() }
                    try await sync(whileLeaving: true)
                    guard !pending else { return false }
                    return try await prepareLeave(allowSync: false)
                }
            }
        }
        keepLocked = true
        return true
    }

    // A second disposable Git client lets the developer try both a clean
    // merge and a conflicting edit in the same synthetic paragraph.
    private func editPeer() async throws {
        let data = try await request("sampleChapter")
        guard let original = data["source"] as? String, let commit = data["commit"] as? String else {
            throw ExchangeProblem("failed")
        }
        #if INSITUTEX_SMOKE
        if let testChapter {
            _ = try await request("sampleChange", ["source": testChapter(original), "commit": commit])
            return
        }
        #endif
        let alert = NSAlert()
        alert.messageText = "Edit the simulated collaborator’s chapter"
        alert.informativeText = "Only the sample on this Mac will change. Choose Sync Now to bring those edits into your copy."
        let scroll = NSTextView.scrollableTextView()
        scroll.frame = NSRect(x: 0, y: 0, width: 475, height: 135)
        guard let text = scroll.documentView as? NSTextView else { return }
        text.isRichText = false
        text.isAutomaticQuoteSubstitutionEnabled = false
        text.isAutomaticDashSubstitutionEnabled = false
        text.string = original
        alert.accessoryView = scroll
        alert.window.initialFirstResponder = text
        alert.addButton(withTitle: "Save Other Copy")
        alert.addButton(withTitle: "Cancel")
        if alert.runModal() == .alertFirstButtonReturn && text.string != original {
            _ = try await request("sampleChange", ["source": text.string, "commit": commit])
            problem = "Other copy changed · Sync Now"
        }
    }
}

#if INSITUTEX_OVERLEAF
// All folder locations stay on the native side of the bridge. This
// controller also serves disconnected copies in Saved Overleaf Projects.
extension OverleafController {
    private func stopFolderWatch() {
        folderWatch?.stop()
        folderWatch = nil
        folderPath = nil
        folderCheck?.cancel()
        folderCheck = nil
        folderNotice = nil
        lastReview = nil
    }

    private func folderOptions(_ project: String, parent: String) -> Fields {
        var fields = ["parent": parent]
        fields["name"] = panels.name(project)
        return fields
    }

    private func chooseParent(current: String?) -> String? {
        #if INSITUTEX_SMOKE
        return testChooseFolder?()
        #else
        let panel = NSOpenPanel()
        panel.canChooseFiles = false
        panel.canChooseDirectories = true
        panel.canCreateDirectories = true
        panel.prompt = "Choose"
        if let current {
            panel.directoryURL = URL(fileURLWithPath: current).deletingLastPathComponent()
            panel.message = "Choose the folder that will contain this project. Moving to another disk leaves the original copy in place.\n\nCurrent location\n" + current
        } else {
            panel.directoryURL = URL(fileURLWithPath: OverleafFolders.parent, isDirectory: true)
            panel.message = "Choose a parent folder. In Situ TeX will create a new subfolder for this project."
        }
        guard panel.runModal() == .OK else { return nil }
        return panel.url?.path
        #endif
    }

    private func watchFolder(_ result: Fields) throws {
        guard let path = result["folder"] as? String, path.hasPrefix("/"),
              let changes = result["changes"] as? [String] else { throw ExchangeProblem("folder") }
        if folderPath != path {
            folderWatch?.stop()
            folderPath = path
            folderWatch = FolderWatch(path: path) { [weak self] in self?.queueFolderCheck() }
            // Catch an edit between the first scan and watcher installation.
            queueFolderCheck()
        }
        if changes.isEmpty { lastReview = nil }
        setFolderNotice(changes.isEmpty ? nil : "Files changed · Review Folder Changes…")
    }

    private func setFolderNotice(_ message: String?) {
        if folderNotice == message { return }
        folderNotice = message
        configureSchedule()
        display()
    }

    private func readFolder() async throws -> Fields {
        guard let id else { throw ExchangeProblem("folder") }
        let options = folderPath == nil ? folderOptions(id, parent: OverleafFolders.parent) : [:]
        let data = try await request("folder", options)
        try watchFolder(data)
        return data
    }

    // Filesystem events include our own saves. Coalesce bursts, then ask
    // the worker to compare actual bytes. Never reopen or overwrite on a
    // timestamp alone. A save or sync also checks the files independently.
    private func queueFolderCheck() {
        guard !closed, folderCheck == nil else { return }
        let view = editor.web
        folderCheck = Task { [weak self] in
            while !Task.isCancelled {
                do { try await Task.sleep(nanoseconds: 850_000_000) } catch { return }
                guard let self, !closed, view === editor.web else { return }
                guard !busy, timer.visible, editor.ready, !editor.dialog, editor.settings == nil,
                      editor.window.attachedSheet == nil, NSApp.modalWindow == nil else { continue }
                folderCheck = nil
                await checkFolder()
                return
            }
        }
    }

    private func checkFolder() async {
        let view = editor.web
        do {
            let files = try await readFolder()
            guard folderNotice != nil, let digest = files["digest"] as? String, digest != lastReview else { return }
            guard !busy, timer.visible, !editor.dialog, editor.settings == nil,
                  editor.window.attachedSheet == nil, NSApp.modalWindow == nil else {
                queueFolderCheck()
                return
            }
            activity = "folderReview"
            defer { if view === editor.web { activity = ""; display() } }
            try await reviewFolder(files, explicit: false)
        } catch {
            guard view === editor.web, !closed, !(error is CancellationError) else { return }
            switch (error as? ExchangeProblem)?.code {
            case "stale", "editing", "busy": queueFolderCheck()
            case "external": setFolderNotice("Files changed · Review Folder Changes…")
            case "volume": setFolderNotice("Choose an APFS disk · Change Project Folder…")
            case "mainFile": setFolderNotice("Restore the main file · Review Folder Changes…")
            default: setFolderNotice("Check project folder · Change Project Folder…")
            }
        }
    }

    private func revealFolder() async throws {
        if folderPath == nil { _ = try await readFolder() }
        guard let folderPath else { throw ExchangeProblem("folder") }
        let folder = URL(fileURLWithPath: folderPath, isDirectory: true)
        #if INSITUTEX_SMOKE
        testReveal?(folder)
        #else
        NSWorkspace.shared.activateFileViewerSelecting([folder])
        #endif
    }

    private func relocateFolder() async throws {
        guard let id, let parent = chooseParent(current: folderPath) else { return }
        // Permit recovery when the old folder isn't accessible. The worker
        // rejects a move over any unreviewed files, regardless of timestamps.
        let state = try await request("status")
        guard let version = state["version"] as? Int else { throw ExchangeProblem("folder") }
        var options: Fields = ["parent": parent, "version": version]
        if folderPath == nil { options["name"] = panels.name(id) }
        let result = try await request("relocate", options)
        try watchFolder(result)
        #if !INSITUTEX_SMOKE
        try await revealFolder()
        #endif
    }

    private func reviewFolder(_ files: Fields, explicit: Bool) async throws {
        guard let path = files["folder"] as? String, let changes = files["changes"] as? [String],
              let version = files["version"] as? Int, let digest = files["digest"] as? String,
              let view = editor.web else { throw ExchangeProblem("folder") }
        if changes.isEmpty {
            if explicit { panels.unchangedFolder(path) }
            return
        }
        guard let captured = try await view.evaluateJavaScript("window.localProject.captureFolder()") as? Fields
        else { throw ExchangeProblem("editing") }
        guard view === editor.web, !closed else { throw CancellationError() }
        locked = true
        defer {
            if view === editor.web {
                locked = false
                view.evaluateJavaScript("window.localProject.releaseSync()", completionHandler: nil)
            }
        }
        guard captured["version"] as? Int == version else { throw ExchangeProblem("stale") }
        let recovery = captured["recovery"] as? Bool == true || files["draft"] as? Bool == true
        guard explicit || !recovery else { return }
        lastReview = digest
        guard panels.trustFolder(changes, folder: path, recovery: recovery, automatic: automatic) else { return }
        if recovery { try await saveRecovery(captured, outside: path) }
        guard view === editor.web, !closed else { throw CancellationError() }
        _ = try await request("adopt", ["digest": digest, "version": version, "trusted": true,
                                         "discardDraft": recovery])
        try editor.switchProject(to: editor.project)
    }

    private func saveRecovery(_ capture: Fields, outside path: String) async throws {
        guard let project = editor.project, let tools = editor.activeTools else { throw ExchangeProblem("recovery") }
        #if INSITUTEX_SMOKE
        guard let file = testRecoveryURL else { throw CancellationError() }
        #else
        let panel = NSSavePanel()
        panel.nameFieldStringValue = URL(fileURLWithPath: path).lastPathComponent + " — Editor copy.zip"
        panel.allowedContentTypes = [.zip]
        panel.message = "Keep your current editor contents in a separate ZIP before loading the files on disk."
        panel.canCreateDirectories = true
        guard panel.runModal() == .OK, let file = panel.url else { throw CancellationError() }
        #endif
        let folder = URL(fileURLWithPath: path).resolvingSymlinksInPath().standardizedFileURL.path
        let target = file.resolvingSymlinksInPath().standardizedFileURL.path
        guard !target.lowercased().hasPrefix(folder.lowercased() + "/") else { throw ExchangeProblem("recovery") }
        var message = capture
        message["op"] = "recovery"
        let encoded = try JSONSerialization.data(withJSONObject: message)
        do {
            try await Task.detached {
                let result = try project.run(encoded, tools: tools)
                guard let reply = try JSONSerialization.jsonObject(with: result) as? Fields,
                      let bytes = reply["bytes"] as? String, let data = Data(base64Encoded: bytes)
                else { throw ExchangeProblem("recovery") }
                try data.write(to: file, options: .atomic)
            }.value
        } catch { throw ExchangeProblem("recovery") }
    }
}
#endif
