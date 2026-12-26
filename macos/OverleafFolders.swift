#if INSITUTEX_OVERLEAF
import AppKit

// Only the Mac UI chooses storage locations. No folder or preference is
// round-tripped through the document or its scripts.
@MainActor
enum OverleafFolders {
    private static let key = "InSituTeXOverleafProjectsFolder"
    static var defaultParent: String {
        #if INSITUTEX_SMOKE
        return ProcessInfo.processInfo.environment["INSITUTEX_TEST_FOLDERS"] ?? ""
        #elseif INSITUTEX_BUNDLED
        return NSHomeDirectory() + "/Documents/Overleaf"
        #else
        return NSHomeDirectory() + "/Documents/Overleaf Development"
        #endif
    }

    static var preference: String {
        get {
            #if INSITUTEX_SMOKE
            return ""
            #else
            return UserDefaults.standard.string(forKey: key) ?? ""
            #endif
        }
        set {
            #if !INSITUTEX_SMOKE
            UserDefaults.standard.set(newValue.isEmpty ? nil : newValue, forKey: key)
            #endif
        }
    }

    static var parent: String { preference.isEmpty ? defaultParent : preference }

    static func validate(_ raw: String) throws -> String {
        let value = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        if value.isEmpty { return "" }
        let path = (value as NSString).expandingTildeInPath
        guard path.hasPrefix("/"), path != "/",
              !path.contains(where: { $0.isNewline }),
              (try? URL(fileURLWithPath: path).resourceValues(forKeys: [.isDirectoryKey]).isDirectory) == true,
              FileManager.default.isWritableFile(atPath: path) else {
            throw LaunchError("Choose a writable Overleaf projects folder or clear the field to use the default.")
        }
        return path
    }
}

// Directory notifications alone miss writes to existing files. Watch
// descendants, atomic saves and moves with filesystem events. Events are
// only hints. The native worker compares content and checks again at save.
@MainActor
final class FolderWatch: NSObject {
    private final class Callback {
        let notify: @MainActor () -> Void
        init(_ notify: @escaping @MainActor () -> Void) { self.notify = notify }
    }
    private var stream: FSEventStreamRef?
    private let callback: Callback
    private var fallback: Timer?

    init(path: String, notify: @escaping @MainActor () -> Void) {
        callback = Callback(notify)
        super.init()
        NotificationCenter.default.addObserver(self, selector: #selector(check),
            name: NSApplication.didBecomeActiveNotification, object: nil)
        // Keep the callback alive until Core Services releases its context,
        // even if the user switched projects with a notification in flight.
        var context = FSEventStreamContext(version: 0,
            info: Unmanaged.passUnretained(callback).toOpaque(),
            retain: { _ = Unmanaged<Callback>.fromOpaque($0!).retain(); return $0 },
            release: { Unmanaged<Callback>.fromOpaque($0!).release() }, copyDescription: nil)
        let flags = FSEventStreamCreateFlags(kFSEventStreamCreateFlagWatchRoot | kFSEventStreamCreateFlagFileEvents)
        guard let stream = FSEventStreamCreate(nil, { _, context, _, _, _, _ in
            guard let context else { return }
            let callback = Unmanaged<Callback>.fromOpaque(context).takeUnretainedValue()
            MainActor.assumeIsolated { callback.notify() }
        }, &context, [path] as CFArray, FSEventStreamEventId(kFSEventStreamEventIdSinceNow), 0.65, flags)
        else { poll(); return }
        self.stream = stream
        FSEventStreamSetDispatchQueue(stream, .main)
        if !FSEventStreamStart(stream) {
            FSEventStreamInvalidate(stream)
            FSEventStreamRelease(stream)
            self.stream = nil
            poll()
        }
    }

    @objc private func check() { callback.notify() }

    private func poll() {
        fallback = Timer.scheduledTimer(timeInterval: 12, target: self, selector: #selector(check),
                                        userInfo: nil, repeats: true)
    }

    func stop() {
        NotificationCenter.default.removeObserver(self)
        fallback?.invalidate()
        fallback = nil
        if let stream {
            FSEventStreamStop(stream)
            FSEventStreamInvalidate(stream)
            FSEventStreamRelease(stream)
        }
        stream = nil
    }
}
#endif
