// Run from the repository root against live.py. Override INSITUTEX_PORT as needed.
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const {execFileSync}=require('node:child_process');
const fs=require('node:fs');

async function exercise(browser) {
  const page=await browser.newPage({viewport:{width:1320,height:940}});
  page.setDefaultTimeout(30000);
  const errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  const button=page.locator('#insertComment'), dialog=page.locator('#commentDialog');
  const input=page.locator('#commentInput'), source=page.locator('#source');
  const notes=page.locator('.page .comment');
  const ready=()=>page.waitForSelector('body[data-state=ready] #savePdf:enabled');
  const open=async files=>{
    const old=await page.getAttribute('#pages','data-revision');
    await page.setInputFiles('#openFile',Object.entries(files).map(([name,text])=>
      ({name,mimeType:'text/plain',buffer:Buffer.from(text)})));
    await page.waitForFunction(r=>document.querySelector('#pages').dataset.revision!==r,old);
    await ready();
    assert(await button.isVisible());
  };
  const download=async id=>{
    const pending=page.waitForEvent('download');
    await page.click(id);
    return (await pending).path();
  };
  const pdfText=async()=>execFileSync('.venv/bin/python',['-c',
    'import pymupdf,sys; print(" ".join(" ".join(p.get_text().split()) for p in pymupdf.open(sys.argv[1])))',
    await download('#savePdf')],{encoding:'utf8'});
  // Read the actual save, including every file in a project and its line endings.
  const verify=async files=>{
    const path=await download('#saveTex');
    if (Object.keys(files).length===1) {
      assert.equal(await page.innerText('#saveLabel'),'Save .tex');
      assert.deepEqual(fs.readFileSync(path),Buffer.from(files['main.tex']));
    } else {
      assert.equal(await page.innerText('#saveLabel'),'Save ZIP');
      const names=execFileSync('unzip',['-Z1',path],{encoding:'utf8'}).trim().split('\n');
      assert.deepEqual(names.sort(),Object.keys(files).sort());
      for (const [name,text] of Object.entries(files))
        assert.deepEqual(execFileSync('unzip',['-p',path,name]),Buffer.from(text),name);
    }
  };
  const place=async (files,file)=>{
    const offset=files[file].indexOf('signal');
    const hit='.hit[data-offset="'+offset+'"]'+(file==='main.tex'?'':'[data-file="'+file+'"]');
    await page.locator(hit).click({position:{x:1,y:4}});
    assert.equal(await page.getAttribute('.caret','data-offset'),String(offset));
    if (file!=='main.tex') assert.equal(await page.inputValue('#projectFile'),file);
  };
  const edit=async (line,files,file,body)=>{
    const at=files[file].indexOf(body);
    assert(at>=0);
    assert.equal(await line.getAttribute('data-file'),file);
    assert.equal(await line.getAttribute('data-source'),String(at));
    assert.equal(await line.getAttribute('data-end'),String(at+body.length));
    await line.dblclick();
    await dialog.waitFor();
    assert.equal(await input.inputValue(),body.replaceAll('\r\n','\n'));
    assert(await page.isVisible('#commentDelete'));
    assert(await source.isHidden());
  };
  const finish=async id=>{
    await page.click(id);
    await dialog.waitFor({state:'hidden'});
    await ready();
  };
  const history=async (id,files)=>{
    await page.click(id);
    await ready();
    await verify(files);
  };
  await page.goto('http://127.0.0.1:'+(process.env.INSITUTEX_PORT||8768)+'/');
  await ready();

  const head='\\documentclass{article}\n% 🧪 Preserve this preamble.\n';
  const begin='\\begin{document}\n', end='\\end{document}\n';
  const sentence='The measured signal remains stable.\n';
  const added='\\usepackage{todonotes}\n';
  const body='Check units.', revised='Verify units.';
  for (const project of [false,true]) {
    const header=project?head+'% Inactive: '+added:head;
    const main=header+begin+(project?'First page.\n\\clearpage\n\\input{part}\n':sentence)+end;
    const files={'main.tex':main};
    if (project) files['part.tex']=('% 🧪 Retain CRLF.\n'+sentence).replaceAll('\n','\r\n');
    const file=project?'part.tex':'main.tex';
    await open(files);
    // Select in both directions. A comment keeps the selected words
    // verbatim and anchors at the upper source offset in either case.
    await place(files,file);
    if (project) for (const _ of 'signal') await page.keyboard.press('ArrowRight');
    for (const _ of 'signal') await page.keyboard.press(project?'Shift+ArrowLeft':'Shift+ArrowRight');
    await page.waitForSelector('.selection:not(.blocked)');
    // Reflow first, then comment on exactly the same highlighted word.
    await page.selectOption('#spacing','2');
    await ready();
    assert(await page.isVisible('.selection:not(.blocked)'));
    await button.click();
    await dialog.waitFor();
    assert.equal(await page.innerText('#commentTitle'),'Comment on selection');
    await finish('#commentCancel');
    assert(await page.isVisible('.selection'));
    await button.click();
    await input.fill(body);
    await finish('#commentApply');
    const spaced={...files,'main.tex':main.replace(begin,'\\usepackage{setspace}\n\\doublespacing\n'+begin)};
    const selected={...spaced,'main.tex':spaced['main.tex'].replace(begin,added+begin)};
    selected[file]=selected[file].replace('signal','signal\\todo{'+body+'}');
    await verify(selected);
    assert.equal(await page.inputValue('#spacing'),'2');
    await page.selectOption('#spacing','1.5');
    await ready();
    const half={...selected,'main.tex':selected['main.tex'].replace('\\doublespacing','\\onehalfspacing')};
    await edit(notes.first(),half,file,body);
    await finish('#commentCancel');
    await history('#undo',selected);
    await history('#undo',spaced);
    await history('#undo',files);
    assert.equal(await page.inputValue('#spacing'),'original');
    await place(files,file);
    await button.click();
    await dialog.waitFor();
    assert(await page.isHidden('#commentDelete'));
    assert(!await page.isChecked('#commentInline'));
    await input.fill('Discard this note.');
    await finish('#commentCancel');
    assert.equal(await notes.count(),0);
    await verify(files);

    await place(files,file);
    await button.click();
    await dialog.waitFor();
    if (project) await page.check('#commentInline');
    await input.fill(body);
    await page.waitForSelector('#commentPreview canvas');
    assert.equal(await page.innerText('#commentStatus'),'Typeset preview');
    assert.equal(await source.inputValue(),files[file].replaceAll('\r\n','\n'));
    await finish('#commentApply');
    const cmd=project?'\\todo[inline]':'\\todo';
    const withPackage={...files,'main.tex':main.replace(begin,added+begin)};
    const expected=text=>({...withPackage,[file]:withPackage[file].replace('signal',cmd+'{'+text+'}signal')});
    await verify(expected(body));
    await history('#undo',files);
    assert.equal(await notes.count(),0);
    await history('#redo',expected(body));
    await edit(notes.first(),expected(body),file,body);
    await input.fill('Discard this edit.');
    await finish('#commentCancel');
    await verify(expected(body));
    await edit(notes.first(),expected(body),file,body);
    // This input could compile as a shorter note and unrelated text outside it.
    const before=await source.inputValue();
    await input.fill('Partial note}{Unintended text');
    if (await page.isEnabled('#commentApply')) await page.click('#commentApply');
    await page.waitForSelector('#commentError');
    assert(await dialog.isVisible());
    assert.equal(await source.inputValue(),before);
    await input.fill(revised);
    await finish('#commentApply');
    await verify(expected(revised));
    const pdf=await pdfText();
    assert(pdf.includes(revised),pdf);
    assert(!pdf.includes(body),pdf);
    await edit(notes.first(),expected(revised),file,revised);
    await finish('#commentDelete');
    assert.equal(await notes.count(),0);
    await verify(withPackage);
    await history('#undo',expected(revised));
    await history('#redo',withPackage);
  }

  // LaTeX can already own \todo, even via another file. Preserve the old
  // optional argument implementation and never claim those calls as notes.
  for (const project of [false,true]) {
    const custom='\\newcommand{\\todo}[2][D]{Original(#1,#2)}\n';
    const prose='Previous \\todo{Red} and \\todo[X]{Blue}.\n'+sentence;
    const root=head+(project?'\\input{setup}\n':custom)+begin+(project?'\\input{part}\n':prose)+end;
    const files=project?{'main.tex':root.replaceAll('\n','\r\n'),'setup.tex':custom,'part.tex':prose}:
                        {'main.tex':root};
    const file=project?'part.tex':'main.tex';
    await open(files);
    await place(files,file);
    await button.click();
    await input.fill(body);
    await page.waitForSelector('#commentPreview canvas');
    assert.equal(await notes.count(),0);
    await finish('#commentApply');
    assert.equal(await notes.count(),1);
    const savedRoot=await page.evaluate(()=>doc.project?.files['main.tex']??doc.source);
    const setup=savedRoot.slice(files['main.tex'].indexOf('\\begin'),savedRoot.indexOf('\\begin'));
    assert.equal(setup.match(/\\usepackage\{todonotes\}/g)?.length,1);
    assert(setup.includes('\\NewCommandCopy{\\InSituTodo}{\\todo}'));
    if (project) assert(!/(?<!\r)\n/.test(setup));
    const base={...files,'main.tex':files['main.tex'].replace('\\begin',setup+'\\begin')};
    const expected=text=>({...base,[file]:base[file].replace('signal','\\InSituTodo{'+text+'}signal')});
    await verify(expected(body));
    await history('#undo',files);
    await history('#redo',expected(body));
    await edit(notes.first(),expected(body),file,body);
    await input.fill(revised);
    await finish('#commentApply');
    await verify(expected(revised));
    const pdf=await pdfText();
    assert(pdf.includes('Original(D,Red) and Original(X,Blue)') && pdf.includes(revised),pdf);
    await edit(notes.first(),expected(revised),file,revised);
    await finish('#commentDelete');
    await verify(base);
    await open(files);
    await open(base);
    await place(base,file);
    await button.click();
    await page.check('#commentInline');
    await input.fill(body);
    await finish('#commentApply');
    await verify({...base,[file]:base[file].replace('signal','\\InSituTodo[inline]{'+body+'}signal')});
    assert.equal(await notes.count(),1);
  }
  console.log('PASS existing optional todo in root or separate preamble, custom PDF output, preview, exact saves, edit, undo, delete, reopen and reuse');

  // An unrelated command already using our backup name must survive intact.
  const occupied={'main.tex':head+'\\newcommand{\\todo}[1]{#1}\n'+
    '\\newcommand{\\InSituOriginalTodo}{Reserved}\n'+begin+sentence+end};
  await open(occupied);
  await place(occupied,'main.tex');
  await button.click();
  await input.fill(body);
  await page.click('#commentApply');
  await page.waitForSelector('#commentError');
  assert.match(await page.innerText('#commentError'),/InSituOriginalTodo already defined/);
  await finish('#commentCancel');
  await verify(occupied);

  // The same text in different notes must resolve by provenance on each page.
  const repeated='Review this.';
  const main=head+'\\usepackage[textsize=small]{todonotes}\n'+begin+
    'Overview.\\todo{'+repeated+'}\n\\clearpage\n\\input{part}\n'+end;
  const command='\\todo[inline,color=yellow!30,author={Ada}]{'+repeated+'}';
  const part='% 🧪\r\nMeasurements.\r\n'+command+'\r\n'+sentence;
  const project={'main.tex':main,'part.tex':part};
  await open(project);
  const second=page.locator('.page').nth(1).locator('.comment').first();
  await edit(second,project,'part.tex',repeated);
  const update='Review \\emph{the results}.';
  await input.fill(update);
  await finish('#commentApply');
  const changed={...project,'part.tex':part.replace(repeated,update)};
  await verify(changed);
  await edit(second,changed,'part.tex',update);
  await finish('#commentDelete');
  await verify({...project,'part.tex':part.replace(command,'')});
  await history('#undo',changed);
  await history('#undo',project);
  // Adding a new note must leave the existing package options intact.
  await place(project,'part.tex');
  await button.click();
  await dialog.waitFor();
  await input.fill(body);
  await finish('#commentApply');
  await verify({...project,'part.tex':part.replace('signal','\\todo{'+body+'}signal')});
  await history('#undo',project);
  await page.click('#sourceToggle');
  const draft=await source.inputValue()+'% Unapplied edit';
  await source.fill(draft);
  await second.dblclick();
  assert(await dialog.isHidden());
  assert.equal(await source.inputValue(),draft);
  assert.deepEqual(errors,[]);
  console.log('PASS comments in single and included sources, margin and inline, package, PDF, ZIP, exact edits, deletion, undo/redo, cancel, duplicate text, options and draft safety');
}

(async()=>{
  const browser=await chromium.launch({channel:'chrome',chromiumSandbox:true});
  try {await exercise(browser);} finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
