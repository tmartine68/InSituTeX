// Run from the repository root against In Situ TeX with Chrome and Playwright.
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const {execFileSync}=require('node:child_process');

async function exercise(browser) {
  const page=await browser.newPage({viewport:{width:1320,height:900}});
  page.setDefaultTimeout(20000);
  const errors=[];
  let renders=0;
  page.on('pageerror',e=>errors.push(e.message));
  page.on('request',r=>{if (r.url().endsWith('/render')) renders++;});
  const file=([name,text])=>({name,mimeType:'text/plain',buffer:Buffer.from(text)});
  const row=key=>page.locator('.libraryRow[data-key="'+key+'"]');
  const field=name=>page.locator('#libraryFields [name="'+name+'"]');
  const ready=()=>page.waitForFunction(()=>document.body.dataset.state==='ready' && revision===rendered);
  const library=async()=>{
    await page.click('#library');
    await page.waitForSelector('#libraryDialog[open]');
  };
  const close=async()=>{
    await page.click('#libraryClose');
    await page.waitForSelector('#libraryDialog',{state:'hidden'});
  };
  async function apply() {
    const before=await page.evaluate(()=>revision);
    await page.click('#libraryApply');
    await page.waitForFunction(r=>revision>r && revision===rendered,before);
    assert.equal(await page.evaluate(()=>revision),before+1);
    assert(await page.isVisible('#libraryDialog'));
    assert(await page.isHidden('#libraryError'));
  }
  async function download(id) {
    const pending=page.waitForEvent('download');
    await page.click(id);
    return pending;
  }
  async function exportedBib(name,expected) {
    const bib=await download('#librarySave');
    assert.equal(bib.suggestedFilename(),name);
    assert.deepEqual(fs.readFileSync(await bib.path()),Buffer.from(expected));
  }
  async function zip(expected) {
    const path=await (await download('#saveTex')).path();
    const names=execFileSync('unzip',['-Z1',path],{encoding:'utf8'}).trim().split('\n');
    assert.deepEqual(names.sort(),Object.keys(expected).sort());
    for (const [name,text] of Object.entries(expected))
      assert.deepEqual(execFileSync('unzip',['-p',path,name]),Buffer.from(text),name);
  }

  await page.goto('http://127.0.0.1:8768/');
  await ready();
  const sample=await page.inputValue('#source'), initial=renders;
  const external='@book{atlas, title="New atlas", author={Vale, Ana}, year=2005, publisher={Press}}\n';
  await library();
  const chooser=page.waitForEvent('filechooser');
  await page.click('#libraryOpen');
  await (await chooser).setFiles(file(['atlas.bib',external]));
  await row('atlas').click();
  await field('title').fill('Revised atlas');
  await exportedBib('atlas.bib',external.replace('New atlas','Revised atlas'));
  await close();
  assert.equal(await page.inputValue('#source'),sample);
  assert.equal(await page.textContent('#saveLabel'),'Save .tex');
  assert.equal(renders,initial,'Opening a separate database should not typeset the sample');

  const primary=[
    '% Preserve the comment, field spelling, braces and line endings.',
    '@string{season = "March"}',
    '@article{paper:1988,',
    '  author = {Bell, Jane and {Rock and Ice Group}},',
    '  TiTLe = {Initial {NMR} results},',
    '  journal = "Testing Letters",',
    '  month = season,',
    '  annote = {Unchanged {private} detail},',
    '  year = 1988,',
    '}',
    '@misc{nearby, title={Initial {NMR} results}, year=1988}',''
  ].join('\r\n');
  const second='@book{other, title={Methods}, author={Doe, Pat}, year=2011, publisher={House}}\n'+
    '@misc{spare, title="Unused note", year=2002}\n';
  const files={
    'main.tex':'\\documentclass{article}\n\\begin{document}\n\\input{chapter}\n'+
      '\\bibliographystyle{plain}\n\\bibliography{primary,second}\n\\end{document}\n',
    'chapter.tex':'The two experiments agree~\\cite{paper:1988,other}.\n',
    'primary.bib':primary,'second.bib':second
  };
  await page.setInputFiles('#openFile',Object.entries(files).map(file));
  const citation=page.locator('.citation[data-file="chapter.tex"]').first();
  await citation.waitFor();
  await ready();
  const before=renders;
  await library();
  assert.equal(await page.locator('.libraryRow').count(),4);
  await page.fill('#librarySearch','bell');
  await row('paper:1988').click();
  assert.equal(await page.locator('.libraryRow').count(),1);
  await page.fill('#librarySearch','');
  await row('paper:1988').click();
  assert.equal(await field('author').inputValue(),'Bell, Jane\n{Rock and Ice Group}');
  assert.equal(await field('title').inputValue(),'Initial {NMR} results');
  assert.equal(await field('year').inputValue(),'1988');
  if (process.env.PAGETEX_LIBRARY_SCREENSHOT)
    await page.locator('#libraryDialog').screenshot({path:process.env.PAGETEX_LIBRARY_SCREENSHOT});
  await field('title').fill('Unbalanced {NMR');
  if (await page.isEnabled('#libraryApply')) await page.click('#libraryApply');
  await page.waitForSelector('#libraryError');
  assert.deepEqual(await page.evaluate(()=>doc.project.files),files);
  await page.click('#libraryReset');
  assert.equal(await field('title').inputValue(),'Initial {NMR} results');
  await field('title').fill('Updated {NMR} results');
  await field('author').fill('Bell, Jo\nVega, Leo');
  await field('journal').fill('Model Letters');
  await field('year').fill('2024');
  await field('doi').fill('10.1234/example');
  assert.equal(renders,before,'Field edits should not trigger individual renders');
  await apply();
  const revised=primary.replace('Bell, Jane and {Rock and Ice Group}','Bell, Jo and Vega, Leo')
    .replace('Initial {NMR}','Updated {NMR}').replace('Testing Letters','Model Letters')
    .replace('year = 1988,','year = 2024,\r\n  doi = {10.1234/example},');
  const edited={...files,'primary.bib':revised};
  await exportedBib('primary.bib',revised);
  await close();
  await zip(edited);
  const pdf=await (await download('#savePdf')).path();
  const text=execFileSync('.venv/bin/python',['-c',
    'import sys,pymupdf; print(" ".join(p.get_text() for p in pymupdf.open(sys.argv[1])))',pdf],
    {encoding:'utf8'});
  for (const term of ['Vega','Updated','NMR','2024','2011']) assert(text.includes(term),text);
  assert(!text.includes('1988') && !text.includes('Initial'),text);
  await citation.dblclick();
  const picker=page.locator('#citeList label').filter({has:page.locator('input[value="paper:1988"]')});
  await picker.waitFor();
  assert.match(await picker.innerText(),/Updated NMR results/);
  assert(await picker.locator('input').isChecked());
  await page.click('#citeCancel');
  await page.click('#undo');
  await ready();
  await zip(files);
  await page.click('#redo');
  await ready();
  await zip(edited);

  // An active .bib also travels as the request's source. A stale value
  // here would replace the change during typesetting or ZIP export.
  await page.click('#sourceToggle');
  await page.selectOption('#projectFile','second.bib');
  await library();
  await row('spare').click();
  await field('title').fill('Revised note');
  await apply();
  await close();
  const updated=second.replace('Unused note','Revised note');
  assert.equal(await page.inputValue('#projectFile'),'second.bib');
  assert.equal(await page.inputValue('#source'),updated);
  await zip({...edited,'second.bib':updated});
  await page.click('#undo');
  await ready();
  assert.equal(await page.inputValue('#source'),second);
  await page.click('#cancel');

  // Opening the library while picking references must not apply or lose
  // the pending citation. Update two files as a single undoable revision.
  await citation.dblclick();
  await page.locator('#citeList input[value="spare"]').check();
  await page.click('#citeLibrary');
  await row('spare').click();
  await page.selectOption('#libraryType','book');
  await field('publisher').fill('Press');
  await page.selectOption('#libraryFile','primary.bib');
  await row('nearby').click();
  await field('title').fill('A different study');
  await page.selectOption('#libraryFile','second.bib');
  await row('spare').click();
  assert.equal(await field('publisher').inputValue(),'Press');
  await apply();
  await close();
  assert(await page.locator('#citeList input[value="spare"]').isChecked());
  assert.match(await page.innerText('#citeList'),/A different study/);
  await page.click('#citeCancel');
  await zip({...edited,'primary.bib':revised.replace('Initial {NMR} results','A different study'),
    'second.bib':second.replace('@misc{spare','@book{spare').replace('year=2002}', 'year=2002, publisher={Press}}')});
  await page.click('#undo');
  await ready();
  await zip(edited);

  // A failed bibliography build cannot commit a draft or disturb the page.
  await library();
  await row('paper:1988').click();
  await field('title').fill('Bad \\InSituTeXInvalidCommand');
  await page.click('#libraryApply');
  await page.waitForSelector('#libraryError');
  assert.deepEqual(await page.evaluate(()=>doc.project.files),edited);
  await page.click('#libraryReset');
  await close();
  await zip(edited);
  assert.deepEqual(errors,[]);
  console.log('PASS standalone and linked libraries, author fields, CRLF, PDF, Cite, ZIP, undo, redo, type changes, batch edits and rollback');
}

(async()=>{
  const browser=await chromium.launch({channel:'chrome',chromiumSandbox:true});
  try {await exercise(browser);} finally {await browser.close();}
})().catch(err=>{console.error(err);process.exitCode=1;});
