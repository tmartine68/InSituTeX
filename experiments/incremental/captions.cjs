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
  const edit=async (line,file,text,body,kind='figure')=>{
    // Pick by page and line first. Identical captions must lead to different files.
    await line.dblclick();
    await dialog.waitFor();
    assert.equal(await line.getAttribute('data-kind'),kind);
    assert.equal(await page.innerText('#captionTitle'),'Edit '+kind+' caption');
    assert.equal(await line.getAttribute('data-file'),file);
    assert.equal(await line.getAttribute('data-source'),String(text.indexOf(body)));
    assert.equal(await input.inputValue(),body.replaceAll('\r\n','\n'));
    assert(await source.isHidden());
  };
  const apply=async body=>{
    await input.fill(body.replaceAll('\r\n','\n'));
    await page.click('#captionApply');
    await dialog.waitFor({state:'hidden'});
    await ready();
  };
  const download=async id=>{
    const pending=page.waitForEvent('download');
    await page.click(id);
    return (await pending).path();
  };
  const pdfText=async()=>execFileSync('.venv/bin/python',['-c',
    'import pymupdf,sys; print(" ".join(" ".join(p.get_text().split()) for p in pymupdf.open(sys.argv[1])))',
    await download('#savePdf')],{encoding:'utf8'});
  const zip=async files=>{
    const name=await download('#saveTex');
    assert.deepEqual(execFileSync('unzip',['-Z1',name],{encoding:'utf8'}).trim().split('\n').sort(),
                     Object.keys(files).sort());
    for (const [file,text] of Object.entries(files))
      assert.deepEqual(execFileSync('unzip',['-p',name,file]),Buffer.from(text));
  };
  await page.goto('http://127.0.0.1:8768/');
  await ready();

  const header='\\documentclass{article}\n% 🧪 Source offsets use UTF-16.\n\\begin{document}\n';
  const end='\\end{document}\n';
  const figure=(body,key,optional='')=>[
    '\\begin{figure}[!ht]','\\centering','\\rule{3cm}{1cm}',
    '\\caption'+optional+'{'+body+'}','\\label{fig:'+key+'}','\\end{figure}',''
  ].join('\n');
  const plain='A short figure caption.';
  const single=header+'Opening words.\n'+figure(plain,'one')+end;
  await open({'single.tex':single});
  const first=page.locator('.page').first().locator('.caption').first();
  const image=page.locator('.page img').first();
  const original=await image.getAttribute('src');
  await edit(first,'single.tex',single,plain);
  await input.fill('Discard this change.');
  await page.click('#captionCancel');
  await dialog.waitFor({state:'hidden'});
  assert.equal(await source.inputValue(),single);
  await edit(first,'single.tex',single,plain);
  await input.fill('\\UnknownInSituTeXCaption');
  await page.click('#captionApply');
  await page.waitForSelector('#captionError');
  assert(await dialog.isVisible());
  assert.equal(await source.inputValue(),single);
  assert(original===await image.getAttribute('src'));
  // This would compile as a short caption followed by text outside the
  // command. The verified source range must still cover the complete edit.
  await input.fill('Partial caption}{Unintended text');
  await page.click('#captionApply');
  await page.locator('#captionError',{hasText:'verify the edited caption'}).waitFor();
  assert.equal(await source.inputValue(),single);
  const revised='Revised \\emph{caption} for $x^2$.';
  const preview=page.locator('#captionPreview canvas');
  const snapshot=await preview.evaluate(c=>c.toDataURL());
  await input.fill(revised);
  await page.locator('#captionStatus',{hasText:'Live'}).waitFor();
  assert(snapshot!==await preview.evaluate(c=>c.toDataURL()));
  assert.equal(await source.inputValue(),single);
  await page.keyboard.press('Meta+Enter');
  await dialog.waitFor({state:'hidden'});
  await ready();
  assert(original!==await image.getAttribute('src'));
  assert.equal(await page.textContent('#saveLabel'),'Save .tex');
  assert.deepEqual(fs.readFileSync(await download('#saveTex')),Buffer.from(single.replace(plain,revised)));
  const embedded=single.replace(plain+'}\n\\label{fig:one}', '\\label{fig:one} '+plain+'}');
  await open({'embedded.tex':embedded});
  await first.dblclick();
  await dialog.waitFor();
  assert.equal(await input.inputValue(),plain);
  await apply('Replacement text.');
  assert.equal(await source.inputValue(),embedded.replace(plain,'Replacement text.'));

  const rows='\\begin{tabular}{lr}\nSample & Value \\\\ \\hline\nAlpha & 42 \\\\\nBeta & 17\n\\end{tabular}\n';
  const title='Sample readings at $T=20$.';
  const table=header+'\\begin{table}[!ht]\n\\centering\n\\caption{'+title+'}\\label{tab:top}\n'+
    rows+'\\end{table}\n'+end;
  await open({'top.tex':table});
  await edit(first,'top.tex',table,title,'table');
  const tablePreview=await preview.evaluate(c=>c.toDataURL());
  const updated=title.replace('Sample','Calibrated');
  await input.fill(updated);
  await page.locator('#captionStatus',{hasText:'Live'}).waitFor();
  assert(tablePreview!==await preview.evaluate(c=>c.toDataURL()));
  if (process.env.PAGETEX_TABLE_SCREENSHOT)
    await dialog.screenshot({path:process.env.PAGETEX_TABLE_SCREENSHOT});
  await page.click('#captionCancel');
  await dialog.waitFor({state:'hidden'});
  assert.equal(await source.inputValue(),table);
  await edit(first,'top.tex',table,title,'table');
  await apply(updated);
  assert.deepEqual(fs.readFileSync(await download('#saveTex')),Buffer.from(table.replace(title,updated)));

  // Identical captions of different kinds. Only the table's long argument changes.
  const mixed=header+'See Figure~\\ref{fig:one} and Table~\\ref{tab:bottom}.\n'+
    figure(title,'one')+'\\input{results}\n'+end;
  const results=('\\begin{table*}[!ht]\n\\centering\n'+rows+
    '\\caption[Short title]{'+title+'}\\label{tab:bottom}\n\\end{table*}\n').replaceAll('\n','\r\n');
  const project={'mixed.tex':mixed,'results.tex':results};
  await open(project);
  await edit(page.locator('.caption[data-kind="table"]').first(),'results.tex',results,title,'table');
  await apply(updated);
  assert.match(await page.innerText('#status'),/Incremental/);
  await zip({...project,'results.tex':results.replace(title,updated)});
  const output=await pdfText();
  assert.match(output,/Figure 1 and Table 1/);
  assert.match(output,/Figure 1: Sample/);
  assert.match(output,/Table 1: Calibrated/);
  assert.match(output,/Alpha 42 Beta 17/);
  await page.click('#undo');
  await ready();
  await zip(project);
  await edit(page.locator('.caption[data-kind="figure"]').first(),'mixed.tex',mixed,title);
  await page.click('#captionCancel');
  await dialog.waitFor({state:'hidden'});

  const body='Measured \\textbf{signal at $x^{2}$} for several independent samples.\n'+
    'The same description is repeated in a different source file on the next page.';
  const main=header+'See Figures~\\ref{fig:one} and~\\ref{fig:two}.\n'+
    figure(body,'one')+'\\clearpage\n\\input{chapter}\n'+end;
  const chapter=('% 🧪 Keep this comment and all line endings.\nChapter text.\n'+
    figure(body,'two','[Short \\emph{title}]')).replaceAll('\n','\r\n');
  const files={'main.tex':main,'chapter.tex':chapter};
  await open(files);
  assert.equal(await page.locator('.page').count(),2);
  await page.click('#plus');
  const lines=page.locator('.page').nth(1).locator('.caption');
  assert(await lines.count()>=2,'Wrapped caption must be clickable on each line');
  const chapterBody=body.replaceAll('\n','\r\n');
  await edit(lines.last(),'chapter.tex',chapter,chapterBody);
  if (process.env.PAGETEX_CAPTION_SCREENSHOT)
    await dialog.screenshot({path:process.env.PAGETEX_CAPTION_SCREENSHOT});
  assert.equal(await page.inputValue('#projectFile'),'chapter.tex');
  const newBody=chapterBody.replace('Measured','Updated');
  await apply(newBody);
  assert.match(await page.innerText('#status'),/Incremental/);
  const modified={...files,'chapter.tex':chapter.replace(chapterBody,newBody)};
  await zip(modified);
  const text=await pdfText();
  assert.match(text,/Figures 1 and 2/);
  assert.match(text,/Figure 1: Measured/);
  assert.match(text,/Figure 2: Updated/);
  await page.click('#undo');
  await ready();
  await zip(files);
  await page.click('#redo');
  await ready();
  await zip(modified);
  await edit(first,'main.tex',main,body);
  await page.keyboard.press('Escape');
  await dialog.waitFor({state:'hidden'});
  await page.click('#sourceToggle');
  const draft=main+'% Unapplied edit';
  await source.fill(draft);
  await lines.first().dblclick();
  assert(await dialog.isHidden());
  assert.equal(await source.inputValue(),draft);
  assert.equal(await page.inputValue('#projectFile'),'main.tex');
  assert.deepEqual(errors,[]);
  console.log('PASS figure and table captions, cancel, error recovery, wrapped repeats, CRLF, ZIP, PDF, undo/redo and source drafts');
}
(async()=>{
  const browser=await chromium.launch({channel:'chrome',chromiumSandbox:true});
  try {await exercise(browser);} finally {await browser.close();}
})().catch(err=>{console.error(err);process.exitCode=1;});
