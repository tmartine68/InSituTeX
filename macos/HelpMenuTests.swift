// xcrun swiftc macos/{HelpMenu,HelpMenuTests}.swift -o .local/help-tests && .local/help-tests
import AppKit

@main
private struct HelpMenuTests {
    @MainActor static func main() {
        _ = NSApplication.shared
        var opened = [String]()
        let menu = HelpMenu { opened.append($0.absoluteString); return true }
        precondition(menu.title == "Help")
        let expected = [
            ("Report a Bug", "/issues/new?template=bug_report.yml"),
            ("Suggest a Feature", "/issues/new?template=feature_request.yml"),
            ("View Known Issues", "/issues"),
            ("GitHub Discussions", "/discussions")
        ]
        menu.update()
        precondition(menu.items.map(\.title) == expected.map { $0.0 })
        for (index, destination) in expected.enumerated() {
            let item = menu.items[index]
            precondition(item.isEnabled && item.keyEquivalent.isEmpty)
            menu.performActionForItem(at: index)
            precondition(opened.count == index + 1)
            precondition(opened[index] == "https://github.com/tmartine68/InSituTeX" + destination.1)
        }
        print("Passed all four native Help commands without opening a browser.")
    }
}
