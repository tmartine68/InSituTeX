// Synthetic project. Run from the repository root against live.py.
const {chromium}=require('playwright');
const assert=require('node:assert/strict');

async function exercise(browser) {
  const page=await browser.newPage({viewport:{width:1260,height:900}});
  page.setDefaultTimeout(20000);
  const errors=[];
  page.on('pageerror',error=>errors.push(error.message));
  const part='Alpha beta   gamma\tdelta\r\n   epsilon\n  zeta.\n\n'+
    'Another {}word before $x+1$ here.\n\nLast line.\n';
  const files={
    'main.tex':'\\documentclass{article}\n\\linespread{2}\n\\begin{document}\n\\input{part}\n\\end{document}\n',
    'part.tex':part
  };
  const ready=()=>page.waitForFunction(()=>document.body.dataset.state==='ready' && rendered===revision);
  const box=i=>page.locator('.hit[data-file="part.tex"][data-offset="'+i+'"]').boundingBox();
  const caret=async offset=>{
    assert.deepEqual(await page.evaluate(()=>[doc.name,doc.cursor?.offset??null,
      document.querySelector('.caret')?.dataset.offset??null]),
      ['part.tex',offset,offset===null?null:String(offset)]);
  };
  async function gap(a,b) {
    const left=await box(a-1),right=await box(b);
    const start=left.x+left.width, width=right.x-start;
    assert(width>1 && width<left.height && Math.abs(left.y-right.y)<2,'Expected a printed word space');
    return fraction=>[start+width*fraction,left.y+left.height/2];
  }
  await page.goto('http://127.0.0.1:'+(process.env.INSITUTEX_PORT||8768)+'/');
  await ready();
  await page.setInputFiles('#openFile',Object.entries(files).map(([name,text])=>
    ({name,mimeType:'text/plain',buffer:Buffer.from(text)})));
  await page.waitForSelector('body[data-state=ready] .hit[data-file="part.tex"]');

  // Only verified left and right edges are clickable, including on either
  // side of a physical source line break represented by a single space.
  const words=['Alpha','beta','gamma','delta','epsilon','zeta'];
  for (let i=1;i<words.length;i++) {
    const a=part.indexOf(words[i-1])+words[i-1].length;
    const b=part.indexOf(words[i]),point=await gap(a,b);
    await page.mouse.click(...point(.25));
    await caret(a);
    if (/[\t\n]/.test(part.slice(a,b))) {
      await page.keyboard.press('Delete');
      assert.deepEqual(await page.evaluate(()=>doc.project.files),files);
    }
    await page.mouse.click(...point(.75));
    await caret(b);
  }
  await page.click('#minus');
  const first=await box(0),second=await box(part.indexOf('Another'));
  for (const y of [first.y-1,first.y+first.height+1]) {
    await page.mouse.click(first.x+first.width*.25,y);
    await caret(0);
  }
  // Interline whitespace, a command boundary, and an equation are not
  // editable prose, even when surrounded by valid insertion points.
  await page.mouse.click(first.x+first.width*.25,(first.y+first.height+second.y)/2);
  await caret(null);
  assert.match(await page.textContent('#hint'),/No insertion point/);
  const boundary=await gap(part.indexOf(' {}'),part.indexOf('word'));
  await page.mouse.click(...boundary(.5));
  await caret(null);
  await page.locator('.equation').click();
  await caret(null);

  // Delay the actual render to make a click on an obsolete page repeatable.
  // A keystroke after that click must not edit the old insertion point.
  let release;
  const held=new Promise(resolve=>{release=resolve;});
  await page.route('**/render',async route=>{await held; await route.continue();},{times:1});
  const at=part.indexOf('epsilon');
  const point=await gap(part.indexOf('\r'),at);
  await page.mouse.click(...point(.75));
  await caret(at);
  try {
    await page.keyboard.type('Z');
    await page.waitForSelector('body[data-state=busy]');
    await page.mouse.click(first.x+2,first.y+first.height/2);
    assert.match(await page.innerText('#notice'),/Still typesetting/);
    assert.equal(await page.locator('#notice').evaluate(el=>getComputedStyle(el).pointerEvents),'none');
    await page.keyboard.type('Q');
  } finally {release();}
  await ready();
  assert.deepEqual(await page.evaluate(()=>doc.project.files),
    {...files,'part.tex':part.slice(0,at)+'Z'+part.slice(at)});
  await page.mouse.click(first.x+2,first.y+first.height/2);
  await caret(0);
  await page.click('#undo');
  await ready();
  assert.deepEqual(await page.evaluate(()=>doc.project.files),files);
  // A failed paper click must also take focus away from the source panel.
  await page.click('#sourceToggle');
  assert(await page.evaluate(()=>document.activeElement===input));
  const start=await box(0);
  await page.mouse.click(start.x-20,start.y+start.height/2);
  await caret(null);
  await page.keyboard.type('Q');
  assert.equal(await page.evaluate(()=>draft()),false);
  assert.deepEqual(errors,[]);
  console.log('PASS verified space edges, line padding, unsupported gaps, objects, busy clicks and exact undo');
}

async function acs(browser) {
  const page=await browser.newPage({viewport:{width:1260,height:900}});
  const part='First trial \\cite{one}. After the first result.\n\n\\newpage\n'+
    'Second trial~\\cite{one}, with an office nearby.\n';
  const files={
    'main.tex':'\\documentclass[journal=jacsat]{achemso}\n\\title{Trials}\n\\author{A. Author}\n'+
      '\\affiliation{Example Lab}\n\\email{a@example.org}\n\\begin{document}\n'+
      '\\input{part}\n\\bibliography{refs}\n\\end{document}\n',
    'part.tex':part,
    'refs.bib':'@article{one,author={Doe, Jane},title={Study},journal={Research},year=2020}\n'
  };
  const ready=()=>page.waitForFunction(()=>document.body.dataset.state==='ready' && rendered===revision);
  const hit=at=>page.locator('.hit[data-file="part.tex"][data-offset="'+at+'"]');
  const caret=async at=>assert.deepEqual(await page.evaluate(()=>[doc.name,doc.cursor?.offset,
    document.querySelector('.caret')?.dataset.offset]),['part.tex',at,String(at)]);
  await page.goto('http://127.0.0.1:'+(process.env.INSITUTEX_PORT||8768)+'/');
  await ready();
  await page.setInputFiles('#openFile',Object.entries(files).map(([name,text])=>
    ({name,mimeType:'text/plain',buffer:Buffer.from(text)})));
  await page.waitForSelector('body[data-state=ready] .citation[data-file="part.tex"]');
  const after=part.indexOf('After');
  await hit(after).click({position:{x:1,y:4}});
  await caret(after);
  await page.keyboard.type('Z');
  await ready();
  assert.deepEqual(await page.evaluate(()=>doc.project.files),
    {...files,'part.tex':part.slice(0,after)+'Z'+part.slice(after)});
  await page.click('#undo');
  await ready();
  const ffi=part.indexOf('ffi');
  const cluster=hit(ffi);
  const {width}=await cluster.boundingBox();
  await cluster.click({position:{x:1,y:4}});
  await caret(ffi);
  await cluster.click({position:{x:width-1,y:4}});
  await caret(ffi+3);
  await page.locator('.citation[data-file="part.tex"]').last().dblclick();
  await page.waitForSelector('#citeDialog');
  assert.equal(await page.textContent('#citeTitle'),'Edit citation');
  assert.equal(await page.locator('#citeList :checked').inputValue(),'one');
  await page.click('#citeCancel');
  assert.deepEqual(await page.evaluate(()=>doc.project.files),files);
  console.log('PASS ACS text edits, exact undo, ligature edges and double-click on a superscript citation');
}

(async()=>{
  const browser=await chromium.launch({channel:'chrome',chromiumSandbox:true});
  try {await exercise(browser); await acs(browser);} finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
