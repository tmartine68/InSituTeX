// Run from the repository root against In Situ TeX on port 8768.
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const {execFileSync}=require('node:child_process');

async function exercise(browser) {
  const page=await browser.newPage({viewport:{width:1300,height:900}});
  page.setDefaultTimeout(20000);
  const errors=[];
  page.on('pageerror',err=>errors.push(err.message));
  const dialog=page.locator('#captionDialog'), input=page.locator('#captionInput');
  const source=page.locator('#source');
  const ready=()=>page.waitForSelector('body[data-state=ready] #savePdf:enabled');
  const open=async files=>{
    const old=await page.getAttribute('#pages','data-revision');
    await page.setInputFiles('#openFile',Object.entries(files).map(([name,text])=>
      ({name,mimeType:'text/plain',buffer:Buffer.from(text)})));
    await page.waitForFunction(r=>document.querySelector('#pages').dataset.revision!==r,old);
    await ready();
  };
  const edit=async (row,column,file,start,body)=>{
    const cell=page.locator('.cell[data-row="'+row+'"][data-column="'+column+'"]').last();
    await cell.scrollIntoViewIfNeeded();
    assert.equal(await cell.getAttribute('data-file'),file);
    assert.equal(await cell.getAttribute('data-source'),String(start));
    // Exercise real pointer routing, including prose hits above the cell.
    const {x,y,width,height}=await cell.boundingBox();
    await page.mouse.dblclick(x+width/2,y+height/2);
    await dialog.waitFor();
    assert.match(await page.innerText('#captionTitle'),/^Edit table cell/);
    assert.equal(await input.inputValue(),body);
    assert(await source.isHidden());
  };
  const closed=async()=>{
    await dialog.waitFor({state:'hidden'});
    await ready();
  };
  const save=async()=>{
    const pending=page.waitForEvent('download');
    await page.click('#saveTex');
    return (await pending).path();
  };
  await page.goto('http://127.0.0.1:8768/');
  await ready();
  const preamble='\\documentclass{article}\n% 🧪 UTF-16 offsets\n';
  const begin='\\begin{document}\n', end='\\end{document}\n';
  const single=preamble+begin+'\\begin{tabular}{lr}\nSample & Value \\\\ \\hline\n'+
    'Alpha & 42 \\\\\nBeta & 42\n\\end{tabular}\n'+end;
  await open({'single.tex':single});
  const number=()=>edit(3,2,'single.tex',single.lastIndexOf('42'),'42');
  await number();
  await input.fill('99');
  await page.click('#captionCancel');
  await closed();
  assert.equal(await source.inputValue(),single);
  await number();
  for (const invalid of ['42 & 73','42 \\\\ Extra']) {
    await input.fill(invalid);
    await page.click('#captionApply');
    await page.waitForSelector('#captionError');
    assert(await dialog.isVisible());
    assert.equal(await source.inputValue(),single);
  }
  const snapshot=()=>page.locator('#captionPreview canvas').first().evaluate(c=>c.toDataURL());
  const before=await snapshot();
  await input.fill('73');
  await page.locator('#captionStatus',{hasText:'Live'}).waitFor();
  assert(before!==await snapshot());
  assert.equal(await source.inputValue(),single);
  await page.keyboard.press('Meta+Enter');
  await closed();
  assert.deepEqual(fs.readFileSync(await save()),Buffer.from(single.replace('Beta & 42','Beta & 73')));

  // Clear the first repeated value, keeping the space before the row break.
  const numberStart=single.indexOf('42');
  await edit(2,2,'single.tex',numberStart,'42');
  await input.fill('');
  await page.click('#captionApply');
  await closed();
  const cleared=single.replace('Beta & 42','Beta & 73').replace('Alpha & 42','Alpha & ');
  assert.equal(await source.inputValue(),cleared);
  await page.click('#highlight');
  assert.equal(await page.locator('.cell.empty').count(),1);
  await edit(2,2,'single.tex',numberStart+1,'');
  await input.fill('17');
  await page.click('#captionApply');
  await closed();
  assert.equal(await source.inputValue(),cleared.slice(0,numberStart+1)+'17'+cleared.slice(numberStart+1));
  await page.click('#highlight');

  const span=preamble+begin+'\\begin{tabular}{lcr}\n'+
    '\\multicolumn{2}{c}{Shared} & 2 \\\\\nA & B & 3 \\\\\n\\end{tabular}\n'+end;
  await open({'span.tex':span});
  await edit(1,1,'span.tex',span.indexOf('Shared'),'Shared');
  await input.fill('New heading');
  await page.click('#captionApply');
  await closed();
  assert.equal(await source.inputValue(),span.replace('Shared','New heading'));

  const main=preamble+'\\usepackage{booktabs}\n'+begin+'\\input{results}\n'+end;
  const original='\\textbf{Sample A}', revised='\\textbf{A \\& B} at $x^2$';
  const child=[
    '% 🧪 Keep this comment and CRLF.', '\\begin{table}[!ht]', '\\centering',
    '\\caption[Summary]{Sample readings.}\\label{tab:results}',
    '\\begin{tabular}{p{4cm}r}', '\\toprule', 'Name & Value \\\\', '\\midrule',
    original+' & 10 \\\\[3pt]', '  '+original+'   & 20 \\\\', '\\bottomrule',
    '\\end{tabular}', '\\end{table}', ''
  ].join('\r\n');
  const checkProject=async expected=>{
    const zip=await save();
    for (const [name,text] of Object.entries({'main.tex':main,'results.tex':expected}))
      assert.deepEqual(execFileSync('unzip',['-p',zip,name]),Buffer.from(text));
  };
  await open({'main.tex':main,'results.tex':child});
  await page.click('#plus');
  const start=child.lastIndexOf(original);
  await edit(3,1,'results.tex',start,original);
  assert.equal(await page.inputValue('#projectFile'),'results.tex');
  await input.fill(revised);
  await page.locator('#captionStatus',{hasText:'Live'}).waitFor();
  if (process.env.PAGETEX_CELL_SCREENSHOT)
    await dialog.screenshot({path:process.env.PAGETEX_CELL_SCREENSHOT});
  await page.click('#captionApply');
  await closed();
  const modified=child.slice(0,start)+revised+child.slice(start+original.length);
  await checkProject(modified);
  await page.click('#undo');
  await ready();
  await checkProject(child);
  await page.click('#redo');
  await ready();
  await checkProject(modified);
  await edit(3,1,'results.tex',start,revised);
  await page.keyboard.press('Escape');
  await closed();
  await page.locator('.caption[data-kind="table"]').first().dblclick();
  await dialog.waitFor();
  assert.equal(await input.inputValue(),'Sample readings.');
  assert.deepEqual(errors,[]);
  console.log('PASS table cells, preview, cancel, separators, duplicates, empty, multicolumn, formatting, CRLF, undo/redo and captions');
}
(async()=>{
  const browser=await chromium.launch({channel:'chrome',chromiumSandbox:true});
  try {await exercise(browser);} finally {await browser.close();}
})().catch(err=>{console.error(err);process.exitCode=1;});
