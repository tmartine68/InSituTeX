// Run from the repository root against live.py. Set INSITUTEX_PORT for an isolated server.
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const {execFileSync}=require('node:child_process');
const fs=require('node:fs');

async function exercise(browser) {
  const page=await browser.newPage({viewport:{width:1300,height:900}});
  page.setDefaultTimeout(20000);
  const errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  const dialog=page.locator('#tableDialog'), button=page.locator('#insertTable');
  const source=page.locator('#source'), cells=page.locator('.cell');
  const ready=()=>page.waitForSelector('body[data-state=ready] #savePdf:enabled');
  const download=async selector=>{
    const pending=page.waitForEvent('download');
    await page.click(selector);
    return (await pending).path();
  };
  const open=async files=>{
    const old=await page.getAttribute('#pages','data-revision');
    await page.setInputFiles('#openFile',Object.entries(files).map(([name,text])=>
      ({name,mimeType:'text/plain',buffer:Buffer.from(text)})));
    await page.waitForFunction(r=>document.querySelector('#pages').dataset.revision!==r,old);
    await ready();
    assert(await button.isVisible());
  };
  const applyEdit=async (kind,original,value)=>{
    await page.waitForSelector('#captionDialog');
    assert.equal(await page.innerText('#captionTitle'),'Edit table '+kind);
    assert.equal(await page.inputValue('#captionInput'),original);
    await page.fill('#captionInput',value);
    await page.click('#captionApply');
    await page.waitForSelector('#captionDialog',{state:'hidden'});
    await ready();
  };
  await page.goto('http://127.0.0.1:'+(process.env.INSITUTEX_PORT||8768)+'/');
  await ready();

  const preamble='\\documentclass{article}\n% Preserve the preamble.\n\\begin{document}\n';
  const text='The measured signal remains stable.\n';
  const end='\\end{document}\n', caption='Sample readings.', revised='Revised readings.';
  for (const project of [false,true]) {
    const rows=project?2:1, columns=project?3:1;
    const main=preamble+'See Table~\\ref{tab:data}.\n'+(project?
      '\\section{Data}\\label{tab:used}\n\\clearpage\n\\input{part}\n':text)+end;
    const part=('% 🧪 Preserve the comment and CRLF.\n'+text).replaceAll('\n','\r\n');
    const files=project?{'main.tex':main,'part.tex':part}:{'main.tex':main};
    const file=project?'part.tex':'main.tex', original=files[file], at=original.indexOf('signal');
    const normalized=original.replaceAll('\r\n','\n');
    await open(files);
    const save=async()=>{
      assert.equal(await page.innerText('#saveLabel'),project?'Save ZIP':'Save .tex');
      const path=await download('#saveTex');
      if (!project) return fs.readFileSync(path,'utf8');
      const names=execFileSync('unzip',['-Z1',path],{encoding:'utf8'}).trim().split('\n');
      assert.deepEqual(names.sort(),Object.keys(files).sort());
      assert.deepEqual(execFileSync('unzip',['-p',path,'main.tex']),Buffer.from(main));
      return execFileSync('unzip',['-p',path,file],{encoding:'utf8'});
    };
    const place=async()=>{
      const hit='.hit[data-offset="'+at+'"]'+(project?'[data-file="part.tex"]':'');
      await page.locator(hit).click({position:{x:1,y:4}});
      assert.equal(await page.getAttribute('.caret','data-offset'),String(at));
      if (project) assert.equal(await page.inputValue('#projectFile'),file);
    };
    await place();
    await page.keyboard.press('Shift+ArrowRight');
    await page.waitForSelector('.selection');
    if (await button.isEnabled()) await button.click();
    assert(await dialog.isHidden());
    assert.equal(await source.inputValue(),normalized);

    const preview=async checkErrors=>{
      await place();
      await button.click();
      await dialog.waitFor();
      if (checkErrors && !project) {
        await page.waitForSelector('#tableApply:enabled');
        await page.fill('#tableLabel','tab:data');
        await page.locator('#tableError',{hasText:/caption/}).waitFor();
        assert(await page.isDisabled('#tableApply'));
        await page.fill('#tableLabel','');
      }
      await page.fill('#tableCaption',caption);
      if (checkErrors) {
        for (const [selector,value,valid] of [['#tableRows','0',rows],['#tableColumns','1.5',columns]]) {
          await page.fill(selector,value);
          await page.waitForSelector('#tableError');
          assert(await page.isDisabled('#tableApply'));
          await page.fill(selector,String(valid));
          await page.waitForSelector('#tableError',{state:'hidden'});
        }
        if (project) {
          await page.fill('#tableLabel','tab:used');
          await page.locator('#tableError',{hasText:/duplicate|already|in use/i}).waitFor();
          assert(await page.isDisabled('#tableApply'));
        } else {
          await page.fill('#tableRows','40');
          await page.locator('#tableError',{hasText:/taller|does not fit/i}).waitFor();
          assert(await page.isDisabled('#tableApply'));
        }
      }
      await page.fill('#tableRows',String(rows));
      await page.fill('#tableColumns',String(columns));
      await page.fill('#tableLabel','tab:data');
      await page.waitForSelector('#tableApply:enabled');
      await page.locator('#tablePreview canvas').first().waitFor();
      assert(await page.isHidden('#tableError'));
      assert.equal(await source.inputValue(),normalized);
      assert.equal(await cells.count(),0);
    };
    await preview(true);
    await page.click('#tableCancel');
    await dialog.waitFor({state:'hidden'});
    assert.equal(await save(),original);
    await preview(false);
    if (project && process.env.PAGETEX_TABLE_SCREENSHOT)
      await dialog.screenshot({path:process.env.PAGETEX_TABLE_SCREENSHOT});
    await page.click('#tableApply');
    await dialog.waitFor({state:'hidden'});
    await ready();

    const saved=await save();
    assert(saved.startsWith(original.slice(0,at)));
    assert(saved.endsWith(original.slice(at)));
    const block=saved.slice(at,saved.length-(original.length-at));
    if (project) assert(!/(?<!\r)\n/.test(block));
    assert.match(block,/^(?:\s|%[^\r\n]*)*\\begin\{table\}[\s\S]*\\end\{table\}(?:\s|%[^\r\n]*)*$/);
    assert.match(block,/\\begin\{tabular\}[\s\S]*\\end\{tabular\}/);
    assert.match(block,/\\caption\s*\{Sample readings\.\}[\s\S]*\\label\s*\{tab:data\}/);
    assert.equal((block.match(/\\label\b/g)??[]).length,1);
    const following=saved.indexOf('signal remains');
    assert(await page.locator('.hit[data-offset="'+following+'"][data-file="'+file+'"]').isVisible());

    await page.click('#undo');
    await ready();
    assert.equal(await cells.count(),0);
    assert.equal(await save(),original);
    await page.click('#redo');
    await ready();
    assert.equal(await save(),saved);
    const cell=(row,column)=>page.locator('.cell[data-file="'+file+'"][data-row="'+row+'"][data-column="'+column+'"]');
    assert.equal(await cells.count(),rows*columns);
    for (let row=1;row<=rows;row++) for (let col=1;col<=columns;col++)
      assert(await cell(row,col).isVisible());

    // Route a real pointer double-click through the centre of a blank cell.
    const last=cell(rows,columns);
    const start=+await last.getAttribute('data-source');
    assert.equal(+await last.getAttribute('data-end'),start);
    await last.scrollIntoViewIfNeeded();
    const {x,y,width,height}=await last.boundingBox();
    assert(width>50 && height>10,'A blank cell should be clickable across the grid square');
    await page.mouse.dblclick(x+width/2,y+height/2);
    await applyEdit('cell','','42');
    const filled=saved.slice(0,start)+'42'+saved.slice(start);
    assert.equal(await save(),filled);
    await page.locator('.caption[data-kind="table"]').first().dblclick();
    await applyEdit('caption',caption,revised);
    const edited=filled.replace(caption,revised);
    assert.equal(await save(),edited);
    const pdf=execFileSync('.venv/bin/python',['-c',
      'import pymupdf,sys; print(" ".join(" ".join(p.get_text().split()) for p in pymupdf.open(sys.argv[1])))',
      await download('#savePdf')],{encoding:'utf8'});
    assert.match(pdf,/See Table 1\./);
    assert.match(pdf,/Table 1: Revised readings\./);
    assert.match(pdf,/\b42\b/);
    assert.match(pdf,/The measured signal remains stable\./);

    const refAt=edited.indexOf('measured');
    await page.locator('.hit[data-file="'+file+'"][data-offset="'+refAt+'"]').click({position:{x:1,y:4}});
    await page.click('#insertRef');
    await page.selectOption('#refList','tab:data');
    await page.click('#refForm [type=submit]');
    await ready();
    assert.equal(await save(),edited.slice(0,refAt)+'Table~\\ref{tab:data} '+edited.slice(refAt));
  }
  assert.deepEqual(errors,[]);
  console.log('PASS table insertion, 1x1 and 2x3, standalone and included sources, CRLF, invalid sizes, duplicate label, preview, cancel, editable cells and caption, reference, PDF, ZIP and undo/redo');
}
(async()=>{
  const browser=await chromium.launch({channel:'chrome',chromiumSandbox:true});
  try {await exercise(browser);} finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
