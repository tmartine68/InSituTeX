// Run against an isolated live.py. Only disposable synthetic files are opened.
const assert=require('node:assert/strict');
const fs=require('node:fs'), os=require('node:os'), path=require('node:path');
const {chromium}=require('playwright');

async function exercise(page,dir) {
  const errors=[];
  page.setDefaultTimeout(30000);
  page.on('pageerror',e=>errors.push(e.message));
  const ready=()=>page.waitForFunction(()=>document.body.dataset.state==='ready' && rendered===revision);
  const changed=async id=>{
    const before=await page.evaluate(()=>revision);
    await page.click('#'+id);
    await page.waitForFunction(r=>revision>r && rendered===revision &&
      document.body.dataset.state==='ready',before);
    assert.equal(await page.evaluate(()=>revision),before+1,id+' should make one change');
  };
  const match=async (text,n)=>{
    await page.fill('#findQuery',text);
    assert.equal(await page.textContent('#findCount'),'1 of '+n,text);
  };
  const replaceBar=async ()=>{
    if (await page.isHidden('#findBar')) await page.click('#findToggle');
    if (await page.isHidden('#replaceQuery')) await page.click('#replaceToggle');
  };
  const filesNow=()=>page.evaluate(()=>doc.project.files);
  const history=()=>page.evaluate(()=>[revision,undoStack.length,redoStack.length]);
  async function keysUndo() {
    const before=await page.evaluate(()=>revision);
    await page.keyboard.press('Control+z');
    await page.waitForFunction(r=>revision===r+1 && rendered===revision,before);
  }

  await page.goto('http://127.0.0.1:'+(process.env.INSITUTEX_PORT||8768)+'/');
  await ready();
  const solo='\\documentclass{article}\n\\begin{document}\nGrain grain GRAIN again.\n\\end{document}\n';
  await page.setInputFiles('#openFile',{name:'solo.tex',mimeType:'text/plain',buffer:Buffer.from(solo)});
  await page.waitForFunction(()=>doc.name==='solo.tex');
  await ready();
  await replaceBar();
  await match('grain',3);
  await page.click('#findCase');
  assert.equal(await page.textContent('#findCount'),'1 of 1');
  await page.click('#findCase');
  await page.click('#findNext');
  await page.fill('#replaceQuery','stone');
  assert.equal(await page.textContent('#findCount'),'2 of 3');
  await changed('replaceOne');
  const second=solo.replace('grain','stone');
  assert.equal(await page.evaluate(()=>doc.source),second);
  assert(await page.isVisible('#replaceQuery'));
  assert.equal(await page.textContent('#findCount'),'2 of 2');
  assert.equal(await page.evaluate(()=>doc.source.slice(selection.a,selection.b)),'GRAIN');
  await page.fill('#replaceQuery','');
  await changed('replaceOne');
  assert.equal(await page.evaluate(()=>doc.source),second.replace('GRAIN',''));
  await keysUndo();
  assert.equal(await page.evaluate(()=>doc.source),second);
  await changed('undo');
  assert.equal(await page.evaluate(()=>doc.source),solo);
  // Inserting the needle must advance past any newly created matches.
  await replaceBar();
  await match('grain',3);
  await page.fill('#replaceQuery','grain grain');
  await changed('replaceOne');
  assert.equal(await page.textContent('#findCount'),'3 of 4');
  await changed('undo');
  assert.equal(await page.evaluate(()=>doc.source),solo);
  if (await page.isVisible('#findBar')) await page.click('#findClose');

  // A late preview must not publish a cancelled transaction.
  await replaceBar();
  await match('grain',3);
  await page.fill('#replaceQuery','cancelled');
  const initial=await history();
  let release;
  const held=new Promise(resolve=>{release=resolve;});
  await page.route('**/render',async route=>{await held; await route.continue();},{times:1});
  const started=page.waitForRequest('**/render');
  await page.click('#replaceAll');
  try {
    await started;
    assert(await page.isDisabled('#replaceAll'));
    await page.click('#findClose');
  } finally {release();}
  await (await (await started).response()).finished();
  await page.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
  assert.deepEqual(await history(),initial);
  assert.equal(await page.evaluate(()=>doc.source),solo);

  const root='paper/main.tex', body='chapters/text.tex', other='appendix/text.tex', bib='refs/items.bib';
  const files={
    [root]:['\\documentclass{article}','\\newcommand{\\generated}{Ceramic zircon}',
      '\\begin{document}','\\input{chapters/text}','\\newpage','\\input{appendix/text}',
      '\\newpage','\\generated{}','\\bibliographystyle{plain}','\\bibliography{refs/items}',
      '\\end{document}',''].join('\r\n'),
    [body]:'% 🧪 Ceramic stays in a comment.\r\nCeramic and ceramic. Delta.\r\n',
    [other]:'% 🧪\r\nCeramic and clay. See the study \\cite{test}.\r\n',
    [bib]:'@book{test,author={Marin, Elena},title={Methods},publisher={Delta},year=2004}\r\n'
  };
  for (const [name,text] of Object.entries(files)) {
    const file=path.join(dir,name);
    fs.mkdirSync(path.dirname(file),{recursive:true});
    fs.writeFileSync(file,text);
  }
  await page.setInputFiles('#openFile',path.join(dir,root));
  await page.waitForSelector('#folderDialog');
  const chooser=page.waitForEvent('filechooser');
  await page.click('#chooseFolder');
  await (await chooser).setFiles(dir);
  await page.waitForSelector('.hit[data-file="'+other+'"]');
  await ready();
  assert.deepEqual(await filesNow(),files);
  const start=await history();
  await page.keyboard.press('Alt+Meta+f');
  await page.waitForSelector('#replaceQuery');
  await match('zircon',1);
  assert(await page.isDisabled('#replaceOne'));
  assert(await page.isDisabled('#replaceAll'));
  assert.deepEqual(await history(),start);

  // Replace only the three editable instances. Preserve both the comment
  // and the macro that produced the fourth visible occurrence.
  await match('ceramic',4);
  await page.fill('#replaceQuery','40% & $5');
  if (process.env.REPLACE_CAPTURE) await page.screenshot({path:process.env.REPLACE_CAPTURE});
  await changed('replaceAll');
  const literal='40\\% \\& \\$5';
  const revised={...files,[body]:files[body].replace('Ceramic and ceramic',literal+' and '+literal),
    [other]:files[other].replace('Ceramic',literal)};
  assert.deepEqual(await filesNow(),revised);
  assert.match(await page.textContent('#replaceStatus'),/Replaced 3.*1 protected/);
  assert.equal((await history())[1],start[1]+1);
  await changed('undo');
  assert.deepEqual(await filesNow(),files);
  await changed('redo');
  assert.deepEqual(await filesNow(),revised);
  await changed('undo');
  assert.deepEqual(await filesNow(),files);

  // In Source, a command stays raw in both the LaTeX and the BibTeX file.
  await replaceBar();
  await page.selectOption('#findScope','source');
  await match('Delta',2);
  const beforeFailure=await history();
  await page.fill('#replaceQuery','\\ThisIsNotACommand');
  await page.click('#replaceAll');
  await page.waitForSelector('#replaceStatus.problem');
  assert.deepEqual(await history(),beforeFailure);
  assert.deepEqual(await filesNow(),files);
  const raw='\\emph{Nova}';
  await page.fill('#replaceQuery',raw);
  await changed('replaceAll');
  assert.deepEqual(await filesNow(),{...files,
    [body]:files[body].replace('Delta',raw),[bib]:files[bib].replace('Delta',raw)});
  await changed('undo');
  assert.deepEqual(await filesNow(),files);

  // A draft never becomes a project-wide replacement or a typeset edit.
  if (await page.isVisible('#findBar')) await page.click('#findClose');
  if (await page.isHidden('#sourcePanel')) await page.click('#sourceToggle');
  await page.selectOption('#projectFile',body);
  const draft=files[body].replace(/\r\n/g,'\n')+'Extra Delta.\n';
  await page.fill('#source',draft);
  const prior=await history();
  await replaceBar();
  await match('Delta',2);
  assert(await page.isDisabled('#findScope'));
  await page.fill('#replaceQuery','Omega');
  await page.click('#replaceAll');
  assert.equal(await page.inputValue('#source'),draft.replaceAll('Delta','Omega'));
  assert.equal(await page.evaluate(()=>draft()),true);
  assert.deepEqual(await history(),prior);
  assert.deepEqual(await filesNow(),files);
  await page.keyboard.press('Escape');
  await page.keyboard.press('Meta+z');
  assert.equal(await page.inputValue('#source'),draft);
  assert.deepEqual(errors,[]);
  console.log('PASS Replace and advance, deletion, nested Replace All, generated text, escaping, raw source, CRLF, draft and undo/redo');
}

(async()=>{
  const browser=await chromium.launch({channel:'chrome',chromiumSandbox:true});
  const dir=fs.mkdtempSync(path.join(os.tmpdir(),'insitu-replace-'));
  try {
    const page=await browser.newPage({viewport:{width:1420,height:900}});
    try {await exercise(page,dir);}
    catch (e) {
      console.error(await page.locator('#status,#notice,#findCount,#findLocation,#missingFiles').allTextContents());
      throw e;
    }
  } finally {
    await browser.close();
    fs.rmSync(dir,{recursive:true,force:true});
  }
})().catch(e=>{console.error(e);process.exitCode=1;});
