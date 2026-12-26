// Synthetic project. Run from the repository root against live.py.
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const fs=require('node:fs'), os=require('node:os'), path=require('node:path');
const {execFileSync}=require('node:child_process');

async function exercise(browser,dir) {
  const page=await browser.newPage();
  page.setDefaultTimeout(20000);
  const errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  const main=String.raw`\documentclass{article}
\input{style}
\begin{document}
\noindent Opening page.
\input{chapter}
\end{document}
`;
  const chapter='\\newpage\nFirst line.\n\\begin{equation}\nx=1\n\\end{equation}\n'+
    '\\includegraphics[width=1cm]{figure.pdf}\n'+'\\newpage\nMore text.\n'.repeat(19);
  const files={'main.tex':main,'style.tex':'\\usepackage{graphicx}\n','chapter.tex':chapter,
    'figure.pdf':fs.readFileSync('latex-word-prototype/demo-render.pdf')};
  const file=name=>path.join(dir,name);
  for (const [name,data] of Object.entries(files)) fs.writeFileSync(file(name),data);
  fs.writeFileSync(file('unrelated.tex'),'Do not include this file.');
  await page.goto('http://127.0.0.1:'+(process.env.INSITUTEX_PORT||8768)+'/');
  await page.waitForSelector('.hit');
  await page.setInputFiles('#openFile',file('main.tex'));
  await page.waitForSelector('#folderDialog');
  assert.match(await page.textContent('#missingFiles'),/chapter.tex/);
  const chooser=page.waitForEvent('filechooser');
  await page.click('#chooseFolder');
  await (await chooser).setFiles(dir);
  const ready=()=>page.waitForSelector('body[data-state=ready] .page:nth-child(21)');
  await ready();
  assert.equal(await page.locator('#projectFile option').count(),3);
  await page.click('#highlight');
  const hit=(name,offset)=>page.locator('.hit[data-file="'+name+'"][data-offset="'+offset+'"]');
  // Repeated literal text must remain tied to its own physical occurrence.
  const target=chapter.lastIndexOf('More');
  await hit('chapter.tex',target).click({position:{x:1,y:4}});
  assert.equal(await page.inputValue('#projectFile'),'chapter.tex');
  await page.keyboard.press('Shift+ArrowRight');
  const firstPage=await page.locator('.page').first().elementHandle();
  await page.keyboard.type('Z');
  assert.equal(await page.locator('canvas.pendingInk').count(),1);
  assert.equal(await page.locator('.caret').getAttribute('data-offset'),String(target+1));
  assert(await page.isDisabled('#savePdf'));
  await ready();
  assert.equal(await page.locator('.pendingInk').count(),0);
  assert.equal(await page.locator('#pages').getAttribute('data-updated'),'1');
  assert(await firstPage.evaluate(el=>el.isConnected));
  assert.equal(await page.inputValue('#source'),chapter.slice(0,target)+'Z'+chapter.slice(target+1));
  assert.equal(await page.locator('.caret').getAttribute('data-offset'),String(target+1));
  await hit('main.tex',main.indexOf('Opening')).click({position:{x:1,y:4}});
  assert.equal(await page.inputValue('#source'),main);
  await page.keyboard.press('Backspace');
  assert.equal(await page.inputValue('#source'),main);
  await page.keyboard.type('New ');
  assert.equal(await page.locator('canvas.pendingInk').count(),1);
  assert.equal(await page.locator('.caret').getAttribute('data-offset'),String(main.indexOf('Opening')+4));
  await ready();
  assert.equal(await page.inputValue('#source'),main.replace('Opening','New Opening'));
  for (let i=0;i<5;i++) await page.click('#undo');
  await ready();
  assert.equal(await page.inputValue('#source'),chapter);
  assert.equal(await page.locator('.hit[data-file="style.tex"]').count(),0);
  assert.equal(await hit('chapter.tex',chapter.indexOf('x=1')).count(),0);
  await page.locator('.equation[data-file="chapter.tex"]').first().dblclick();
  assert.equal(await page.inputValue('#formulaInput'),'x=1');
  await page.fill('#formulaInput','x=2');
  await page.click('#formulaApply');
  await page.waitForSelector('#formulaDialog',{state:'hidden'});
  await ready();
  await page.click('#sourceToggle');
  assert.equal(await page.inputValue('#source'),chapter.replace('x=1','x=2'));
  await page.selectOption('#projectFile','main.tex');
  assert.equal(await page.inputValue('#source'),main);
  const download=async id=>{
    const promise=page.waitForEvent('download');
    await page.click(id);
    return (await promise).path();
  };
  const zip=await download('#saveTex'),pdf=await download('#savePdf');
  execFileSync('.venv/bin/python',['-c',[
    'import zipfile,sys,pymupdf,pathlib',
    'd=pathlib.Path(sys.argv[1])',
    'with zipfile.ZipFile(sys.argv[2]) as z:',
    ' assert sorted(z.namelist())==sorted(sys.argv[4:])',
    ' for name in z.namelist():',
    '  data=(d/name).read_bytes()',
    '  assert z.read(name)==(data.replace(b"x=1",b"x=2") if name=="chapter.tex" else data)',
    'assert len(pymupdf.open(sys.argv[3]))==21'
  ].join('\n'),dir,zip,pdf,...Object.keys(files)]);
  await page.click('#undo');
  await ready();
  assert.equal(await page.inputValue('#source'),chapter);
  // A comment changes source offsets without changing page pixels.
  const image=await page.locator('.page img').last().elementHandle();
  const lastHit=await hit('chapter.tex',target).elementHandle();
  const firstHit=await hit('chapter.tex',chapter.indexOf('First')).elementHandle();
  const equationRanges=()=>page.locator('.equation[data-file="chapter.tex"]').evaluateAll(
    spans=>spans.map(el=>[Number(el.dataset.source),Number(el.dataset.end)]));
  const ranges=await equationRanges();
  assert(ranges.length);
  const prefix='% 😀 unchanged PDF\n';
  await page.fill('#source',prefix+chapter);
  await page.click('#applySource');
  await ready();
  assert(await image.evaluate(el=>el.isConnected));
  assert(await firstHit.evaluate(el=>el.isConnected));
  assert(await lastHit.evaluate(el=>el.isConnected));
  assert.deepEqual(await equationRanges(),ranges.map(pair=>pair.map(offset=>offset+prefix.length)));
  assert.equal(await hit('chapter.tex',target+prefix.length).count(),1);
  const lastPage=page.locator('.page').last();
  assert.equal(await lastPage.locator('.hit').first().getAttribute('data-offset'),String(target+prefix.length));
  assert.equal(await lastPage.locator('.hit[data-offset="'+target+'"]').count(),0);
  await page.click('#cancel');
  // Type early in the chapter, then edit the same reused hit on its last
  // page. Neither the old offset nor the preceding chapter may be touched.
  await firstHit.click({position:{x:1,y:4}});
  await page.keyboard.type('A');
  await ready();
  const inserted=prefix+chapter.replace('First','AFirst');
  assert.equal(await page.inputValue('#source'),inserted);
  assert.equal(await lastHit.getAttribute('data-offset'),String(inserted.lastIndexOf('More')));
  await lastHit.click({position:{x:1,y:4}});
  await page.keyboard.type('B');
  await ready();
  assert.equal(await page.inputValue('#source'),inserted.replace(/More text\.\n$/,'BMore text.\n'));
  for (const text of [inserted,prefix+chapter,chapter]) {
    await page.click('#undo');
    await ready();
    assert.equal(await page.inputValue('#source'),text);
  }
  assert.deepEqual(await equationRanges(),ranges);
  await page.click('#reset');
  await page.waitForSelector('body[data-state=ready] .hit');
  assert.equal(await page.textContent('#saveLabel'),'Save .tex');
  assert.deepEqual(errors,[]);
  console.log('PASS 21 pages, recursive inputs, figure, isolated ZIP, child and main prose, child equation edit, PDF, undo and reset');
}
(async()=>{
  const browser=await chromium.launch({channel:'chrome',chromiumSandbox:true});
  const dir=fs.mkdtempSync(path.join(os.tmpdir(),'pagetex-project-test-'));
  try {await exercise(browser,dir);} finally {await browser.close();fs.rmSync(dir,{recursive:true,force:true});}
})().catch(e=>{console.error(e);process.exitCode=1});
