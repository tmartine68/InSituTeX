import AppKit

@MainActor
final class HelpMenu: NSMenu {
    static let repository = "https://github.com/tmartine68/InSituTeX"
    // Only these fixed links leave the app. No document, paths or diagnostics.
    private static let destinations: [(title: String, path: String)] = [
        ("Report a Bug", "/issues/new?template=bug_report.yml"),
        ("Suggest a Feature", "/issues/new?template=feature_request.yml"),
        ("View Known Issues", "/issues"),
        ("GitHub Discussions", "/discussions")
    ]
    private let openLink: (URL) -> Bool

    init(openLink: @escaping (URL) -> Bool = { NSWorkspace.shared.open($0) }) {
        self.openLink = openLink
        super.init(title: "Help")
        for (index, destination) in Self.destinations.enumerated() {
            let item = addItem(withTitle: destination.title, action: #selector(openFeedback), keyEquivalent: "")
            item.tag = index
            item.target = self
        }
    }

    @available(*, unavailable)
    required init(coder: NSCoder) { fatalError() }

    @objc private func openFeedback(_ sender: NSMenuItem) {
        guard Self.destinations.indices.contains(sender.tag),
              let url = URL(string: Self.repository + Self.destinations[sender.tag].path) else { return }
        if !openLink(url) {
            let alert = NSAlert()
            alert.messageText = "Couldn’t open GitHub in your browser"
            alert.informativeText = url.absoluteString
            alert.addButton(withTitle: "OK")
            alert.addButton(withTitle: "Copy Link")
            if alert.runModal() == .alertSecondButtonReturn {
                NSPasteboard.general.clearContents()
                NSPasteboard.general.setString(url.absoluteString, forType: .string)
            }
        }
    }
}
