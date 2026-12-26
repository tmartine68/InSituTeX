// Start a local editor and use only the synthetic documents below.
const assert=require('node:assert/strict');
const {chromium}=require('playwright');

async function exercise(browser) {
  const page=await browser.newPage({viewport:{width:1430,height:900}});
  const errors=[];
  page.setDefaultTimeout(25000);
  page.on('pageerror',e=>errors.push(e.message));
  const ready=()=>page.waitForFunction(()=>document.body.dataset.state==='ready' && revision===rendered);
  const search=async (text,total)=>{
    await page.fill('#findQuery',text);
    assert.equal(await page.textContent('#findCount'),total?'1 of '+total:'No matches',text);
    assert.equal(await page.evaluate(()=>document.activeElement===$('findQuery')),true);
  };
  const check=async (ordinal,where)=>{
    assert.equal(await page.textContent('#findCount'),ordinal);
    assert.equal(await page.textContent('#findLocation'),where);
  };
  const keys=key=>page.keyboard.press(key);
  const state=()=>page.evaluate(()=>({files:doc.project?.files,source:doc.project?null:doc.source,
    revision,undo:undoStack.length,redo:redoStack.length}));
  const visible=async ()=>{
    assert(await page.locator('.findCurrent').first().evaluate(mark=>{
      const frame=canvas.getBoundingClientRect(),r=mark.getBoundingClientRect();
      return r.width>0 && r.height>0 && r.top>=frame.top && r.bottom<=frame.bottom;
    }));
  };
  await page.goto('http://127.0.0.1:'+(process.env.INSITUTEX_PORT||8768)+'/');
  await ready();
  const original=await state();
  await page.click('#findToggle');
  await search('electronic',2);
  await visible();
  await keys('Enter');
  await check('2 of 2','Page 1');
  await keys('Enter');
  await check('1 of 2','Page 1');
  await keys('Shift+Enter');
  await check('2 of 2','Page 1');
  await keys('Escape');
  assert(await page.isHidden('#findBar'));
  assert.equal(await page.locator('.findMatches,.findCurrent').count(),0);
  await keys('Control+g');
  await check('1 of 2','Page 1');
  await keys('Escape');
  await keys('Control+f');
  await search('ELECTRONIC',2);
  await page.click('#findCase');
  assert.equal(await page.textContent('#findCount'),'No matches');
  assert(await page.isDisabled('#findNext'));
  await page.click('#findCase');
  await search('electronic structure',1);
  assert.equal(await page.evaluate(()=>selection?.safe && doc.source.slice(selection.a,selection.b)),'electronic structure');
  await search('efficient',1);
  await search('[.*?] \\',0);
  assert.equal(await page.locator('.findMatches,.findCurrent').count(),0);
  await page.click('#findClose');
  assert.deepEqual(await state(),original);
  const files={
    'main.tex':'\\documentclass{article}\n\\begin{document}\n\\input{alpha}\n\\newpage\n\\input{beta}\n'+
      '\\newpage\n\\bibliographystyle{plain}\n\\bibliography{refs}\n\\end{document}\n',
    'alpha.tex':'% 🧪 Secret text\r\nPaper plane. An office in the \\emph{quiet} room.\\cite{key:1}\r\n',
    'beta.tex':'% 🧪 Secret text\r\nOther paper plane. A price of \\$5.00.\r\n',
    'refs.bib':'@article{key:1,author={Marin, Elena},title={A test},journal={Research},year={2004}}\n'
  };
  await page.setInputFiles('#openFile',Object.entries(files).map(([name,text])=>
    ({name,mimeType:'text/plain',buffer:Buffer.from(text)})));
  await page.waitForSelector('body[data-state=ready] .hit[data-file="beta.tex"]');
  const project=await state();
  await page.click('#editToggle');
  await page.click('#findMenu');
  await search('paper plane',2);
  await check('1 of 2','Page 1');
  await keys('Control+g');
  await check('2 of 2','Page 2');
  await visible();
  if (process.env.FIND_CAPTURE) await page.screenshot({path:process.env.FIND_CAPTURE});
  assert.deepEqual(await page.evaluate(()=>[doc.name,selection?.safe,doc.source.slice(selection.a,selection.b)]),
    ['beta.tex',true,'paper plane']);
  await keys('Control+Shift+g');
  await check('1 of 2','Page 1');
  await page.click('#findPrevious');
  await check('2 of 2','Page 2');
  await page.click('#findNext');
  await check('1 of 2','Page 1');
  await search('quiet room',1);
  assert.equal(await page.evaluate(()=>selection),null);
  await search('office',1);
  await search('$5.00',1);
  await check('1 of 1','Page 2');
  await search('Secret text',0);
  await search('Elena Marin',1);
  await check('1 of 1','Page 3');
  await visible();
  assert.deepEqual(await page.evaluate(()=>[selection,doc.cursor]),[null,null]);
  await page.selectOption('#findScope','source');
  await search('Secret text',2);
  await keys('Enter');
  await check('2 of 2','beta.tex');
  const selected=()=>page.evaluate(()=>input.value.slice(input.selectionStart,input.selectionEnd));
  assert.equal(await selected(),'Secret text');
  await search('\\cite{key:1}',1);
  assert.equal(await selected(),'\\cite{key:1}');
  await check('1 of 1','alpha.tex');
  assert(await page.locator('.selection.blocked').count());
  await search('Marin, Elena',1);
  await check('1 of 1','refs.bib');
  assert.equal(await selected(),'Marin, Elena');
  await search('Other paper',1);
  assert(await page.locator('.selection:not(.blocked)').count());
  assert.equal(await selected(),'Other paper');
  await keys('Escape');
  assert.equal(await page.evaluate(()=>document.activeElement===input),true);
  assert.deepEqual(await state(),project);
  const draft=await page.inputValue('#source')+'Draft-only token\n';
  await page.fill('#source',draft);
  await keys('Meta+f');
  await search('Draft-only',1);
  assert.equal(await selected(),'Draft-only');
  assert(await page.isDisabled('#findScope'));
  await search('Secret text',1);
  await check('1 of 1','Draft · beta.tex');
  await keys('Escape');
  assert.equal(await page.inputValue('#source'),draft);
  assert.deepEqual(await state(),project);
  await page.click('#applySource');
  await ready();
  await page.click('#cancel');
  await page.click('#findToggle');
  await search('Draft-only',1);
  await search('office',1); // unchanged page reused after editing the other chapter
  await page.click('#undo');
  await ready();
  assert(await page.isHidden('#findBar'));
  assert.equal(await page.locator('.findMatches,.findCurrent').count(),0);
  assert.deepEqual((await state()).files,files);
  assert.deepEqual(errors,[]);
  console.log('PASS Find on TeXpresso and nested pages, matched selection, generated bibliography, source and draft, cached pages, shortcuts and undo');
}

(async()=>{
  const browser=await chromium.launch({channel:'chrome',chromiumSandbox:true});
  try {await exercise(browser);} finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
