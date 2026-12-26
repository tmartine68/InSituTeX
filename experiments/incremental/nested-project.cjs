// Use only a separate test instance of live.py and a disposable paper.
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const fs=require('node:fs'), os=require('node:os'), path=require('node:path');
const {execFileSync}=require('node:child_process');
const port=Number(process.env.INSITUTEX_PORT);
assert(Number.isInteger(port) && port>0 && port<65536 && ![8768,8769].includes(port),
       'Set INSITUTEX_PORT to an isolated editor service.');

// Rebuild in an empty folder using only the verified ZIP entries.
function independent(zip,pdf) {
  execFileSync('.venv/bin/python',['-B','-c',[
    'from pathlib import Path',
    'import pymupdf, subprocess, sys, tempfile, zipfile',
    'with tempfile.TemporaryDirectory() as tmp:',
    '    folder=Path(tmp)',
    '    with zipfile.ZipFile(sys.argv[1]) as archive:',
    '        for name in archive.namelist():',
    '            file=folder/name',
    '            file.parent.mkdir(parents=True,exist_ok=True)',
    '            file.write_bytes(archive.read(name))',
    '    tex=["xelatex","-no-shell-escape","-interaction=nonstopmode","-halt-on-error","paper/main.tex"]',
    '    for cmd in (tex,["bibtex","main"],tex,tex):',
    '        subprocess.run(cmd,cwd=tmp,timeout=35,check=True,stdout=subprocess.DEVNULL)',
    '    with pymupdf.open(folder/"main.pdf") as reference,pymupdf.open(sys.argv[2]) as exported:',
    '        assert len(reference)==len(exported)>=2',
    '        text=" ".join(" ".join(p.get_text() for p in reference).split())',
    '        assert "Verify units." in text and "1988" in text and "[1]" in text, text',
    '        for i,page in enumerate(reference):',
    '            assert page.get_pixmap().samples==exported[i].get_pixmap().samples, i',
  ].join('\n'),zip,pdf]);
}

async function exercise(page,dir) {
  page.setDefaultTimeout(40000);
  const errors=[];
  page.on('pageerror',err=>errors.push(err.message));
  const root='paper/main.tex', chapter='chapters/a.tex', appendix='appendix/a.tex';
  const main=['\\documentclass{article}','% 🧪 Keep this preamble.','\\usepackage{support/format}',
    '\\graphicspath{{images/results/}}','\\begin{document}','\\input{chapters/a}',
    '\\clearpage','\\input{appendix/a.tex}','\\bibliographystyle{plain}',
    '\\bibliography{references/refs}','\\end{document}',''].join('\r\n');
  const line='% 🧪\r\nThe measured signal remains stable.\r\n\r\n';
  // Same prose, same offset, different project paths and physical pages.
  const files={
    [root]:main,
    [chapter]:line+'These are the chapter results.\r\n',
    [appendix]:line+'Appendix results follow the study \\cite{alpha}.\r\n\r\n'+
      '\\includegraphics[width=16mm]{plot}\r\n',
    'references/refs.bib':'@book{alpha,author={Bell, Jane},title={Study},publisher={House},year=1988}\n',
    'support/format.sty':'\\RequirePackage{graphicx}\n',
    'images/results/plot.png':Buffer.from(await page.evaluate(()=>{
      const canvas=document.createElement('canvas');
      canvas.width=30; canvas.height=15;
      const c=canvas.getContext('2d');
      c.fillStyle='#087c92'; c.fillRect(0,0,30,15);
      return canvas.toDataURL().split(',')[1];
    }),'base64')
  };
  for (const [name,data] of Object.entries(files)) {
    const file=path.join(dir,name);
    fs.mkdirSync(path.dirname(file),{recursive:true});
    fs.writeFileSync(file,data);
  }
  // A regular local folder open imports only the selected dependencies.
  fs.writeFileSync(path.join(dir,'unrelated.tex'),'\\documentclass{book}');
  fs.writeFileSync(path.join(dir,'a.tex'),'Do not use this basename.');
  const ready=()=>page.waitForSelector('body[data-state=ready] #savePdf:enabled');
  const hit=file=>page.locator('.hit[data-file="'+file+'"][data-offset="'+line.indexOf('signal')+'"]');
  const download=async id=>{
    const event=page.waitForEvent('download');
    await page.click(id);
    return (await event).path();
  };
  const verify=async expected=>{
    const zip=await download('#saveTex');
    const names=execFileSync('unzip',['-Z1',zip],{encoding:'utf8'}).trim().split('\n');
    assert.deepEqual(names.sort(),Object.keys(expected).sort());
    for (const [name,data] of Object.entries(expected))
      assert.deepEqual(execFileSync('unzip',['-p',zip,name]),Buffer.from(data),name);
    return zip;
  };
  await page.goto('http://127.0.0.1:'+port+'/');
  await ready();
  await page.setInputFiles('#openFile',path.join(dir,root));
  await page.waitForSelector('#folderDialog');
  assert.match(await page.textContent('#missingFiles'),/chapters\/a\.tex/);
  const chooser=page.waitForEvent('filechooser');
  await page.click('#chooseFolder');
  await (await chooser).setFiles(dir);
  await hit(appendix).waitFor();
  await ready();
  assert.equal(await page.inputValue('#projectFile'),root);
  assert.equal(await page.getAttribute('.figure','data-kind'),'images/results/plot.png');
  assert.equal(await page.getAttribute('.citation','data-file'),appendix);
  for (const file of [appendix,chapter]) {
    await hit(file).click({position:{x:1,y:4}});
    assert.equal(await page.inputValue('#projectFile'),file);
    assert.equal(await page.inputValue('#source'),files[file].replaceAll('\r\n','\n'));
  }
  for (const _ of 'signal') await page.keyboard.press('Shift+ArrowRight');
  await page.waitForSelector('.selection:not(.blocked)');
  await page.selectOption('#spacing','2');
  await ready();
  assert(await page.isVisible('.selection:not(.blocked)'));
  assert.equal(await page.inputValue('#projectFile'),chapter);
  const spaced={...files,[root]:main.replace('\\begin','\\usepackage{setspace}\r\n\\doublespacing\r\n\\begin')};
  const saveNote=async text=>{
    await page.fill('#commentInput',text);
    await page.click('#commentApply');
    await page.waitForSelector('#commentDialog',{state:'hidden'});
    await ready();
    assert.equal(await page.inputValue('#projectFile'),chapter);
  };
  await page.click('#insertComment');
  await page.waitForSelector('#commentDialog');
  assert.equal(await page.innerText('#commentTitle'),'Comment on selection');
  await page.check('#commentInline');
  await saveNote('Check units.');
  const noted={...spaced,[root]:spaced[root].replace('\\begin','\\usepackage{todonotes}\r\n\\begin'),
               [chapter]:files[chapter].replace('signal','signal\\todo[inline]{Check units.}')};
  await verify(noted);
  await page.selectOption('#spacing','1.5');
  await ready();
  assert.equal(await page.inputValue('#spacing'),'1.5');
  const half={...noted,[root]:noted[root].replace('\\doublespacing','\\onehalfspacing')};
  const note=page.locator('.comment').first();
  assert.equal(await note.getAttribute('data-file'),chapter);
  await note.dblclick();
  assert.equal(await page.inputValue('#commentInput'),'Check units.');
  await saveNote('Verify units.');
  const revised={...half,[chapter]:half[chapter].replace('Check units.','Verify units.')};
  independent(await verify(revised),await download('#savePdf'));
  for (const expected of [half,noted,spaced,files]) {
    await page.click('#undo');
    await ready();
    await verify(expected);
  }
  assert.equal(await page.inputValue('#spacing'),'original');
  assert.deepEqual(errors,[]);
  console.log('PASS nested root, duplicate basenames, page clicks, spacing, inline comment editing, undo, image, BibTeX, exact ZIP, independent PDF');
}

(async()=>{
  const dir=fs.mkdtempSync(path.join(os.tmpdir(),'nested-paper-'));
  const browser=await chromium.launch({channel:'chrome',chromiumSandbox:true});
  try {
    const page=await browser.newPage({viewport:{width:1330,height:960}});
    try {await exercise(page,dir);}
    catch (err) {
      console.error(await page.locator('#status,#notice,#commentError,#missingFiles').allTextContents());
      throw err;
    }
  } finally {
    await browser.close();
    fs.rmSync(dir,{recursive:true,force:true});
  }
})().catch(err=>{console.error(err);process.exitCode=1;});
