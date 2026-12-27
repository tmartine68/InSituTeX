import Foundation
import Security

// Only the native updater can prepare a replacement. No filenames, commands
// or signing policies come from the web view or the release notes.
struct UpdateInstaller {
    enum Failure: Error {
        case untrusted, incompatible, unavailable, changed
    }

    private static let appID = "io.github.tmartine68.InSituTeX"
    private let target: URL
    private let team: String
    private let version: String
    private let preview: Bool
    private let build: Int
    private let original: FileID

    private struct FileID: Equatable {
        let device: dev_t
        let inode: ino_t

        init(_ folder: URL) throws {
            var info = stat()
            guard lstat(folder.path, &info) == 0, info.st_mode & S_IFMT == S_IFDIR else {
                throw Failure.changed
            }
            device = info.st_dev
            inode = info.st_ino
        }
    }

    // Bind the update to the identity of the running, signed application.
    static func running() throws -> UpdateInstaller {
        var code: SecCode?
        var signed: SecStaticCode?
        var info: CFDictionary?
        guard SecCodeCopySelf([], &code) == errSecSuccess, let code,
              SecCodeCopyStaticCode(code, [], &signed) == errSecSuccess, let signed,
              SecCodeCopySigningInformation(signed, SecCSFlags(rawValue: kSecCSSigningInformation), &info) == errSecSuccess,
              let team = (info as? [String: Any])?[kSecCodeInfoTeamIdentifier as String] as? String,
              let version = Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String,
              let build = Bundle.main.object(forInfoDictionaryKey: "CFBundleVersion") as? String,
              let number = Int(build), Bundle.main.bundleIdentifier == appID else { throw Failure.unavailable }
        let preview = Bundle.main.object(forInfoDictionaryKey: "InSituTeXSourceURL") != nil
        return try UpdateInstaller(target: Bundle.main.bundleURL, version: version, build: number, team: team, preview: preview)
    }

    init(target: URL, version: String, build: Int, team: String, preview: Bool = false) throws {
        guard team.utf8.count == 10, team.utf8.allSatisfy({ (65...90).contains($0) || (48...57).contains($0) }),
              target.pathExtension == "app", !target.path.contains("/AppTranslocation/"),
              FileManager.default.isWritableFile(atPath: target.deletingLastPathComponent().path),
              try target.resourceValues(forKeys: [.volumeIsReadOnlyKey]).volumeIsReadOnly == false
        else { throw Failure.unavailable }
        original = try FileID(target)
        self.target = target
        self.version = version
        self.preview = preview
        self.build = build
        self.team = team
    }

    private func run(_ executable: String, _ args: [String], failure: Failure = .unavailable) throws {
        let process = Process()
        process.executableURL = URL(fileURLWithPath: executable)
        process.arguments = args
        process.standardInput = FileHandle.nullDevice
        process.standardOutput = FileHandle.nullDevice
        process.standardError = FileHandle.nullDevice
        let complete = DispatchSemaphore(value: 0)
        process.terminationHandler = { _ in complete.signal() }
        try process.run()
        if complete.wait(timeout: .now() + 30) == .timedOut {
            if process.isRunning { process.terminate() }
            throw failure
        }
        guard process.terminationStatus == 0 else { throw failure }
    }

    private func verify(_ url: URL, app: Bool) throws {
        // Developer ID Application, matching team, Apple notarization. Validate
        // the enclosing disk before mounting it and the copied app separately.
        var rule = "anchor apple generic and certificate 1[field.1.2.840.113635.100.6.2.6] exists " +
                   "and certificate leaf[field.1.2.840.113635.100.6.1.13] exists " +
                   "and certificate leaf[subject.OU] = \"\(team)\" and notarized"
        if app { rule += " and identifier \"\(Self.appID)\"" }
        var args = ["--verify", "--strict", "-R=" + rule]
        if app { args.append("--deep") }
        try run("/usr/bin/codesign", args + [url.path], failure: .untrusted)
    }

    private func checkApp(_ url: URL, version: String, current: Bool) throws {
        _ = try FileID(url)
        try verify(url, app: true)
        let data = try Data(contentsOf: url.appendingPathComponent("Contents/Info.plist"))
        guard let info = try PropertyListSerialization.propertyList(from: data, format: nil) as? [String: Any],
              info["CFBundleIdentifier"] as? String == Self.appID,
              info["CFBundleShortVersionString"] as? String == version,
              (info["InSituTeXSourceURL"] != nil) == (current && preview),
              let number = info["CFBundleVersion"] as? String, let value = Int(number),
              current ? value == build : value > build else { throw Failure.changed }
        guard let minimum = info["LSMinimumSystemVersion"] as? String,
              Self.supported(minimum) else { throw Failure.incompatible }
    }

    static func supported(_ minimum: String) -> Bool {
        let parts = minimum.split(separator: ".", omittingEmptySubsequences: false)
        let numbers = parts.compactMap { Int($0) }
        guard (1...3).contains(parts.count), numbers.count == parts.count,
              numbers.allSatisfy({ $0 >= 0 }) else { return false }
        let os = numbers + [0, 0]
        return ProcessInfo.processInfo.isOperatingSystemAtLeast(
            .init(majorVersion: os[0], minorVersion: os[1], patchVersion: os[2]))
    }

    private func copyApp(from disk: URL, to candidate: URL) throws {
        try verify(disk, app: false)
        try Task.checkCancellation()
        let files = FileManager.default
        let mount = files.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try files.createDirectory(at: mount, withIntermediateDirectories: false, attributes: [.posixPermissions: 0o700])
        defer { rmdir(mount.path) }
        do {
            try run("/usr/bin/hdiutil", ["attach", "-readonly", "-nobrowse", "-noautoopen",
                                        "-mountpoint", mount.path, disk.path])
            try Task.checkCancellation()
            // The installer also contains an Applications shortcut. Only
            // copy the app itself and never traverse the mount point.
            let source = mount.appendingPathComponent("In Situ TeX.app")
            _ = try FileID(source)
            try run("/usr/bin/ditto", [source.path, candidate.path])
        } catch {
            try? run("/usr/bin/hdiutil", ["detach", mount.path])
            throw error
        }
        try run("/usr/bin/hdiutil", ["detach", mount.path])
    }

    func prepare(_ release: AppRelease, backups: URL) async throws -> Pending {
        guard UpdateFeed.isNewer(release.version, than: version) ||
              (preview && release.version == version) else { throw Failure.changed }
        try checkApp(target, version: version, current: true)
        let files = FileManager.default
        let folder = backups.appendingPathComponent("In Situ TeX \(version) (\(build)) - \(UUID().uuidString)")
        try files.createDirectory(at: folder, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
        let disk = folder.appendingPathComponent(release.download.lastPathComponent)
        let candidate = folder.appendingPathComponent("In Situ TeX.app")
        do {
            guard try FileID(folder).device == original.device else { throw Failure.unavailable }
            try Task.checkCancellation()
            try await UpdateDownload.fetch(release, to: disk)
            try copyApp(from: disk, to: candidate)
            try files.removeItem(at: disk)
            try Task.checkCancellation()
            try checkApp(candidate, version: release.version, current: false)
            try run("/usr/sbin/spctl", ["--assess", "--type", "execute", candidate.path], failure: .untrusted)
            try Task.checkCancellation()
            return try Pending(installer: self, candidate: candidate, release: release)
        } catch {
            try? files.removeItem(at: folder)
            throw error
        }
    }

    struct Pending {
        let release: AppRelease
        private let installer: UpdateInstaller
        private let candidate: URL
        private let replacement: FileID

        fileprivate init(installer: UpdateInstaller, candidate: URL, release: AppRelease) throws {
            self.installer = installer
            self.candidate = candidate
            self.release = release
            replacement = try FileID(candidate)
        }

        func cancel() {
            // After a successful exchange this path holds the original app.
            guard (try? FileID(candidate)) == replacement else { return }
            try? FileManager.default.removeItem(at: candidate)
            rmdir(candidate.deletingLastPathComponent().path)
        }

        // Called only from applicationWillTerminate, after normal document
        // and project close handling. Never write into a running executable.
        func install() throws {
            let target = installer.target
            try installer.checkApp(target, version: installer.version, current: true)
            try installer.checkApp(candidate, version: release.version, current: false)
            guard try FileID(target) == installer.original, try FileID(candidate) == replacement else {
                throw Failure.changed
            }
            guard renamex_np(target.path, candidate.path, UInt32(RENAME_SWAP)) == 0 else {
                throw Failure.unavailable
            }
        }
    }
}
