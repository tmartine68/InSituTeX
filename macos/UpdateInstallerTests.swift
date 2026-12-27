#if UPDATE_INSTALLER_TESTS
import Foundation
import CryptoKit
import Security

// Supply an older signed release app, a newer release's saved GitHub JSON
// and its signed disk image. Only operate on disposable copies. Link this
// fixture in place of the network transfer when running the offline suite.
enum UpdateDownload {
    static func fetch(_ release: AppRelease, to destination: URL) async throws {
        let disk = URL(fileURLWithPath: CommandLine.arguments[3])
        let body = try Data(contentsOf: disk)
        let hash = SHA256.hash(data: body).map { String(format: "%02x", $0) }.joined()
        precondition(hash == release.digest && body.count == release.size)
        try body.write(to: destination, options: .withoutOverwriting)
    }
}

@main
struct UpdateInstallerTests {
    static func main() async throws {
        let files = FileManager.default
        let args = CommandLine.arguments
        precondition(args.count == 4, "Expected old app, new release JSON and new DMG")
        let source = URL(fileURLWithPath: args[1])
        let metadata = try Data(contentsOf: URL(fileURLWithPath: args[2]))
        let dir = URL(fileURLWithPath: files.currentDirectoryPath).appendingPathComponent(".local/" + UUID().uuidString)
        let target = dir.appendingPathComponent("In Situ TeX.app")
        let backups = dir.appendingPathComponent("Previous Versions")
        try files.createDirectory(at: dir, withIntermediateDirectories: true)
        defer { try? files.removeItem(at: dir) }
        try files.copyItem(at: source, to: target)
        var signed: SecStaticCode?
        var details: CFDictionary?
        guard SecStaticCodeCreateWithPath(target as CFURL, [], &signed) == errSecSuccess, let signed,
              SecCodeCopySigningInformation(signed, SecCSFlags(rawValue: kSecCSSigningInformation), &details) == errSecSuccess,
              let team = (details as? [String: Any])?[kSecCodeInfoTeamIdentifier as String] as? String,
              let info = Bundle(url: target)?.infoDictionary,
              let version = info["CFBundleShortVersionString"] as? String,
              let build = Int(info["CFBundleVersion"] as? String ?? "") else { fatalError("Unexpected fixtures") }
        let preview = info["InSituTeXSourceURL"] != nil
        guard let release = try UpdateFeed.parse(metadata, current: version, preview: preview) else {
            fatalError("Expected a newer release")
        }

        func fileID(_ url: URL) throws -> UInt64 {
            let attrs = try files.attributesOfItem(atPath: url.path)
            return attrs[.systemFileNumber] as! UInt64
        }
        func staged() throws -> URL {
            let entries = try files.contentsOfDirectory(at: backups, includingPropertiesForKeys: nil)
            precondition(entries.count == 1)
            return entries[0].appendingPathComponent("In Situ TeX.app")
        }
        let original = try fileID(target)
        precondition(UpdateInstaller.supported("26.0") && !UpdateInstaller.supported("10000.0") &&
                     !UpdateInstaller.supported("26.bad") && !UpdateInstaller.supported("26..0"))
        let wrong = try UpdateInstaller(target: target, version: version, build: build, team: "0000000000", preview: preview)
        do {
            _ = try await wrong.prepare(release, backups: backups)
            fatalError("Accepted a different developer")
        } catch UpdateInstaller.Failure.untrusted {}
        let installer = try UpdateInstaller(target: target, version: version, build: build, team: team, preview: preview)
        let first = try await installer.prepare(release, backups: backups)
        let changed = try staged().appendingPathComponent("Contents/Resources/desktop.js")
        try Data("// modified".utf8).write(to: changed, options: .atomic)
        do {
            try first.install()
            fatalError("Accepted a modified staged app")
        } catch UpdateInstaller.Failure.untrusted {}
        first.cancel()
        let entries = try files.contentsOfDirectory(atPath: backups.path)
        precondition(entries.isEmpty)
        let next = try await installer.prepare(release, backups: backups)
        let incoming = try fileID(staged())
        let displaced = dir.appendingPathComponent("Moved.app")
        try files.moveItem(at: target, to: displaced)
        try files.copyItem(at: source, to: target)
        do {
            try next.install()
            fatalError("Overwrote an external replacement")
        } catch UpdateInstaller.Failure.changed {}
        try files.moveItem(at: target, to: dir.appendingPathComponent("Other.app"))
        try files.moveItem(at: displaced, to: target)
        try next.install()
        next.cancel()
        let installed = try fileID(target), backup = try fileID(staged())
        precondition(installed == incoming && backup == original)
        print("Passed developer, compatibility, tamper, cancellation, external change, atomic installation and original backup checks.")
    }
}
#endif
