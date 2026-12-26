#if INSITUTEX_SMOKE && INSITUTEX_OVERLEAF
import AppKit
import WebKit

// The live menus and secure prompts run against two local Git fixtures.
// The smoke build substitutes an in-memory Keychain and the offline worker.
@MainActor func checkOverleafProjects(_ editor: Editor) async throws {
    guard editorPort == 18772, let directory = ProcessInfo.processInfo.environment["INSITUTEX_TEST_STORE"],
          FileManager.default.fileExists(atPath: directory + "/DEMO") else {
        throw LaunchError("Run the project check with macos/test-overleaf-projects.py.")
    }
    let sync = editor.overleaf
    let ids = ["0123456789abcdef01234567", "0123456789abcdef01234568"]
    let names = ["Catalysis", "Spectroscopy"]
    let parent = URL(fileURLWithPath: directory).deletingLastPathComponent()
    let custom = parent.appendingPathComponent("Selected Location")
    let moved = parent.appendingPathComponent("Relocated")
    var selection = custom
    var reveal: URL?
    var folderReviews = 0
    sync.testChooseFolder = { selection.path }
    sync.testReveal = { reveal = $0 }
    var target = 0, trusts = 0, credentials = 0, closes = 0, warnings = 0, picks = 0
    var consents = 0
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
            if target == 1 {
                guard let choice = views.compactMap({ $0 as? NSButton }).first else {
                    problem = "Missing custom folder option"
                    return .alertSecondButtonReturn
                }
                choice.state = .on
            }
            trusts += 1
        } else if title.hasPrefix("Reload changes made outside") {
            folderReviews += 1
            if folderReviews == 1 { return .alertSecondButtonReturn }
        } else if title.hasPrefix("Changes are waiting") {
            closes += 1
            return .alertSecondButtonReturn // Keep this edit local across the switch.
        } else if title.hasPrefix("Enable automatic sync") {
            guard let checkbox = views.first as? NSButton, checkbox.state == .off,
                  alert.buttons.first?.isEnabled == false, alert.informativeText.contains(ids[target]),
                  alert.informativeText.contains("tracked changes") else {
                problem = "Missing automatic consent or project warning"
                return .alertSecondButtonReturn
            }
            consents += 1
            if consents == 1 { return .alertSecondButtonReturn }
            checkbox.performClick(nil)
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
        let parent: NSMenu?
        switch name {
        case "Automatic Sync": parent = try menu("Overleaf")
        case "Line Spacing": parent = try menu("View")
        default: parent = NSApp.mainMenu
        }
        guard let group = parent?.item(withTitle: name)?.submenu else { throw LaunchError("Missing " + name) }
        group.update()
        return group
    }
    func scheduleIs(_ expected: String) throws {
        let options = try menu("Automatic Sync")
        try require(options.items.filter { $0.state == .on }.map(\.title) == [expected], "schedule " + expected)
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
    try require(!actions.items.contains { $0.title.contains("Simulat") }, "no simulator commands")
    sync.testFocus = true
    sync.advanceForTest(0)

    try await choose("Open from Overleaf…", "File", wait: "doc.source.includes('Shared measurements') && " + note)
    try await choose("Show in Finder", "File", wait: note)
    try require(reveal?.path == OverleafFolders.defaultParent + "/" + names[0], "default project location")
    let first = editor.project?.id
    try require(first != nil && credentials == 1 && trusts == 1, "first import")
    try scheduleIs("Off")
    try await choose("Every 10 Minutes", "Automatic Sync", wait: note)
    try scheduleIs("Off")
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
    try await choose("Every 30 Minutes", "Automatic Sync", wait: firstEdit)
    try scheduleIs("Every 30 Minutes")
    print("Passed two project imports, local labels, unsent edits, nested comment, spacing and first manual send.")

    target = 1
    try await choose(picker, "File", wait: "draft() && doc.source.includes('blue') && input.value.includes('amber')")
    try require(editor.project?.id == second && credentials == 2, "draft recovery in second project")
    try scheduleIs("Off")
    try await choose("Every 10 Minutes", "Automatic Sync", wait: "draft()")
    try scheduleIs("Every 10 Minutes")
    sync.advanceForTest(605)
    try await ready("draft()")
    try require(sync.testBackgroundRequests == 0, "no send during a source draft")
    try await js("$('applySource').click()")
    try await ready("!draft() && doc.source.includes('amber') && window.localProject.pending() && !window.localProject.dirty()")
    try await choose("Pause Sync", wait: note)
    try await Task.sleep(nanoseconds: 2_150_000_000)
    sync.advanceForTest(605)
    try await ready("window.localProject.pending()")
    try require(sync.testBackgroundRequests == 0, "paused with pending edits")
    try await choose("Resume Sync", wait: note)
    sync.advanceForTest(6)
    try await ready("doc.source.includes('amber') && !window.localProject.pending()")
    try require(consents == 3 && warnings == 1 && credentials == 2 && sync.testBackgroundRequests == 1,
                "automatic first send with separate project consent")
    sync.advanceForTest(590)
    try await ready(note)
    try require(sync.testBackgroundRequests == 1, "no early second send")
    sync.panels.clearSession("https://git.overleaf.com/" + ids[target])
    sync.advanceForTest(15)
    try await ready(note)
    try require(credentials == 2 && sync.testBackgroundRequests == 1 && editor.window.subtitle.contains("Token needed"),
                "no background prompts or sends after a session expires")
    try await choose("Pause Sync", wait: note)
    try await choose("Replace Token…", wait: note)
    try require(credentials == 3 && editor.window.subtitle.contains("Resume Sync"), "paused replacement")
    try await choose("Resume Sync", wait: note)
    sync.advanceForTest(605)
    try await ready(note)
    try require(sync.testBackgroundRequests == 1 && editor.window.subtitle.contains("Sync Now"),
                "replacement requires manual verification")
    try await choose("Sync Now", wait: note)
    try require(credentials == 3 && editor.window.subtitle.contains("Synced at"), "manual token recovery")
    print("Passed opt-in, draft deferral, pause, scheduled send, cadence and silent token recovery.")
    try await choose("Disconnect…", wait: "doc.source.includes('amber')")
    try await js("change(doc.source.replace('amber','violet'))")
    try await ready("doc.source.includes('violet') && !window.localProject.dirty()")
    target = 0
    try await choose(picker, "File", wait: firstEdit)
    try scheduleIs("Every 30 Minutes")
    try await choose("Off", "Automatic Sync", wait: firstEdit)
    try scheduleIs("Off")
    try await choose("Sync Now", wait: firstEdit)
    try require(editor.project?.id == first && warnings == 1 && credentials == 3, "first session after disconnect")
    target = 1
    try await choose(picker, "File", wait: "doc.source.includes('violet') && " + note)
    let disabled = try menu("Overleaf").item(withTitle: "Sync Now")?.isEnabled == false
    try require(editor.project?.id == second && disabled && editor.window.subtitle.contains("Disconnected"),
                "disconnected second copy")
    try scheduleIs("Off")
    try require(picks == 4 && credentials == 3 && trusts == 2 && closes == 1 && sync.testBackgroundRequests == 1,
                "no additional sends or prompts on local switches")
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

    // Use the disconnected fixture to exercise a class that overrides
    // preamble spacing. The chapter with the inline note stays active.
    try await js(#"""
        (() => {
            const files={...doc.project.files};
            files['main.tex']=files['main.tex']
                .replace('{article}','[journal=jctcce]{achemso}')
                .replace('\\maketitle\r\n','')
                .replace('\\begin{document}',[
                    '\\author{A. Author}','\\affiliation{Example Lab}','\\email{a@example.org}',
                    '\\onehalfspacing','\\begin{document}'
                ].join('\r\n'));
            change(doc.source,null,doc.name,undefined,{...doc.project,files});
        })()
        """#)
    let chapterReady = note + " && !window.localProject.dirty() && doc.source===" + chapter
    let legacy = chapterReady + #"""
         && $('spacing').value==='original' && undoStack.length===1 &&
        doc.project.files['main.tex'].includes('\\onehalfspacing\r\n\\begin{document}')
        """#
    try await ready(legacy)
    let spaced = chapterReady + #"""
         && $('spacing').value==='1.5' && undoStack.length===2 &&
        doc.project.files['main.tex'].includes('\\begin{document}\r\n\\onehalfspacing\r\n') &&
        doc.project.files['main.tex'].split('\\onehalfspacing').length===2
        """#
    try await choose("1.5 Lines", "Line Spacing", wait: spaced)
    let activeChapter = note + " && doc.name==='chapters/a.tex' && $('spacing').value==='1.5' && !window.localProject.dirty()"
    for (shift, separator) in [(false, #"\r\n\r\n"#), (true, #"\\\\{}\r\n"#)] {
        try await js("""
            doc.cursor=anchor(doc.source.indexOf('solution'));
            canvas.focus();
            canvas.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',shiftKey:\(shift)}))
            """)
        let splitSource = activeChapter + """
             && doc.source===\(chapter).replace('The solution','The\(separator)solution') && undoStack.length===3
            """
        let joined = activeChapter + " && doc.source===\(chapter) && undoStack.length===4"
        let split = splitSource + " && " + atSolution
        try await ready(split)
        try await js("canvas.dispatchEvent(new KeyboardEvent('keydown',{key:'Backspace'}))")
        try await ready(joined + " && " + atSolution)
        try await choose("Undo", "Edit", wait: split)
        if !shift {
            // Move back across the paragraph break. Forward Delete should
            // leave the insertion point before the single joining space.
            let atEnd = "Number(pages.querySelector('.caret')?.dataset.offset)===\(chapter).indexOf('The solution')+3"
            try await js("canvas.focus(); canvas.dispatchEvent(new KeyboardEvent('keydown',{key:'ArrowLeft'}))")
            try await ready(splitSource + " && " + atEnd)
            try await js("canvas.dispatchEvent(new KeyboardEvent('keydown',{key:'Delete'}))")
            try await ready(joined + " && " + atEnd)
            try await choose("Undo", "Edit", wait: splitSource + " && " + atEnd)
        }
        try await choose("Undo", "Edit", wait: spaced)
    }
    print("Passed Return, Shift-Return, Backspace, forward Delete and exact undo in the nested ACS chapter.")
    try await choose("Undo", "Edit", wait: legacy)
    try await choose("Undo", "Edit", wait: chapterReady + " && !undoStack.length")
    print("Passed native ACS spacing, nested note, local save and undo.")
    try await choose("Show in Finder", wait: note)
    try require(reveal?.path == custom.path + "/" + names[1], "individual project location")
    selection = moved
    try await choose("Change Project Folder…", wait: note)
    try await choose("Show in Finder", wait: note)
    try require(reveal?.path == moved.path + "/" + names[1], "folder relocation")
    let path = moved.appendingPathComponent(names[1]).appendingPathComponent("chapters/a.tex")
    let local = try String(contentsOf: path, encoding: .utf8)
    let replacement = local.replacingOccurrences(of: "violet", with: "purple")
    try require(local != replacement, "editable project chapter")
    try replacement.write(to: path, atomically: true, encoding: .utf8)
    for _ in 0..<150 {
        if folderReviews > 0 { break }
        try await Task.sleep(nanoseconds: 100_000_000)
    }
    try require(folderReviews == 1, "external file detection")
    try await ready(chapterReady)
    try await choose("Review Folder Changes…", wait: "doc.source.includes('purple') && " + note)
    try require(folderReviews == 2 && credentials == 3, "review without network or credential access")
    try local.write(to: path, atomically: true, encoding: .utf8)
    try await ready(chapterReady)
    try require(folderReviews == 3, "automatic review after another external save")
    print("Passed default folder, custom location, Show in Finder, relocation, external edit cancellation and trusted reload.")
    let recovery = parent.appendingPathComponent("Recovery.zip")
    sync.testRecoveryURL = recovery
    try await js("""
        panel(true);
        input.value=input.value.replace('violet','turquoise');
        input.dispatchEvent(new Event('input'))
        """)
    try await ready("draft() && input.value.includes('turquoise') && !window.localProject.dirty()")
    try replacement.write(to: path, atomically: true, encoding: .utf8)
    try await choose("Review Folder Changes…", wait: "!draft() && doc.source.includes('purple') && " + note)
    try require(folderReviews == 4 && FileManager.default.fileExists(atPath: recovery.path), "draft recovery")
    try local.write(to: path, atomically: true, encoding: .utf8)
    try await ready(chapterReady)
    print("Passed external review with a saved draft and a separate recovery ZIP.")
    if ProcessInfo.processInfo.environment["INSITUTEX_LATENCY_TEST"] == "1" {
        try require(editor.project?.id == second && disabled, "isolated latency fixture")
        try await measureProjectTyping(editor)
        try await ready(chapterReady)
    }
}

// Opt in with INSITUTEX_LATENCY_TEST=1 when running test-overleaf-projects.py.
// Use the real private worker and disconnected synthetic copy. The two-frame
// samples approximate display time, excluding physical keyboard latency.
@MainActor private func measureProjectTyping(_ editor: Editor) async throws {
    let timing = try await editor.web.callAsyncJavaScript(#"""
        const original=doc, root=doc.project.root, name=doc.name, nl='\r\n';
        const check=(ok,step)=>{ if (!ok) throw Error('Latency fixture failed at '+step); };
        check(root==='main.tex' && name==='chapters/a.tex' && !window.localProject.dirty(),'initial chapter');
        const files={...doc.project.files};
        files[root]=[
          '\\documentclass[journal=jctcce]{achemso}', '\\usepackage{todonotes}',
          '\\title{Synthetic measurements}', '\\author{A. Author}',
          '\\affiliation{Example Lab}', '\\email{a@example.org}',
          '\\begin{document}', '\\onehalfspacing', '\\input{chapters/a}',
          '\\newpage', '\\input{appendix/a}', '\\bibliography{timing}', '\\end{document}', ''
        ].join(nl);
        files['timing.bib']='@article{example, author={Sample, A.}, title={Test}, journal={J. Test}, year={2020}, volume={1}, pages={2--3}}'+nl;
        const prose='The average temperature remained stable throughout the experiment. We recorded each result at regular intervals and compared it with the previous observation.';
        const body=[doc.source, 'Calibration followed the original method\\cite{example}.'];
        for (let i=1;i<=19;i++) {
          body.push('\\newpage', 'Series '+i+'.');
          for (let j=1;j<=7;j++) body.push(i===13 && j===3?'The measured signal increased during the final observation.':prose);
        }
        const source=body.join(nl+nl)+nl, at=source.indexOf('signal increased');
        files[name]=source;
        const now=()=>performance.now(), delay=ms=>new Promise(resolve=>setTimeout(resolve,ms));
        const frame=()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
        async function settle() {
          const start=now();
          while (rendered!==revision || inFlight || pendingKeys.length || document.body.dataset.state!=='ready') {
            check(document.body.dataset.state!=='error' && now()-start<30000,'typesetting');
            await delay(8);
          }
          await frame();
        }
        const samples=[];
        async function measure(label,keys,expected,offset,interval=190) {
          const post=window.localProject.post, drawPage=draw, requests=[];
          let drawStart,drawEnd;
          draw=(...args)=>{
            drawStart=now();
            try { return drawPage(...args); } finally { drawEnd=now(); }
          };
          window.localProject.post=async (...args)=>{
            const entry={start:now()};
            requests.push(entry);
            try { return await post(...args); } finally { entry.end=now(); }
          };
          try {
            const first=now();
            let last=first;
            dispatchKey(keys[0]);
            const ink=!!pages.querySelector('.pendingInk');
            await frame();
            const feedbackMs=ink?Math.round(now()-first):null;
            for (const key of keys.slice(1)) {
              await delay(Math.max(0,interval-(now()-last)));
              last=now();
              dispatchKey(key);
            }
            await settle();
            const done=now(), data=pageLayout.data, cp=data.checkpoint;
            check(doc.source===expected && doc.project.files[name]===expected && doc.name===name,label+' source');
            check(doc.cursor?.offset===offset && positions.get(offset)?.body &&
                  Number(pages.querySelector('.caret')?.dataset.offset)===offset,label+' caret');
            check($('spacing').value==='1.5' && pages.querySelector('.comment') &&
                  pages.querySelector('.citation') && data.pages.length>=18 && data.pages.length<=30,label+' layout');
            if (label==='rapid') check(requests.length<=3 && !window.localProject.dirty(),'rapid typing');
            samples.push({label,feedbackMs,settledMs:Math.round(done-last),totalMs:Math.round(done-first),
              pages:data.pages.length,updated:Number(pages.dataset.updated),backendMs:data.ms,
              checkpoint:!!cp,texMs:cp?.texMs??null,prefix:cp?.prefix??null,
              convertMs:cp?.convertMs,pageMs:cp?.pageMs,mapMs:cp?.mapMs,
              reusedPages:cp?.reusedPages,reusedTraces:cp?.reusedTraces,
              shiftedPages:cp?.shiftedPages,drawMs:Math.round(drawEnd-drawStart),
              displayMs:Math.round(done-drawEnd),
              requests:requests.map(r=>[Math.round(r.start-first),Math.round(r.end-first)])});
          } finally { window.localProject.post=post; draw=drawPage; }
        }
        try {
          change(source,null,name,undefined,{...doc.project,files});
          await settle();
          check(positions.get(at)?.body,'mapped target');
          focusPage();
          doc.cursor=anchor(at);
          paint(true);
          await frame();
          const prefix=source.slice(0,at), tail=source.slice(at);
          for (let i=0;i<3;i++) {
            await measure('insert',['X'],prefix+'X'+tail,at+1);
            await measure('erase',['Backspace'],source,at);
          }
          await measure('split',['Enter'],prefix.slice(0,-1)+nl+nl+tail,at+3);
          await measure('join',['Backspace'],source,at);
          const burst='calibrated';
          await measure('burst',[...burst],prefix+burst+tail,at+burst.length);
          // Distinct source revisions that have never occurred in the
          // insert/erase pairs above, using glyphs already in the font.
          let typed=burst;
          for (const key of 'value') {
            typed+=key;
            await measure('continue',[key],prefix+typed+tail,at+typed.length);
          }
          const rapid='measurable';
          typed+=rapid;
          await measure('rapid',[...rapid],prefix+typed+tail,at+typed.length,40);
        } finally {
          change(original.source,null,name,undefined,original.project);
          await settle();
          await window.localProject.flush();
          check(doc.source===original.source && doc.project.files[root]===original.project.files[root] &&
                !Object.hasOwn(doc.project.files,'timing.bib'),'restore');
        }
        return JSON.stringify(samples);
        """#, arguments: [:], in: nil, contentWorld: .page)
    guard let samples = timing as? String else { throw LaunchError("Missing typing measurements") }
    print("INSITUTEX_LATENCY \(samples)")
}
#endif
