import AppKit
#if INSITUTEX_OVERLEAF && !INSITUTEX_SMOKE
import Network
#endif

// Mac event source for the shared policy. One wakeup for the next due
// check, none for idle, paused, offline, hidden or closed documents.
// The demo's simulated network state is independent of internet access.
@MainActor
final class OverleafTimer: NSObject {
    let schedule: OverleafSchedule
    let id = UUID()
    private weak var window: NSWindow?
    private let check: () -> Void
    private var timer: Timer?
    private var alarmID = UUID()
    private var events: Any?
    private var attached = false
    private(set) var networkAvailable = true
    var pathChanged: (() -> Void)?
    #if INSITUTEX_OVERLEAF && !INSITUTEX_SMOKE
    private var pathMonitor: NWPathMonitor?
    #endif
    #if INSITUTEX_SMOKE
    var useTestClock = false
    var testVisible: Bool?
    var firings = 0
    #endif

    init(window: NSWindow, schedule: OverleafSchedule, check: @escaping () -> Void) {
        self.window = window
        self.schedule = schedule
        self.check = check
    }

    var visible: Bool {
        #if INSITUTEX_SMOKE
        if let testVisible { return testVisible }
        #endif
        guard let window else { return false }
        return window.isKeyWindow && window.isVisible && !window.isMiniaturized &&
               window.occlusionState.contains(.visible) && NSApp.isActive
    }

    func attach() {
        guard !attached, let window else { return }
        attached = true
        let workspace = NSWorkspace.shared.notificationCenter
        workspace.addObserver(self, selector: #selector(willSleep), name: NSWorkspace.willSleepNotification, object: nil)
        workspace.addObserver(self, selector: #selector(didWake), name: NSWorkspace.didWakeNotification, object: nil)
        for name in [NSWindow.didBecomeKeyNotification, NSWindow.didResignKeyNotification,
                     NSWindow.didChangeOcclusionStateNotification] {
            NotificationCenter.default.addObserver(self, selector: #selector(visibilityChanged), name: name, object: window)
        }
        for name in [NSApplication.didBecomeActiveNotification, NSApplication.didResignActiveNotification] {
            NotificationCenter.default.addObserver(self, selector: #selector(visibilityChanged), name: name, object: NSApp)
        }
        // Observe events only in this app and window. Neither the event
        // contents nor the keys themselves are recorded or transmitted.
        events = NSEvent.addLocalMonitorForEvents(matching: [.keyDown, .leftMouseDown, .rightMouseDown,
                                                             .scrollWheel, .magnify]) { [weak self] event in
            if let self, event.window === self.window {
                self.activity()
            }
            return event
        }
        arm()
    }

    func stop() {
        alarmID = UUID()
        timer?.invalidate()
        timer = nil
        if let events { NSEvent.removeMonitor(events) }
        events = nil
        NSWorkspace.shared.notificationCenter.removeObserver(self)
        NotificationCenter.default.removeObserver(self)
        schedule.close(window: id)
        attached = false
        #if INSITUTEX_OVERLEAF && !INSITUTEX_SMOKE
        monitorNetwork(false)
        #endif
    }

    #if INSITUTEX_OVERLEAF && !INSITUTEX_SMOKE
    // Listen to the Mac's path notifications without probing any host.
    // An unavailable or undetermined path suppresses scheduled checks only.
    // Do not change the shared manual gate or the demo's simulated network.
    private func monitorNetwork(_ enabled: Bool) {
        guard enabled else {
            pathMonitor?.cancel()
            pathMonitor = nil
            networkAvailable = true
            return
        }
        guard pathMonitor == nil else { return }
        let monitor = NWPathMonitor()
        pathMonitor = monitor
        networkAvailable = false
        monitor.pathUpdateHandler = { [weak self, weak monitor] path in
            MainActor.assumeIsolated {
                guard let self, let monitor, self.pathMonitor === monitor else { return }
                let available = path.status == .satisfied
                guard self.networkAvailable != available else { return }
                self.networkAvailable = available
                self.arm()
                self.pathChanged?()
            }
        }
        monitor.start(queue: .main)
    }
    #endif

    func activity() {
        schedule.activity(window: id)
        if timer == nil { arm() }
    }

    @objc private func willSleep() {
        schedule.setSleeping(true)
        arm()
    }

    @objc private func didWake() {
        schedule.setSleeping(false)
        arm()
    }

    @objc private func visibilityChanged() { arm() }

    func arm() {
        let current = UUID()
        alarmID = current
        timer?.invalidate()
        timer = nil
        #if INSITUTEX_SMOKE
        guard !useTestClock else { return }
        #endif
        #if INSITUTEX_OVERLEAF && !INSITUTEX_SMOKE
        monitorNetwork(attached && schedule.automaticEnabled(window: id))
        #endif
        guard attached, visible, networkAvailable, let due = schedule.nextCheck(window: id) else { return }
        // A due check can encounter an open dialog or a busy editor. Give
        // it space to finish instead of spinning a run loop at the deadline.
        let delay = due > schedule.time ? max(0.1, due - schedule.time) : 5
        let alarm = Timer(timeInterval: delay, repeats: false) { [weak self] _ in
            Task { @MainActor in
                guard let self, self.attached, self.alarmID == current else { return }
                self.timer = nil
                #if INSITUTEX_SMOKE
                self.firings += 1
                #endif
                self.check()
                self.arm()
            }
        }
        alarm.fireDate = Date(timeIntervalSinceNow: delay)
        alarm.tolerance = min(delay * 0.05, 2)
        timer = alarm
        RunLoop.main.add(alarm, forMode: .default)
    }
}
