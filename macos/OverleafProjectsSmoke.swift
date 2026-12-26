#if INSITUTEX_SMOKE && INSITUTEX_OVERLEAF
import AppKit
import WebKit

// The manual menus and secure prompts run against two local Git fixtures.
// The smoke build substitutes an in-memory Keychain and the offline worker.
@MainActor func checkOverleafProjects(_ editor: Editor) async throws {
    guard editorPort == 18772, let directory = ProcessInfo.processInfo.environment["INSITUTEX_TEST_STORE"],
          FileManager.default.fileExists(atPath: directory + "/DEMO") else {
        throw LaunchError("Run the project check with macos/test-overleaf-projects.py.")
    }
    let sync = editor.overleaf
    let ids = ["0123456789abcdef01234567", "0123456789abcdef01234568"]
    let names = ["Catalysis", "Spectroscopy"]
    var target = 0, trusts = 0, credentials = 0, closes = 0, warnings = 0, picks = 0
    var problem: String?
    sync.panels.testResponse = { alert in
        let views = (alert.accessoryView as? NSStackView)?.arrangedSubviews ?? []
        let title = alert.messageText
        if title == "Open from Overleaf", let field = alert.window.initialFirstResponder as? NSTextField {
            let prefix = target == 0 ? "https://www.overleaf.com/project/" : "https://git.overleaf.com/"
            field.stringValue = prefix + ids[target]
        } else if let field = alert.window.initialFirstResponder as? NSSecureTextField {
            if !alert.informativeText.contains(ids[target]) || !field.stringValue.isEmpty {
                problem = "Unexpected project or prefilled token"
            }
            credentials += 1
            field.stringValue = "synthetic-project-secret-" + String(target)
        } else if title == "Saved Overleaf Projects" {
            guard let popup = views.compactMap({ $0 as? NSPopUpButton }).first,
                  let index = popup.itemTitles.firstIndex(where: {
                      $0.contains(ids[target].suffix(8)) && $0.contains(names[target])
                  }) else {
                problem = "Missing saved project label or ID"
                return .alertSecondButtonReturn
            }
            popup.selectItem(at: index)
            picks += 1
        } else if title.hasPrefix("Trust and open") {
            guard let field = views.compactMap({ $0 as? NSTextField }).first(where: {
                $0.placeholderString == "Project name on this Mac"
            }), let popup = views.last as? NSPopUpButton, popup.titleOfSelectedItem == "main.tex" else {
                problem = "Missing project name or root picker"
                return .alertSecondButtonReturn
            }
            field.stringValue = names[target]
            trusts += 1
        } else if title.hasPrefix("Changes are waiting") {
            closes += 1
            return .alertSecondButtonReturn // Keep this edit local across the switch.
        } else if title.hasPrefix("Allow sending") {
            if !alert.informativeText.contains("tracked changes") { problem = "Missing review warning" }
            warnings += 1
        } else if title != "Check the destination" && !title.hasPrefix("Disconnect") {
            problem = "Unexpected panel " + title
            return .alertSecondButtonReturn
        }
        return .alertFirstButtonReturn
    }

    func require(_ ok: Bool, _ detail: String) throws {
        if !ok { throw LaunchError("Project check failed at " + detail) }
    }
    func ready(_ condition: String) async throws {
        for _ in 0..<600 {
            if let problem { throw LaunchError(problem) }
            if let code = sync.testError { throw LaunchError("Unexpected project error " + code) }
            if editor.ready, !sync.busy, try await editor.web.evaluateJavaScript("""
                document.body.dataset.state==='ready' && rendered===revision && !inFlight &&
                !document.body.inert && !!(\(condition))
                """) as? Bool == true { return }
            try await Task.sleep(nanoseconds: 60_000_000)
        }
        throw LaunchError("Timed out at \(condition) (\(editor.window.subtitle))")
    }
    func menu(_ name: String) throws -> NSMenu {
        guard let group = NSApp.mainMenu?.item(withTitle: name)?.submenu else { throw LaunchError("Missing " + name) }
        group.update()
        return group
    }
    func choose(_ title: String, _ name: String = "Overleaf", wait condition: String) async throws {
        let group = try menu(name)
        guard let item = group.item(withTitle: title), item.isEnabled else { throw LaunchError("Unavailable " + title) }
        group.performActionForItem(at: group.index(of: item))
        try await ready(condition)
    }
    func js(_ code: String) async throws {
        _ = try await editor.web.evaluateJavaScript(code + "; true")
    }
    let note = "!!pages.querySelector('.comment[data-file=\"chapters/a.tex\"]')"
    let firstEdit = "doc.name==='chapters/a.tex' && doc.source.includes('orange') && $('spacing').value==='2' && " + note
    let picker = "Saved Overleaf Projects…"
    let fits = """
        $('zoom').value==='width' && canvas.clientWidth>0 && canvas.scrollWidth===canvas.clientWidth &&
        pages.querySelector('.page > img')?.clientWidth===canvas.clientWidth
        """
    try await ready("sample && doc.name==='sample.tex' && " + fits)
    try await js("$('zoom').value='100'; $('zoom').dispatchEvent(new Event('change'))")
    try await ready("pages.clientWidth===820")
    try await choose("Zoom In", "View", wait: "pages.clientWidth===902")
    try await choose("Zoom Out", "View", wait: "pages.clientWidth===820")
    try await choose("Toggle LaTeX Source", "View", wait: "!$('sourcePanel').hidden && pages.clientWidth===820")
    try await choose("Page Width", "View", wait: fits)
    try await choose("Toggle LaTeX Source", "View", wait: "$('sourcePanel').hidden && " + fits)
    print("Passed default Page Width, fixed zoom, native zoom controls and source pane resizing.")
    let actions = try menu("Overleaf")
    try require(!actions.items.contains { $0.title.contains("Automatic") || $0.title.contains("Simulat") },
                "manual menus")

    try await choose("Open from Overleaf…", "File", wait: "doc.source.includes('Shared measurements') && " + note)
    let first = editor.project?.id
    try require(first != nil && credentials == 1 && trusts == 1, "first import")
    try await js("""
        activateFile('chapters/a.tex');
        $('spacing').value='2';
        $('spacing').dispatchEvent(new Event('change'))
        """)
    try await ready("doc.name==='chapters/a.tex' && $('spacing').value==='2'")
    try await js("change(doc.source.replace('blue','orange'))")
    try await ready(firstEdit + " && window.localProject.pending()")
    target = 1
    try await choose("Open from Overleaf…", "File", wait: "doc.source.includes('Second manuscript') && " + note)
    let second = editor.project?.id
    try require(second != nil && first != second && credentials == 2 && trusts == 2 && closes == 1 && warnings == 0,
                "independent imports and unsent first edit")
    try await js("""
        activateFile('chapters/a.tex');
        panel(true);
        input.value=input.value.replace('blue','amber');
        input.dispatchEvent(new Event('input'))
        """)
    try await ready("draft() && doc.source.includes('blue') && input.value.includes('amber')")
    target = 0
    try await choose(picker, "File", wait: firstEdit + " && !draft() && window.localProject.pending()")
    try require(editor.project?.id == first && credentials == 2, "return to first project")
    var blockedSwitch = false
    sync.testBeforeReply = {
        let file = try menu("File")
        blockedSwitch = [picker, "Open from Overleaf…", "Return to Local Editor"].allSatisfy {
            file.item(withTitle: $0)?.isEnabled == false
        }
    }
    try await choose("Sync Now", wait: firstEdit + " && !window.localProject.pending()")
    try require(blockedSwitch && warnings == 1 && credentials == 2, "exclusive first send")
    print("Passed two project imports, local labels, unsent edits, nested comment, spacing and first manual send.")

    target = 1
    try await choose(picker, "File", wait: "draft() && doc.source.includes('blue') && input.value.includes('amber')")
    try require(editor.project?.id == second && credentials == 2, "draft recovery in second project")
    try await js("$('applySource').click()")
    try await ready("!draft() && doc.source.includes('amber') && window.localProject.pending()")
    try await choose("Sync Now", wait: "doc.source.includes('amber') && !window.localProject.pending()")
    try require(warnings == 2 && credentials == 2, "separate second project consent")
    try await choose("Disconnect…", wait: "doc.source.includes('amber')")
    try await js("change(doc.source.replace('amber','violet'))")
    try await ready("doc.source.includes('violet') && !window.localProject.dirty()")
    target = 0
    try await choose(picker, "File", wait: firstEdit)
    try await choose("Sync Now", wait: firstEdit)
    try require(editor.project?.id == first && warnings == 2 && credentials == 2, "first session after disconnect")
    target = 1
    try await choose(picker, "File", wait: "doc.source.includes('violet') && " + note)
    let disabled = try menu("Overleaf").item(withTitle: "Sync Now")?.isEnabled == false
    try require(editor.project?.id == second && disabled && editor.window.subtitle.contains("Disconnected"),
                "disconnected second copy")
    try require(picks == 4 && credentials == 2 && trusts == 2 && closes == 1 && sync.testBackgroundRequests == 0,
                "local switches without credentials, unsolicited sends or timers")
    print("Passed draft recovery, separate send approvals, no-op repeat, disconnect and local-only reopen.")

    // Reuse only the disconnected copy. Its existing \\todo[inline] call must
    // still execute the custom macro and pass it the original optional argument.
    let customTodo = #"String.raw`\newcommand{\todo}[2][default]{\gdef\OriginalOption{#1}\textbf{#2}}`"#
    try await js(#"""
        (() => {
            const files={...doc.project.files};
            const check=String.raw`\AtEndDocument{\def\ExpectedOption{inline}\ifx\OriginalOption\ExpectedOption\else\errmessage{Original todo lost}\fi}`;
            files['main.tex']=files['main.tex'].replace('\\usepackage{todonotes}',\#(customTodo)+'\r\n'+check);
            change(doc.source,{offset:doc.source.indexOf('solution')},doc.name,undefined,{...doc.project,files});
        })()
        """#)
    let original = #"""
        doc.name==='chapters/a.tex' && doc.project.files['main.tex'].includes(\#(customTodo)) &&
        doc.source.includes('violet.\\todo[inline]{Check units.}') && !window.localProject.dirty()
        """#
    let withoutNote = original + " && !pages.querySelector('.comment') && doc.cursor?.offset===doc.source.indexOf('solution')"
    try await ready(withoutNote)
    try await choose("Comment…", "Insert", wait: "$('commentDialog').open")
    try await js("""
        $('commentInput').value='Verify result.';
        $('commentInput').dispatchEvent(new Event('input',{bubbles:true}));
        $('commentApply').click()
        """)
    try await ready(original + " && " + note + #"""
         && !$('commentDialog').open && pages.querySelectorAll('.comment').length===1 &&
        doc.source.includes('\\InSituTodo{Verify result.}solution') &&
        Number(pages.querySelector('.comment').dataset.source)===doc.source.indexOf('Verify result.')
        """#)
    try await choose("Undo", "Edit", wait: withoutNote)
    try await choose("Undo", "Edit", wait: note + " && !window.localProject.dirty() && !undoStack.length")
    print("Passed native Comment in a nested chapter with a custom optional todo, local save and undo.")

    // Use the native Paste bridge with a synthetic string so the system
    // pasteboard is untouched. The final underscore must occupy one caret step.
    try await js("""
        doc.cursor=anchor(doc.source.indexOf('solution'));
        window.pageTeXDesktop.command('paste','(ABC: not sure) 50% & $5_')
        """)
    let atSolution = "Number(pages.querySelector('.caret')?.dataset.offset)===doc.source.indexOf('solution')"
    try await ready(#"""
        doc.name==='chapters/a.tex' && doc.source.includes('(ABC: not sure) 50\\% \\& \\$5\\_solution') &&
        !window.localProject.dirty() &&
        """# + atSolution)
    try await js("dispatchKey('ArrowLeft')")
    try await ready(#"Number(pages.querySelector('.caret')?.dataset.offset)===doc.source.indexOf('\\_solution')"#)
    try await choose("Undo", "Edit", wait: note + " && !window.localProject.dirty() && !undoStack.length && " + atSolution)
    print("Passed nested plain text paste, literal parentheses, escaped symbols, caret movement and undo.")

    // Both occurrences of "was" are in the disconnected chapter. Exercise
    // native commands with the Find field focused and no source changes.
    try await choose("Find…", "Edit", wait: "document.activeElement===$('findQuery')")
    try await js("""
        $('findQuery').value='was';
        $('findQuery').dispatchEvent(new Event('input',{bubbles:true}))
        """)
    let found = "pages.querySelector('.page .findCurrent') && ['1 of 2','2 of 2'].includes($('findCount').textContent)"
    try await ready(found)
    let firstMatch = try await editor.web.evaluateJavaScript("$('findCount').textContent") as? String
    let count = firstMatch == "1 of 2" ? 1 : 2
    try await choose("Find Next", "Edit", wait: found + " && $('findCount').textContent==='\(3-count) of 2'")
    try await choose("Find Previous", "Edit", wait: found + " && $('findCount').textContent==='\(count) of 2'")
    try await js("$('findClose').click()")
    try await ready("!pages.querySelector('.findCurrent') && !window.localProject.dirty() && !undoStack.length")
    print("Passed native Find, Find Next and Find Previous without changing the chapter.")

    // Both operations must each make one undoable edit in the disconnected
    // chapter. Close the bar before Undo so it targets the manuscript.
    guard let chapter = try await editor.web.evaluateJavaScript("JSON.stringify(doc.source)") as? String else {
        throw LaunchError("Missing chapter before Find and Replace")
    }
    for (button, method) in [("replaceOne", "replace"), ("replaceAll", "replaceAll")] {
        try await choose("Find and Replace…", "Edit", wait: "$('replaceQuery').getClientRects().length>0")
        try await js("""
            $('findQuery').value='was';
            $('findQuery').dispatchEvent(new Event('input',{bubbles:true}));
            $('replaceQuery').value='is';
            $('replaceQuery').dispatchEvent(new Event('input',{bubbles:true}))
            """)
        try await ready(found + " && $('findCount').textContent==='1 of 2' && !$('\(button)').disabled")
        try await js("$('\(button)').click()")
        try await ready("""
            doc.name==='chapters/a.tex' && doc.source===\(chapter).\(method)('was','is') &&
            undoStack.length===1 && !window.localProject.dirty()
            """)
        try await js("if (!$('findBar').hidden) $('findClose').click(); canvas.focus()")
        try await choose("Undo", "Edit", wait: """
            doc.source===\(chapter) && !undoStack.length && !window.localProject.dirty()
            """)
    }
    print("Passed native Find and Replace, single and all replacements, local save and exact undo.")
}
#endif
