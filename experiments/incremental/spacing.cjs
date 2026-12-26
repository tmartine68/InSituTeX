// Run from the repository root against live.py. Set INSITUTEX_PORT for an isolated server.
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const {execFileSync}=require('node:child_process');
const fs=require('node:fs');

// Compile only the files actually saved by the editor, without the editor or its engines.
function independent(saved,pdf,project) {
  execFileSync('.venv/bin/python',['-c',`import pathlib, pymupdf, subprocess, sys, tempfile, zipfile
with tempfile.TemporaryDirectory() as tmp:
    folder=pathlib.Path(tmp)
    if sys.argv[3]=='true':
        with zipfile.ZipFile(sys.argv[1]) as z:
            for name in ('main.tex','part.tex'):
                (folder/name).write_bytes(z.read(name))
    else:
        (folder/'main.tex').write_bytes(pathlib.Path(sys.argv[1]).read_bytes())
    subprocess.run(['xelatex','-no-shell-escape','-interaction=nonstopmode','-halt-on-error','main.tex'],
                   cwd=tmp,check=True,timeout=25,stdout=subprocess.DEVNULL)
    with pymupdf.open(folder/'main.pdf') as reference,pymupdf.open(sys.argv[2]) as pdf:
        assert len(reference)==len(pdf)==1
        assert reference[0].get_pixmap().samples==pdf[0].get_pixmap().samples
`,saved,pdf,String(project)],{stdio:'pipe'});
}
async function exercise(browser) {
  const page=await browser.newPage({viewport:{width:1440,height:960}});
  page.setDefaultTimeout(30000);
  const errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  page.on('request',req=>{
    if (req.method()==='POST' && 'spacing' in req.postDataJSON()) errors.push('Unexpected layout override');
  });
  const spacing=page.locator('select#spacing');
  const ready=()=>page.waitForSelector('body[data-state=ready] #savePdf:enabled');
  const download=async id=>{
    const pending=page.waitForEvent('download');
    await page.click(id);
    return (await pending).path();
  };
  const choose=async value=>{
    await spacing.selectOption(value);
    await ready();
    assert.equal(await spacing.inputValue(),value);
  };
  const history=async (id,value)=>{
    await page.click('#'+id);
    await ready();
    assert.equal(await spacing.inputValue(),value);
  };
  const open=async files=>{
    const revision=await page.getAttribute('#pages','data-revision');
    await page.setInputFiles('#openFile',Object.entries(files).map(([name,text])=>
      ({name,mimeType:'text/plain',buffer:Buffer.from(text)})));
    await page.waitForFunction(r=>document.querySelector('#pages').dataset.revision!==r,revision);
    await ready();
  };
  await page.goto('http://127.0.0.1:'+(process.env.INSITUTEX_PORT||8768)+'/');
  await ready();
  assert.equal(await spacing.inputValue(),'original');
  assert.deepEqual(await spacing.locator('option').allTextContents(),['Default','Single','1.5 lines','Double']);
  const head='\\documentclass{article}\n\\usepackage[letterpaper]{geometry}\n\\linespread{1.1}\n'+
    '% 🧪 Preserve this preamble and ignore \\doublespacing.\n\\begin{document}\n';
  const body='Mild pressure changes the result.\n\nMajor shifts remain rare.\n';
  const cmd={'1':'\\setstretch{1}','1.5':'\\onehalfspacing','2':'\\doublespacing'};
  const begin='\\begin{document}', pkg='\\usepackage{setspace}';
  for (const project of [false,true]) {
    const nl=project?'\n':'\r\n';
    const main=(head+(project?'\\input{part}\n':body)+'\\end{document}\n').replaceAll('\n',nl);
    const files={'main.tex':main};
    if (project) files['part.tex']=('% 🧪\n'+body).replaceAll('\n','\r\n');
    const file=project?'part.tex':'main.tex';
    const expected=value=>value==='original'?main:main.replace(begin,pkg+nl+cmd[value]+nl+begin);
    const hit=(source,word)=>page.locator('.hit[data-offset="'+source.indexOf(word)+'"]'+
      (project?'[data-file="part.tex"]':''));
    const verifySave=async (root,edit=false)=>{
      const result={...files,'main.tex':root};
      if (edit) result[file]=result[file].replace('shifts','Zshifts');
      const path=await download('#saveTex');
      for (const [name,text] of Object.entries(result))
        assert.deepEqual(project?execFileSync('unzip',['-p',path,name]):fs.readFileSync(path),Buffer.from(text),name);
      return path;
    };
    const checkLayout=async (root,points)=>{
      const source=project?files[file]:root;
      assert.equal(await page.inputValue('#source'),source.replaceAll('\r\n','\n'));
      if (project) assert.equal(await page.inputValue('#projectFile'),file);
      const a=await hit(source,'Mild').boundingBox(), b=await hit(source,'Major').boundingBox();
      const height=(await page.locator('.page img').boundingBox()).height;
      const gap=(b.y-a.y)*792/height;
      const exported=await download('#savePdf');
      const pdf=Number(execFileSync('.venv/bin/python',['-c',
        "import pymupdf,sys\nwith pymupdf.open(sys.argv[1]) as doc:\n    tops={w[4]:w[1] for w in doc[0].get_text('words')}\n    print(tops['Major']-tops['Mild'])",
        exported],{encoding:'utf8'}));
      assert(Math.abs(gap-pdf)<0.25 && Math.abs(gap-points)<0.25,
        'Expected '+points+' pt spacing, got '+gap+' on the page and '+pdf+' in the PDF');
      const saved=await verifySave(root);
      return {gap,saved,exported};
    };
    await open(files);
    assert.equal(await spacing.inputValue(),'original');
    const original=await page.getAttribute('.page img','src');
    if (project) await hit(files[file],'shifts').click({position:{x:1,y:4}});
    const gaps={}, points={original:13.2,'1':12,'1.5':15,'2':20};
    for (const value of ['original','1','1.5','2']) {
      if (value!=='original') await choose(value);
      assert.equal(await page.textContent('#filename'),value==='original'?'main.tex':'main.tex •');
      const {gap,saved,exported}=await checkLayout(expected(value),points[value]);
      gaps[value]=gap;
      if (value!=='original') independent(saved,exported,project);
    }
    const doubled=project?files[file]:expected('2');
    await hit(doubled,'shifts').click({position:{x:1,y:4}});
    assert.equal(await page.getAttribute('.caret','data-offset'),String(doubled.indexOf('shifts')));
    await page.keyboard.type('Z');
    await ready();
    await verifySave(expected('2'),true);
    await history('undo','2');
    await history('undo','1.5');
    await verifySave(expected('1.5'));
    await history('redo','2');
    await verifySave(expected('2'));
    for (const value of ['1.5','1','original']) await history('undo',value);
    await verifySave(main);
    assert.equal(await page.getAttribute('.page img','src'),original);
    await open({...files,'main.tex':expected('2')});
    assert.equal(await spacing.inputValue(),'2');
    await page.click('#sourceToggle');
    await page.fill('#source',expected('1.5').replaceAll('\r\n','\n'));
    assert(await spacing.isDisabled());
    await page.click('#applySource');
    await ready();
    assert.equal(await spacing.inputValue(),'1.5');
    await page.click('#sourceToggle');
    await choose('original');
    await verifySave(main.replace(begin,pkg+nl+begin));
    console.log('PASS spacing, independent PDF, exact source, undo/redo, reopen and manual edits', file, gaps);

    if (project) {
      // achemso resets spacing at begin-document. The old preamble command
      // must move in the same undo step as the user's first new preset.
      const acs='\\documentclass[journal=jctcce,manuscript=article,layout=onecolumn]{achemso}\r\n'+
        '\\title{Example}\r\n\\author{A. Author}\r\n\\affiliation{Example Lab}\r\n\\email{a@example.org}\r\n'+
        pkg+'\r\n'+begin+'\r\n\\input{part}\r\n\\end{document}\r\n';
      const legacy=acs.replace(begin,cmd['1']+'\r\n'+begin);
      const preset=value=>acs.replace(begin,begin+'\r\n'+cmd[value]);
      await open({...files,'main.tex':legacy});
      assert.equal(await spacing.inputValue(),'original');
      await hit(files[file],'shifts').click({position:{x:1,y:4}});
      await checkLayout(legacy,24);
      await choose('1');
      const {saved,exported}=await checkLayout(preset('1'),14.5);
      independent(saved,exported,true);
      await history('undo','original');
      await verifySave(legacy);
      await history('redo','1');
      await verifySave(preset('1'));
      await choose('1.5');
      await checkLayout(preset('1.5'),18);
      await choose('original');
      await checkLayout(acs,24);
      await choose('2');
      await checkLayout(preset('2'),24);
      console.log('PASS ACS preamble migration, active chapter, undo/redo, Default, exact ZIP and PDF spacing');
    }
  }
  const prose='Water flows along the river through the valley. '.repeat(120);
  const long=head+prose+'Middle passage. '+prose+'\n\\end{document}\n';
  const middle=source=>page.locator('.hit[data-offset="'+source.indexOf('Middle')+'"]');
  await open({'long.tex':long});
  await middle(long).evaluate(el=>el.scrollIntoView({block:'center'}));
  const firstTop=(await middle(long).boundingBox()).y;
  const count=await page.locator('.page').count();
  await choose('2');
  assert(await page.locator('.page').count()>count);
  const next=await page.inputValue('#source');
  assert(Math.abs((await middle(next).boundingBox()).y-firstTop)<30,'Lost reading position');
  await open({'long.tex':long});
  assert.equal(await spacing.inputValue(),'original');
  assert.equal(await page.locator('.page').count(),count);
  console.log('PASS reading position across repagination and reloading the unmodified file');
  // Hold a reflow until the keystroke arrives. The old layout has shorter
  // source offsets, and must never be used to replace or delete text.
  const quick=head+body+'\\end{document}\n';
  await open({'quick.tex':quick});
  await page.locator('.hit[data-offset="'+quick.indexOf('Mild')+'"]').click({position:{x:1,y:4}});
  let release;
  const hold=new Promise(resolve=>{release=resolve;});
  await page.route('**/render',async route=>{await hold; await route.continue();},{times:1});
  await spacing.selectOption('2');
  await page.keyboard.press('Backspace');
  await page.keyboard.type('Z');
  release();
  await ready();
  const reflowed=quick.replace(begin,pkg+'\n\\doublespacing\n'+begin);
  assert.equal(await page.inputValue('#source'),reflowed.replace('Mild','ZMild'));
  console.log('PASS typing during reflow and protection of the preceding LaTeX');
  assert.deepEqual(errors,[]);
}

(async()=>{
  const browser=await chromium.launch({channel:'chrome',chromiumSandbox:true});
  try {await exercise(browser);} finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
