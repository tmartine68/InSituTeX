#if OVERLEAF_SCHEDULE_TESTS
import Foundation

// Pure clock tests. The Mac smoke suite separately exercises real menus,
// WebKit, local saves and the disposable two-client exchange.
@main
@MainActor
struct OverleafScheduleTests {
    @MainActor
    private final class Clock {
        var time: TimeInterval = 1_000_000
        var jitter = 0.0
        lazy var schedule = OverleafSchedule(now: { [unowned self] in time },
                                             jitter: { [unowned self] in jitter })
        let window = UUID()
        func open(_ id: String = "paper", minutes: Int = 10, automatic: Bool = true,
                  paused: Bool = false, blocked: Bool = false, retryUntil: TimeInterval? = nil,
                  lastSuccess: TimeInterval? = nil, nextAutomatic: TimeInterval? = nil) {
            schedule.configure(window: window, project: id, automatic: automatic, minutes: minutes,
                               paused: paused, blocked: blocked, retryUntil: retryUntil,
                               lastSuccess: lastSuccess, nextAutomatic: nextAutomatic)
        }
        func check(manual: Bool = false) -> OverleafSchedule.Attempt? {
            schedule.begin(window: window, manual: manual)
        }
        var next: TimeInterval? { schedule.nextCheck(window: window) }
        func advance(_ seconds: TimeInterval, active: Bool = true) {
            time += seconds
            if active { schedule.activity(window: window) }
        }
    }

    static func main() {
        cadence()
        configure()
        linkedProject()
        workerDeadline()
        lateCompletion()
        idle()
        sleepAndReconnect()
        windows()
        rapidRequests()
        closeAndReopen()
        prolongedOutage()
        throttle()
        reviewAndPermissions()
        print("Passed 13 Overleaf scheduling checks with a simulated clock.")
    }

    // No local changes are needed to check for another author's edits.
    private static func cadence() {
        let clock = Clock()
        clock.open()
        precondition(clock.check() == nil)
        clock.advance(5)
        for _ in 0..<6 {
            let attempt = clock.check()!
            clock.advance(4)
            clock.schedule.finish(attempt, .success)
            precondition(clock.next == clock.time + 600)
            clock.advance(599)
            precondition(clock.check() == nil)
            clock.advance(1)
        }
        // An unfinished gesture or a sheet temporarily prevents a start.
        precondition(clock.schedule.begin(window: clock.window, manual: false, eligible: false) == nil)
        clock.schedule.finish(clock.check()!, .deferred)
        precondition(clock.check() == nil)
        clock.advance(5)
        precondition(clock.check() != nil)
    }

    private static func configure() {
        let clock = Clock()
        clock.open(automatic: false)
        clock.advance(3600)
        precondition(clock.next == nil && clock.check() == nil)
        clock.schedule.finish(clock.check(manual: true)!, .success)
        clock.open()
        clock.advance(5)
        clock.schedule.finish(clock.check()!, .success)
        let completed = clock.time
        for minutes in [15, 30, 60, 10, 1] {
            clock.advance(10)
            clock.open(minutes: minutes)
            let accepted = minutes == 1 ? 10 : minutes
            precondition(clock.next == completed + Double(accepted * 60))
        }
        clock.open(paused: true)
        clock.advance(3600)
        precondition(clock.next == nil && clock.check(manual: true) == nil)
        clock.open()
        precondition(clock.next == clock.time + 5)
        clock.open(automatic: false)
        precondition(clock.next == nil)
    }

    // A live link already contacted the server. Enabling sync, switching
    // documents or reconnecting must not request another copy immediately.
    private static func linkedProject() {
        let clock = Clock(), schedule = clock.schedule
        let linked = clock.time
        clock.open(automatic: false, lastSuccess: linked)
        precondition(!schedule.automaticEnabled(window: clock.window) && clock.next == nil)
        clock.open(minutes: 1, lastSuccess: linked)
        precondition(schedule.automaticEnabled(window: clock.window) && clock.next == linked + 600)
        clock.advance(120)
        schedule.setSleeping(true)
        schedule.setOnline(false)
        schedule.setSleeping(false)
        schedule.setOnline(true)
        precondition(clock.next == linked + 600)
        clock.open(paused: true)
        precondition(!schedule.automaticEnabled(window: clock.window))
        clock.open("notes", automatic: false)
        clock.open(lastSuccess: linked - 3600)
        precondition(clock.next == linked + 600)
        clock.advance(479)
        precondition(clock.check() == nil)
        clock.advance(1)
        schedule.finish(clock.check()!, .success)
        clock.advance(60)
        schedule.setSleeping(true)
        schedule.setSleeping(false)
        clock.open(automatic: false)
        clock.open(lastSuccess: linked)
        precondition(clock.next == linked + 1200)
        clock.open(minutes: 30)
        precondition(clock.next == linked + 2400)
    }

    // The worker remembers interrupted attempts across app launches. An
    // early response gives a deadline, without claiming a successful sync
    // or putting a server throttle on the manual command.
    private static func workerDeadline() {
        let clock = Clock()
        let last = clock.time - 3600
        clock.open(lastSuccess: last)
        clock.advance(5)
        let early = clock.check()!
        let deadline = clock.time + 100
        clock.open(lastSuccess: last, nextAutomatic: deadline)
        clock.schedule.finish(early, .deferred)
        clock.open(nextAutomatic: deadline - 50)
        precondition(clock.next == deadline)
        clock.open(minutes: 15, nextAutomatic: deadline + 300)
        precondition(clock.next == deadline + 300)
        clock.open(minutes: 10, automatic: false)
        clock.open(minutes: 10, nextAutomatic: deadline)
        precondition(clock.next == deadline)
        clock.advance(99)
        precondition(clock.check() == nil)
        precondition(clock.schedule.retryUntil(window: clock.window) == nil)
        clock.schedule.finish(clock.check(manual: true)!, .success)
        clock.schedule.close(window: clock.window)
        clock.open(lastSuccess: last, nextAutomatic: deadline)
        precondition(clock.next == clock.time + 600)
        clock.advance(600)
        precondition(clock.check() != nil)
    }

    private static func lateCompletion() {
        let clock = Clock()
        let last = clock.time - 3600
        clock.open(lastSuccess: last)
        clock.advance(5)
        let pending = clock.check()!
        clock.open("notes", automatic: false)
        clock.open(lastSuccess: last)
        clock.advance(20)
        precondition(clock.check() == nil)
        clock.schedule.finish(pending, .success)
        precondition(clock.next == clock.time + 600)
        clock.advance(600)
        precondition(clock.check() != nil)
    }

    private static func idle() {
        let clock = Clock()
        clock.open()
        for _ in 0..<15 {
            clock.advance(60, active: false)
            clock.open() // status refresh, no user activity
        }
        precondition(clock.next == nil && clock.check() == nil)
        clock.schedule.activity(window: clock.window)
        clock.schedule.finish(clock.check()!, .success)
        clock.advance(3600, active: false)
        precondition(clock.check() == nil)
        clock.schedule.finish(clock.check(manual: true)!, .success)
        precondition(clock.next == clock.time + 600)
    }

    private static func sleepAndReconnect() {
        let clock = Clock()
        let schedule = clock.schedule
        clock.open()
        schedule.setSleeping(true)
        clock.advance(8 * 3600, active: false)
        precondition(schedule.isSleeping && clock.check(manual: true) == nil)
        schedule.setOnline(false)
        schedule.setSleeping(false)
        precondition(!schedule.isOnline && clock.check(manual: true) == nil)
        schedule.setOnline(true)
        clock.advance(10, active: false)
        precondition(clock.check() == nil) // waking does not wake an idle document
        schedule.activity(window: clock.window)
        let attempt = clock.check()!
        for _ in 0..<10 {
            schedule.setSleeping(true)
            schedule.setOnline(false)
            schedule.setSleeping(false)
            schedule.setOnline(true)
            precondition(clock.check() == nil)
        }
        schedule.finish(attempt, .success)
        schedule.setOnline(false)
        schedule.setOnline(true)
        precondition(clock.next == clock.time + 600)
        clock.advance(100)
        schedule.setOnline(false)
        precondition(clock.check() == nil && clock.next == nil)
        schedule.setOnline(true)
        clock.advance(4)
        schedule.setOnline(true)
        precondition(clock.check() == nil)
        clock.advance(1)
        schedule.finish(clock.check()!, .success)
        precondition(clock.next == clock.time + 600)
    }

    private static func windows() {
        let clock = Clock()
        let schedule = clock.schedule
        let sibling = UUID(), other = UUID()
        clock.open()
        schedule.configure(window: sibling, project: "paper", automatic: true, paused: false)
        schedule.configure(window: other, project: "notes", automatic: true, paused: false)
        clock.advance(600)
        let first = clock.check()!
        precondition(schedule.begin(window: sibling, manual: true) == nil)
        precondition(schedule.begin(window: other, manual: false) == nil)
        clock.advance(5)
        let second = schedule.begin(window: other, manual: false)!
        schedule.close(window: clock.window)
        precondition(schedule.begin(window: sibling, manual: false) == nil)
        schedule.finish(first, .success)
        precondition(schedule.nextCheck(window: sibling) == clock.time + 600)
        schedule.finish(second, .paused)
        precondition(schedule.begin(window: other, manual: true) == nil)
        precondition(schedule.begin(window: sibling, manual: true) != nil)
    }

    private static func rapidRequests() {
        let clock = Clock()
        clock.open()
        let manual = clock.check(manual: true)!
        for _ in 0..<100 {
            clock.advance(10)
            precondition(clock.check(manual: true) == nil && clock.check() == nil)
        }
        clock.schedule.finish(manual, .success)
        precondition(clock.check() == nil)
        clock.advance(600)
        let scheduled = clock.check()!
        clock.schedule.finish(manual, .paused) // duplicate receipt cannot release the current owner
        precondition(clock.check(manual: true) == nil)
        clock.schedule.finish(scheduled, .success)
        precondition(clock.next == clock.time + 600)
    }

    private static func closeAndReopen() {
        let clock = Clock()
        clock.open()
        let old = clock.check(manual: true)!
        clock.schedule.close(window: clock.window)
        clock.advance(3600)
        precondition(clock.check() == nil && clock.check(manual: true) == nil)
        clock.open("new")
        clock.advance(5)
        clock.schedule.finish(clock.check()!, .success)
        clock.open()
        clock.advance(5)
        precondition(clock.check() == nil) // old attempt has not completed
        clock.schedule.finish(old, .paused)
        clock.schedule.finish(clock.check()!, .success)
        clock.schedule.close(window: clock.window)
        clock.schedule.setOnline(false)
        clock.schedule.setOnline(true)
        clock.advance(1_000_000)
        precondition(clock.next == nil && clock.check() == nil)
    }

    private static func prolongedOutage() {
        let clock = Clock()
        clock.open()
        clock.advance(5)
        for i in 0..<100 {
            clock.jitter = i.isMultiple(of: 2) ? 0 : 1
            clock.schedule.finish(clock.check()!, .transient())
            let delay = clock.next! - clock.time
            precondition(delay == min(600 * pow(2, Double(i)), 17_280) * (1 + clock.jitter / 4))
            precondition(delay <= 21_600)
            clock.schedule.setOnline(false)
            clock.advance(delay - 10)
            clock.schedule.setOnline(true)
            clock.open()
            precondition(clock.next == clock.time + 10)
            clock.advance(9)
            precondition(clock.check() == nil)
            clock.advance(1)
        }
        clock.schedule.finish(clock.check()!, .success)
        clock.jitter = 0
        clock.advance(600)
        clock.schedule.finish(clock.check()!, .transient())
        precondition(clock.next == clock.time + 600)
        precondition(clock.schedule.retryUntil(window: clock.window) == nil)
        precondition(clock.check(manual: true) != nil)
    }

    private static func throttle() {
        let clock = Clock()
        clock.open()
        let deadline = clock.time + 86_400
        clock.schedule.finish(clock.check(manual: true)!, .transient(retryAfter: 86_400))
        precondition(clock.next == deadline)
        clock.schedule.close(window: clock.window)
        clock.open(retryUntil: deadline - 1)
        clock.advance(86_399)
        precondition(clock.schedule.retryUntil(window: clock.window) == deadline)
        precondition(clock.check(manual: true) == nil && clock.check() == nil)
        clock.advance(1)
        clock.schedule.finish(clock.check()!, .success)
        precondition(clock.schedule.retryUntil(window: clock.window) == nil)
        clock.open(retryUntil: clock.time + 60)
        clock.open()
        precondition(clock.check(manual: true) == nil)
        clock.advance(60)
        precondition(clock.check(manual: true) != nil)

        // A rate limit can arrive after switching projects. It belongs to
        // the old project even if that project has no open window left.
        let switched = Clock()
        switched.open("paper")
        let pending = switched.check(manual: true)!
        switched.open("notes")
        switched.schedule.finish(pending, .transient(retryAfter: 90))
        precondition(switched.schedule.retryUntil(window: switched.window) == nil)
        switched.advance(5)
        switched.schedule.finish(switched.check()!, .success)
        switched.open("paper")
        precondition(switched.schedule.retryUntil(window: switched.window) == switched.schedule.time + 85)
        precondition(switched.check(manual: true) == nil)
        switched.schedule.close(window: switched.window)
        switched.advance(3600)
        switched.open("paper")
        precondition(switched.next == switched.schedule.time + 5)
    }

    private static func reviewAndPermissions() {
        let clock = Clock()
        clock.open()
        clock.advance(5)
        clock.schedule.finish(clock.check()!, .blocked)
        clock.advance(3600)
        precondition(clock.check() == nil)
        clock.open(blocked: true)
        clock.schedule.finish(clock.check(manual: true)!, .paused)
        clock.advance(3600)
        precondition(clock.check() == nil && clock.check(manual: true) == nil)
        clock.open(paused: true)
        precondition(clock.next == nil)
        clock.open(paused: false)
        clock.advance(5)
        precondition(clock.check() != nil)
    }
}
#endif
