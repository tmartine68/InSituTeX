// Run from the repository root against In Situ TeX on port 8768.
const {chromium}=require('playwright');
const assert=require('node:assert/strict');

async function exercise(browser) {
  const page=await browser.newPage({viewport:{width:1720,height:850}});
  page.setDefaultTimeout(20000);
  const errors=[];
  let renders=0;
  page.on('pageerror',e=>errors.push(e.message));
  page.on('request',r=>{if (r.url().endsWith('/render')) renders++;});
  const input=page.locator('#source'), canvas=page.locator('#canvas');
  const hit=(i,file)=>page.locator('.hit[data-offset="'+i+'"]'+(file?'[data-file="'+file+'"]':''));
  const pos=(text,i)=>text.slice(0,i).replaceAll('\r\n','\n').length;
  const top=el=>el.evaluate(node=>node.scrollTop);
  const settle=()=>page.evaluate(()=>new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(done))));

  // All lines before these test targets fit the textarea without wrapping.
  // Measure the intended click independently of the editor's caret overlay.
  const sourcePoint=(offset,scroll=false)=>input.evaluate((el,{offset,scroll})=>{
    const lines=el.value.slice(0,offset).split('\n'), css=getComputedStyle(el);
    const ctx=document.createElement('canvas').getContext('2d');
    ctx.font=css.fontSize+' '+css.fontFamily;
    const box=el.getBoundingClientRect(), y=(lines.length-.5)*parseFloat(css.lineHeight);
    if (scroll) el.scrollTop=y-el.clientHeight/2;
    return {x:box.left+el.clientLeft+parseFloat(css.paddingLeft)+ctx.measureText(lines.at(-1)).width,
            y:box.top+el.clientTop+parseFloat(css.paddingTop)+y-el.scrollTop};
  },{offset,scroll});

  async function check(text,i,focus,file) {
    await settle();
    const offset=pos(text,i);
    assert.deepEqual(await input.evaluate(el=>[document.activeElement.id,el.selectionStart,el.selectionEnd]),
                     [focus,offset,offset]);
    assert.equal(await page.locator('.selection').count(),0);
    const caret=page.locator('.caret[data-offset="'+i+'"]');
    assert(await caret.isVisible(),'Missing page caret at '+i);
    const mark=await caret.boundingBox(), glyph=await hit(i,file).boundingBox(), view=await canvas.boundingBox();
    assert(Math.abs(mark.x+mark.width/2-glyph.x)<2 && Math.abs(mark.y-glyph.y)<2);
    assert(mark.y>=view.y && mark.y+mark.height<=view.y+view.height,'Page caret outside preview');
    if (file) assert.equal(await page.inputValue('#projectFile'),file);
    if (focus==='canvas') {
      const other=page.locator('#sourceMirror .sourceCaret');
      assert(await other.isVisible(),'Missing inactive source caret');
      const r=await other.boundingBox(), box=await input.boundingBox(), point=await sourcePoint(offset);
      assert(Math.abs(r.x+r.width/2-point.x)<3 && Math.abs(r.y+r.height/2-point.y)<3);
      assert(r.y>=box.y && r.y+r.height<=box.y+box.height,'Source caret outside textarea');
    }
  }
  async function clickPage(text,i,file) {
    const target=hit(i,file);
    await target.evaluate(el=>el.scrollIntoView({block:'center'}));
    const before=await top(canvas);
    await target.click({position:{x:1,y:4}});
    await check(text,i,'canvas',file);
    assert.equal(await top(canvas),before,'Click moved the page under the pointer');
  }
  async function clickSource(text,i,file) {
    const point=await sourcePoint(pos(text,i),true), before=await top(input);
    await page.mouse.click(point.x,point.y);
    await check(text,i,'source',file);
    assert.equal(await top(input),before,'Click moved the source under the pointer');
  }

  await page.goto('http://127.0.0.1:8768/');
  await page.waitForSelector('body[data-state=ready] .hit');
  const sample=await input.inputValue(), at=sample.indexOf('Introduction')+2;
  renders=0;
  await hit(at).click({position:{x:1,y:4}});
  await page.click('#sourceToggle');
  await check(sample,at,'source');
  await clickSource(sample,sample.indexOf('Learned')+2);
  await page.keyboard.press('ArrowRight');
  await check(sample,sample.indexOf('Learned')+3,'source');
  // No page caret should survive a click inside a comment.
  const comment=await sourcePoint(sample.indexOf('comment')+2);
  await page.mouse.click(comment.x,comment.y);
  await settle();
  assert.equal(await page.locator('.caret,.sourceCaret').count(),0);
  const space=sample.indexOf(' Learned');
  const left=await hit(space-1).boundingBox(), right=await hit(space+1).boundingBox();
  const x=left.x+left.width, gap=right.x-x, y=left.y+left.height/2;
  assert(gap>2);
  await page.mouse.click(x+gap*.25,y);
  await settle();
  assert.equal(await input.evaluate(el=>el.selectionStart),space);
  assert.equal(await page.getAttribute('.caret','data-offset'),String(space));
  await page.mouse.click(x+gap*.75,y);
  await check(sample,space+1,'canvas');
  await page.keyboard.press('ArrowRight');
  await check(sample,space+2,'canvas');
  await clickPage(sample,at);
  assert.equal(renders,0);
  await page.keyboard.type('Z');
  await page.waitForSelector('body[data-state=ready] .hit');
  const changed=sample.slice(0,at)+'Z'+sample.slice(at);
  assert.equal(await input.inputValue(),changed);
  await check(changed,at+1,'canvas');
  await page.click('#cancel');
  assert(await input.isHidden());

  const main='\\documentclass{article}\n\\begin{document}\nSeveral atoms.\n\\input{chapter}\n\\end{document}';
  const child='% 🧪 Several atoms.\r\n'+('\\newpage\r\nSeveral atoms.\r\n'+'% spacer\r\n'.repeat(18)).repeat(6);
  await page.setInputFiles('#openFile',Object.entries({'main.tex':main,'chapter.tex':child})
    .map(([name,text])=>({name,mimeType:'text/plain',buffer:Buffer.from(text)})));
  await page.waitForSelector('body[data-state=ready] .page:nth-child(7)');
  renders=0;
  await page.click('#sourceToggle');
  await clickPage(child,child.lastIndexOf('Several')+2,'chapter.tex');
  assert(await top(input)>0);
  const raw=child.indexOf('atoms',Math.floor(child.length/3))+2;
  await clickSource(child,raw,'chapter.tex');
  // Repeating a click at the same offset can reveal a scrolled-away caret
  // even though the native textarea has no new selection to announce.
  await canvas.evaluate(el=>el.scrollTop=0);
  await clickSource(child,raw,'chapter.tex');
  await page.keyboard.type('Q');
  const edited=child.slice(0,raw)+'Q'+child.slice(raw);
  assert.equal(await input.inputValue(),edited.replaceAll('\r\n','\n'));
  assert.equal(await page.locator('.caret,.sourceCaret').count(),0);
  assert.equal(renders,0);
  await page.click('#applySource');
  await page.waitForSelector('body[data-state=ready] .caret');
  await check(edited,raw+1,'applySource','chapter.tex');
  assert.equal(renders,1);
  assert.deepEqual(errors,[]);
  console.log('PASS single clicks in both panes, visible carets, focus, typing and repeated text in CRLF include');
}

(async()=>{
  const browser=await chromium.launch({channel:'chrome',chromiumSandbox:true});
  try {await exercise(browser);} finally {await browser.close();}
})().catch(err=>{console.error(err);process.exitCode=1;});
