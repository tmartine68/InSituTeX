// Run from the repository root against live.py. Set INSITUTEX_PORT for an isolated server.
const {chromium}=require('playwright');
const assert=require('node:assert/strict');

async function exercise(browser) {
  const page=await browser.newPage({viewport:{width:1260,height:810}});
  page.setDefaultTimeout(20000);
  const errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  const nl='\r\n', child='ending.tex', word='sample';
  const files={
    'main.tex':['\\documentclass{article}','\\begin{document}','An earlier sample.',
      '\\input{ending}','\\input{refs}','\\end{document}',''].join('\n'),
    [child]:['\\newpage','An earlier sample.','\\newpage',
      'The same words appear here. '.repeat(18),'','We measured the final sample.','',
      '\\begin{table}[p]','\\centering','\\begin{tabular}{cc}','Result & Value \\\\',
      'Red & 2 \\\\','\\end{tabular}','\\caption{Measured values.}','\\end{table}',''].join(nl),
    'refs.tex':['\\clearpage','\\begin{thebibliography}{9}',
      '\\bibitem{one} A. Author.','Another sample.','\\end{thebibliography}',''].join('\n')
  };
  const original=files[child], start=original.lastIndexOf(word), end=start+word.length+1;
  const canvas=page.locator('#canvas');
  const hit=i=>page.locator('.hit[data-file="'+child+'"][data-offset="'+i+'"]');
  const ready=()=>page.waitForFunction(()=>document.body.dataset.state==='ready' && rendered===revision);
  const settle=()=>page.evaluate(async()=>{
    for (let i=0;i<4;i++) await new Promise(requestAnimationFrame);
  });
  const scrollTop=()=>canvas.evaluate(el=>el.scrollTop);
  async function checkFiles(inserted) {
    await ready();
    const expected=original.slice(0,end)+inserted+original.slice(end);
    assert.deepEqual(await page.evaluate(()=>doc.project.files),{...files,[child]:expected});
    assert.equal(await page.evaluate(()=>doc.name),child);
    assert.equal(await page.inputValue('#source'),expected.replaceAll(nl,'\n'));
  }
  async function undo(n) {
    for (let i=0;i<n;i++) await page.click('#undo');
  }
  async function locate(edge) {
    // Use the center of the printed line, including when only half of its
    // surrounding whitespace is visible at a viewport boundary.
    await hit(end-1).evaluate((el,edge)=>{
      const view=canvas.getBoundingClientRect(), box=el.getBoundingClientRect();
      const y=edge==='top'?view.top+8:edge==='bottom'?view.bottom-8:view.top+view.height/2;
      canvas.scrollTop+=box.top+box.height/2-y;
    },edge);
    await settle();
    const a=await hit(start).boundingBox(), b=await hit(end-2).boundingBox();
    const period=await hit(end-1).boundingBox(), view=await canvas.boundingBox();
    const y=period.y+period.height/2;
    if (edge) assert(Math.abs(y-(edge==='top'?view.y:view.y+view.height))<=10);
    return {left:a.x+1,right:b.x+b.width-1,after:period.x+period.width+6,y};
  }
  async function checkRange(expected) {
    const range=await page.evaluate(()=>selection && [selection.a,selection.b,selection.safe]);
    assert.deepEqual(range,[start,start+expected.length,true]);
    assert.equal(await page.locator('.selection').count(),1);
    if (await page.isVisible('#sourcePanel')) {
      assert.equal(await page.textContent('#sourceMirror .sourceRange'),expected);
      assert.equal(await page.inputValue('#projectFile'),child);
    }
  }
  async function heldDrag(edge) {
    const {left,right,y}=await locate(edge), top=await scrollTop();
    await page.mouse.move(left,y);
    await page.mouse.down();
    await page.mouse.move(right,y,{steps:5});
    // A stationary pointer still receives animation frames. Holding inside
    // the viewport must not start scrolling or extend a horizontal range.
    await page.waitForTimeout(320);
    assert.equal(await scrollTop(),top);
    await checkRange(word);
    await page.mouse.up();
    await settle();
    assert.equal(await scrollTop(),top);
    await checkRange(word);
    await page.keyboard.press('Escape');
  }

  await page.goto('http://127.0.0.1:'+(process.env.INSITUTEX_PORT||8768)+'/');
  await ready();
  await page.setInputFiles('#openFile',Object.entries(files).map(([name,text])=>
    ({name,mimeType:'text/plain',buffer:Buffer.from(text)})));
  await page.waitForSelector('body[data-state=ready] .page:nth-child(5)');
  assert.equal(await page.locator('.page:nth-child(4) .caption').count(),1);
  assert(await page.locator('.page:nth-child(5) .hit[data-file="refs.tex"]').count());
  await heldDrag('bottom');
  const {left,after,y}=await locate();
  await page.mouse.move(after,y);
  await page.mouse.down();
  await page.mouse.move(left,y,{steps:6});
  await page.mouse.up();
  await checkRange(word+'.');

  await page.mouse.click(after,y);
  assert.equal(await page.locator('.caret').getAttribute('data-offset'),String(end));
  await page.keyboard.press('Space');
  await checkFiles(' ');
  assert.equal(await page.locator('.caret').getAttribute('data-offset'),String(end+1));
  await page.keyboard.type('Next.');
  await checkFiles(' Next.');
  await undo(' Next.'.length);
  await checkFiles('');

  await page.click('#sourceToggle');
  await settle();
  await heldDrag('top');
  // A drag from unassigned paper must not select the image in WebKit.
  await page.locator('.continueBody').hover();
  const table=await page.locator('.page:nth-child(4)').boundingBox();
  await page.mouse.move(table.x+40,table.y+table.height-100);
  await page.mouse.down();
  await page.mouse.move(table.x+180,table.y+table.height-100,{steps:3});
  await page.mouse.up();
  assert(await page.evaluate(()=>getSelection().isCollapsed && !selection && !doc.cursor));
  await page.locator('.continueBody').click();
  await settle();
  assert.equal(await page.locator('.caret').getAttribute('data-offset'),String(end));
  await checkFiles('');
  await page.keyboard.press('Enter');
  await checkFiles(nl+nl);
  assert.equal(await page.locator('.caret').getAttribute('data-offset'),String(end+2*nl.length));
  await page.keyboard.press('Backspace');
  await checkFiles('');
  await page.keyboard.press('Enter');
  await page.keyboard.type('More.');
  await checkFiles(nl+nl+'More.');
  await undo('More.'.length);
  await checkFiles(nl+nl);
  await undo(1);
  await checkFiles('');
  assert.deepEqual(errors,[]);
  console.log('PASS held edge drags, final period, trailing space, new paragraph before float, CRLF and undo');
}

(async()=>{
  const browser=await chromium.launch({channel:'chrome',chromiumSandbox:true});
  try {await exercise(browser);} finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
