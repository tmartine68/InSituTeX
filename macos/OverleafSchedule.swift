import Foundation

// One policy for all editor windows. A timer is only a prompt to ask
// begin(). No delayed jobs hold a document or run on their own.
@MainActor
final class OverleafSchedule {
    static let shared = OverleafSchedule()
    static let minutes = [10, 15, 30, 60]

    struct Attempt: Equatable {
        fileprivate let project: String
        fileprivate let session: UUID
        fileprivate let nonce = UUID()
    }

    enum Outcome {
        case success
        case deferred               // editor busy before any exchange
        case blocked                // needs manual review
        case paused                 // authentication or permission failure
        case transient(retryAfter: TimeInterval? = nil) // seconds from receipt
    }

    private struct Window {
        let project: String
        var activeAt: TimeInterval
    }

    private final class Project {
        var session = UUID()
        var flight: Attempt?
        var automatic = false
        var paused = false
        var blocked = false
        var enabled: Bool { automatic && !paused && !blocked }
        var interval: TimeInterval = 600
        var due: TimeInterval = 0
        var completed: TimeInterval?
        // Live status supplies Unix times. Keep the last successful contact
        // even across quick project switches. Only a server Retry-After
        // should constrain a deliberate Sync Now.
        var lastSuccess: TimeInterval?
        var workerDeadline: TimeInterval = 0
        var automaticFloor: TimeInterval {
            max(workerDeadline, lastSuccess.map { $0 + interval } ?? 0, backoff, retryUntil)
        }
        var failures = 0
        var backoff: TimeInterval = 0
        var retryUntil: TimeInterval = 0
    }

    private let now: () -> TimeInterval
    private let jitter: () -> Double
    private let grace: TimeInterval = 5
    private let idleLimit: TimeInterval = 15 * 60
    private var windows = [UUID: Window]()
    private var projects = [String: Project]()
    private var nextAutomatic: TimeInterval = 0
    private(set) var isOnline = true
    private(set) var isSleeping = false
    var time: TimeInterval { now() }

    init(now: @escaping () -> TimeInterval = { Date().timeIntervalSince1970 },
         jitter: @escaping () -> Double = { Double.random(in: 0...1) }) {
        self.now = now
        self.jitter = jitter
    }

    // Call with the authoritative project settings on open and refresh.
    // Status changes, autosaves and other windows do not renew user activity.
    func configure(window: UUID, project: String, automatic: Bool, minutes: Int = 10,
                   paused: Bool, blocked: Bool = false, retryUntil: TimeInterval? = nil,
                   lastSuccess: TimeInterval? = nil, nextAutomatic: TimeInterval? = nil) {
        let time = now()
        if windows[window]?.project != project {
            close(window: window)
            // Closed projects with a previous send or throttle can be
            // forgotten once both conditions have cleared.
            let open = Set(windows.values.map(\.project))
            projects = projects.filter { id, state in
                open.contains(id) || state.flight != nil || state.automaticFloor > time
            }
            windows[window] = Window(project: project, activeAt: time)
        }
        let state = projects[project, default: Project()]
        projects[project] = state
        let previouslyEnabled = state.enabled
        state.automatic = automatic
        state.paused = paused
        state.blocked = blocked
        if let retryUntil, retryUntil.isFinite {
            // A stale window cannot shorten a retry instruction.
            state.retryUntil = max(state.retryUntil, retryUntil)
        }
        if let lastSuccess, lastSuccess.isFinite {
            state.lastSuccess = max(state.lastSuccess ?? lastSuccess, lastSuccess)
        }
        let interval = TimeInterval(Self.minutes.contains(minutes) ? minutes : 10) * 60
        // The worker omits its deadline while disabled. A new interval
        // invalidates the old deadline, even when chosen while offline.
        if interval != state.interval { state.workerDeadline = 0 }
        if let nextAutomatic, nextAutomatic.isFinite {
            state.workerDeadline = max(state.workerDeadline, nextAutomatic)
        }
        if state.enabled && !previouslyEnabled {
            state.due = time + grace
        } else if interval != state.interval, let completed = state.completed {
            state.due = completed + interval
        }
        state.interval = interval
    }

    func close(window: UUID) {
        guard let project = windows.removeValue(forKey: window)?.project,
              !windows.values.contains(where: { $0.project == project }),
              let state = projects[project] else { return }
        // Reopening the same ID cannot bypass a pending send or server delay.
        // A late reply cannot pause or complete the new window's first check.
        state.session = UUID()
        state.automatic = false
        state.completed = nil
        if state.flight == nil && state.automaticFloor <= now() {
            projects[project] = nil
        }
    }

    func activity(window: UUID) {
        windows[window]?.activeAt = now()
    }

    func setSleeping(_ sleeping: Bool) {
        guard isSleeping != sleeping else { return }
        isSleeping = sleeping
        if !sleeping { resume() }
    }

    func setOnline(_ online: Bool) {
        guard isOnline != online else { return }
        isOnline = online
        if online { resume() }
    }

    private func resume() {
        guard isOnline && !isSleeping else { return }
        let time = now()
        for state in projects.values where state.enabled && state.flight == nil {
            // Collapse missed ticks. A second wake or network notification
            // just after a completed check should not trigger a second fetch.
            if let last = state.completed, time - last < 30 { continue }
            state.due = time + grace
        }
    }

    // Epoch seconds. Manual checks can bypass local backoff, but never an
    // explicit retry instruction from the service.
    func retryUntil(window: UUID) -> TimeInterval? {
        guard let id = windows[window]?.project, let limit = projects[id]?.retryUntil,
              limit > now() else { return nil }
        return limit
    }

    func automaticEnabled(window: UUID) -> Bool {
        guard let view = windows[window], let state = projects[view.project] else { return false }
        return state.enabled
    }

    func nextCheck(window: UUID) -> TimeInterval? {
        guard isOnline, !isSleeping, let view = windows[window],
              now() - view.activeAt < idleLimit,
              let state = projects[view.project], state.enabled, state.flight == nil else { return nil }
        return max(state.due, state.automaticFloor, nextAutomatic)
    }

    // Eligibility covers visibility, focus and safe editor boundaries.
    // Obtain one attempt for the whole capture/fetch/send/apply sequence.
    func begin(window: UUID, manual: Bool, eligible: Bool = true) -> Attempt? {
        let time = now()
        guard eligible, isOnline, !isSleeping, let view = windows[window],
              let state = projects[view.project], !state.paused, state.flight == nil,
              time >= state.retryUntil else { return nil }
        if manual {
            activity(window: window)
        } else {
            guard let due = nextCheck(window: window), time >= due else { return nil }
            nextAutomatic = time + grace // stagger projects after wake
        }
        let attempt = Attempt(project: view.project, session: state.session)
        state.flight = attempt
        return attempt
    }

    func finish(_ attempt: Attempt, _ outcome: Outcome) {
        guard let state = projects[attempt.project], state.flight == attempt else { return }
        state.flight = nil
        let time = now()
        // A late receipt must still suppress a second automatic request
        // if the same project has already reopened with an older snapshot.
        if case .success = outcome, let lastSuccess = state.lastSuccess {
            state.lastSuccess = max(time, lastSuccess)
        }
        switch outcome {
        case .transient(let retryAfter):
            if let seconds = retryAfter, seconds.isFinite && seconds > 0 {
                state.retryUntil = max(state.retryUntil, time + seconds)
            }
            // Retry no sooner than the chosen interval. Double to a six-hour
            // ceiling, retaining jitter even through prolonged outages.
            let base = min(state.interval * Double(1 << state.failures), 6 * 3600 / 1.25)
            let delay = base * (1 + min(1, max(0, jitter())) * 0.25)
            state.backoff = max(state.backoff, time + delay)
            state.failures = min(state.failures + 1, 5)
        case _ where state.session != attempt.session:
            break
        case .success:
            state.completed = time
            state.due = time + state.interval
            state.failures = 0
            state.backoff = 0
        case .deferred:
            state.due = max(state.due, time + grace)
        case .blocked:
            state.blocked = true
        case .paused:
            state.paused = true
        }
    }
}
