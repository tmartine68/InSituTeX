// Run from the repository root against In Situ TeX on port 8768.
const {chromium}=require('playwright');
const assert=require('node:assert/strict');

async function exercise(browser) {
  const page=await browser.newPage({viewport:{width:1080,height:760}});
  page.setDefaultTimeout(20000);
  const errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  const input=page.locator('#source');
  const select=(start,length)=>input.evaluate((el,[at,n])=>{
    el.focus();
    el.setSelectionRange(at,at+n,'backward');
    el.scrollTop=0;
  },[start,length]);
  const cleared=()=>page.waitForSelector('.selection',{state:'detached'});
  const settle=()=>page.evaluate(()=>new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(done))));
  async function checkMatch(offset,word,file='') {
    await settle();
    const mark=page.locator('.selection').first();
    await mark.waitFor();
    const box=await mark.boundingBox(), view=await page.locator('#canvas').boundingBox();
    assert(box.x>=view.x && box.x+box.width<=view.x+view.width &&
           box.y>=view.y && box.y+box.height<=view.y+view.height,'Highlight outside preview');
    const selector='.hit'+(file?'[data-file="'+file+'"]':'');
    for (const i of [offset,offset+word.length-1]) {
      const glyph=await page.locator(selector+'[data-offset="'+i+'"]').boundingBox();
      const x=glyph.x+glyph.width/2, y=glyph.y+glyph.height/2;
      assert(x>=box.x && x<=box.x+box.width && y>=box.y && y<=box.y+box.height,
             'Highlight missed glyph at '+i);
    }
    assert.deepEqual(await input.evaluate(el=>[document.activeElement===el,
      el.value.slice(el.selectionStart,el.selectionEnd)]),[true,word]);
  }

  await page.goto('http://127.0.0.1:8768/');
  await page.waitForSelector('body[data-state=ready] .hit');
  await page.click('#sourceToggle');
  const title='Machine', at=(await input.inputValue()).indexOf(title);
  await select(at,0);
  for (const ch of title) await page.keyboard.press('Shift+ArrowRight');
  await checkMatch(at,title);
  await page.keyboard.press('ArrowRight');
  await cleared();
  // A selection containing syntax must not enable a destructive page edit.
  const sample=await input.inputValue(), heading='\\section{Results}';
  const wrap=sample.indexOf('We develop'), stop=sample.indexOf('motion.')+7;
  await select(wrap,stop-wrap);
  await settle();
  assert(await page.locator('.selection').count()>1,'Expected wrapped text on multiple lines');
  assert(await page.evaluate(([a,b])=>{
    const marks=Array.from(document.querySelectorAll('.selection'),el=>el.getBoundingClientRect());
    return Array.from(document.querySelectorAll('.hit')).every(el=>{
      const i=Number(el.dataset.offset), rect=el.getBoundingClientRect();
      const x=rect.x+rect.width/2,y=rect.y+rect.height/2;
      return marks.some(m=>x>=m.left && x<=m.right && y>=m.top && y<=m.bottom)===(a<=i && i<b);
    });
  },[wrap,stop]),'Wrapped highlights should include only selected glyphs');
  await select(sample.indexOf(heading),heading.length);
  await page.waitForSelector('.selection.blocked');
  const section=page.locator('.hit[data-offset="'+sample.indexOf('Results')+'"]');
  assert(await section.evaluate(el=>{
    const mark=document.querySelector('.selection').getBoundingClientRect();
    const rect=el.getBoundingClientRect();
    return rect.left>=mark.left-1 && rect.right<=mark.right+1 && rect.top>=mark.top-1 && rect.bottom<=mark.bottom+1;
  }));
  await page.click('#cancel');
  await page.keyboard.press('Backspace');
  assert.equal(await input.inputValue(),sample);
  await page.click('#sourceToggle');
  assert.equal(await input.evaluate(el=>el.value.slice(el.selectionStart,el.selectionEnd)),heading);
  const math=sample.indexOf('\\Ham\\Psi');
  await select(math,4);
  await settle();
  assert(await page.locator('.equation').first().evaluate(el=>{
    const box=el.getBoundingClientRect();
    return Array.from(document.querySelectorAll('.selection.blocked')).some(mark=>{
      const m=mark.getBoundingClientRect();
      return Math.abs(m.x-box.x)<1 && Math.abs(m.y-box.y)<1 && Math.abs(m.width-box.width)<1;
    });
  }));
  await page.click('#cancel');

  const word='Several atoms';
  const main=['\\documentclass{article}','\\begin{document}',word+'.',
              '\\input{chapter}','\\end{document}'].join('\n');
  const child='% 🧪 '+word+'\r\n\\newpage\r\n'+word+'.\r\n'+'% spacer\r\n'.repeat(9)+
              '\\newpage\r\n'+word+' are moving.\r\n'+'% tail\r\n'.repeat(30);
  await page.setInputFiles('#openFile',Object.entries({'main.tex':main,'chapter.tex':child})
    .map(([name,text])=>({name,mimeType:'text/plain',buffer:Buffer.from(text)})));
  await page.waitForSelector('body[data-state=ready] .page:nth-child(3)');
  let renders=0;
  page.on('request',r=>{if (r.url().endsWith('/render')) renders++;});
  await page.click('#sourceToggle');
  await page.selectOption('#projectFile','chapter.tex');
  const text=await input.inputValue(), start=text.lastIndexOf(word);
  assert.equal(text,child.replaceAll('\r\n','\n'));
  await page.locator('#canvas').evaluate(el=>el.scrollTop=0);
  await select(start,word.length);
  await checkMatch(child.lastIndexOf(word),word,'chapter.tex');
  assert.equal(await page.inputValue('#projectFile'),'chapter.tex');
  assert.deepEqual(await input.evaluate(el=>[el.selectionStart,el.selectionDirection,el.scrollTop]),
                   [start,'backward',0]);
  assert(await page.locator('#canvas').evaluate(el=>el.scrollTop>0));
  // With identical endpoints the moving end can still change. Follow it
  // across a page break and keep the selected occurrence in the same file.
  const first=text.indexOf(word+'.');
  await select(first,start+word.length-first);
  await settle();
  const visible=()=>page.evaluate(()=>{
    const box=canvas.getBoundingClientRect();
    return Array.from(pages.children,p=>Array.from(p.querySelectorAll('.selection')).some(m=>{
      const r=m.getBoundingClientRect();
      return r.top>=box.top && r.bottom<=box.bottom;
    }));
  });
  assert((await visible())[1],'Backward selection should show its first line');
  await input.evaluate(el=>el.setSelectionRange(el.selectionStart,el.selectionEnd,'forward'));
  await settle();
  assert((await visible())[2],'Forward selection should show its last line');
  await select(start,word.length);
  await checkMatch(child.lastIndexOf(word),word,'chapter.tex');

  // Drag in the actual textarea on the third source line. The same phrase
  // should now bring page two back into view without stealing the drag.
  const {x,y,width}=await input.evaluate((el,word)=>{
    const r=el.getBoundingClientRect(), css=getComputedStyle(el);
    const ctx=document.createElement('canvas').getContext('2d');
    ctx.font=css.fontSize+' '+css.fontFamily;
    return {x:r.left+el.clientLeft+parseFloat(css.paddingLeft)+1,
            y:r.top+el.clientTop+parseFloat(css.paddingTop)+2.5*parseFloat(css.lineHeight),
            width:ctx.measureText(word).width};
  },word);
  await page.mouse.move(x,y);
  await page.mouse.down();
  await page.mouse.move(x+width-1,y,{steps:12});
  await page.mouse.up();
  await checkMatch(child.indexOf(word+'.'),word,'chapter.tex');
  assert.equal(await page.locator('.page:nth-child(3) .selection').count(),0);
  assert.equal(await input.evaluate(el=>el.scrollTop),0);

  // Identical letters in a comment have no rendered counterpart. Keep the
  // same offsets in the draft to catch accidental reuse of the old page map.
  await select(text.indexOf(word),word.length);
  await cleared();
  await page.keyboard.insertText('X'.repeat(word.length));
  assert(await page.isDisabled('#projectFile'));
  await select(start,word.length);
  await settle();
  assert.equal(await page.locator('.selection').count(),0);
  assert.equal(renders,0);
  // Once typesetting verifies the changed source, the selection is valid again.
  await page.click('#applySource');
  await page.waitForSelector('body[data-state=ready] .page:nth-child(3) .selection');
  assert.equal(renders,1);
  assert.equal(await input.evaluate(el=>el.value.slice(el.selectionStart,el.selectionEnd)),word);
  assert.deepEqual(errors,[]);
  console.log('PASS source to preview, mouse and Shift selection, wrapped lines, commands, equations, CRLF, repeated text and drafts');
}

(async()=>{
  const browser=await chromium.launch({channel:'chrome',chromiumSandbox:true});
  try {await exercise(browser);} finally {await browser.close();}
})().catch(err=>{console.error(err);process.exitCode=1;});
