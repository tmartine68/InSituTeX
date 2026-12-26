// Run from the repository root against live.py. Set INSITUTEX_PORT for an isolated server.
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const fs=require('node:fs');

async function exercise(browser) {
  const page=await browser.newPage({viewport:{width:1080,height:760}});
  page.setDefaultTimeout(20000);
  const errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  const input=page.locator('#source');
  const hit=(offset,file='')=>page.locator('.hit[data-offset="'+offset+'"]'+(file?'[data-file="'+file+'"]':''));
  const normalized=s=>s.replaceAll('\r\n','\n');

  async function checkMatch(text,word,file='',focused=true) {
    const at=text.lastIndexOf(word), start=normalized(text.slice(0,at)).length;
    await input.waitFor();
    if (file) assert.equal(await page.inputValue('#projectFile'),file);
    assert.equal(await input.inputValue(),normalized(text));
    assert.deepEqual(await input.evaluate(el=>[document.activeElement===el,el.selectionStart,el.selectionEnd]),
                     [focused,start,start+word.length]);

    // A textarea can report the correct range while it is scrolled out of view.
    // Tint only the expected selection for this screenshot and check the actual pixels.
    const selector='#sourceMirror .sourceRange';
    const shot=await page.screenshot({clip:await input.boundingBox(),
      style:selector+'{background-color:#ff00ff!important}'});
    const pixels=await page.evaluate(async png=>{
      const img=await createImageBitmap(new Blob([png],{type:'image/png'}));
      const ctx=new OffscreenCanvas(img.width,img.height).getContext('2d');
      ctx.drawImage(img,0,0);
      const data=ctx.getImageData(0,0,img.width,img.height).data;
      let n=0;
      for (let i=0;i<data.length;i+=4)
        if (data[i]>245 && data[i+1]<10 && data[i+2]>245) n++;
      return n;
    },new Uint8Array(shot));
    assert(pixels>100,'Source selection must be painted inside the visible textarea');

    // The page shrinks when the panel opens. Verify that the selected glyphs
    // stay on screen and that the highlight still covers them after resizing.
    const bounds=await page.locator('#canvas').boundingBox();
    const mark=await page.locator('.selection').boundingBox();
    assert(mark.x>=bounds.x && mark.x+mark.width<=bounds.x+bounds.width &&
           mark.y>=bounds.y && mark.y+mark.height<=bounds.y+bounds.height,'Page highlight out of view');
    for (const i of [at,at+word.length-1]) {
      const box=await hit(i,file).boundingBox();
      const x=box.x+box.width/2,y=box.y+box.height/2;
      assert(x>=mark.x && x<=mark.x+mark.width && y>=mark.y && y<=mark.y+mark.height);
    }
  }

  await page.goto('http://127.0.0.1:'+(process.env.INSITUTEX_PORT||8768)+'/');
  const sample=fs.readFileSync('latex-word-prototype/sample.tex','utf8');
  await hit(sample.indexOf('Results')).click({position:{x:1,y:5}});
  for (const ch of 'Results') await page.keyboard.press('Shift+ArrowRight');
  await page.click('#sourceToggle');
  await checkMatch(sample,'Results');
  // Selecting a new word keeps the page focused and highlights the same
  // occurrence in the inactive editor, including at the end of a file.
  await hit(sample.indexOf('accuracy')+2).dblclick();
  await checkMatch(sample,'accuracy','',false);
  await page.keyboard.press('Escape');
  assert(await input.evaluate(el=>el.selectionStart===el.selectionEnd));
  assert.equal(await page.locator('.selection').count(),0);
  // The source follows a held drag. Reproduce a coalesced final movement:
  // the pointerup lands beyond the last pointermove delivered to the page.
  const offset=sample.indexOf('accuracy');
  const a0=await hit(offset).boundingBox(),mid=await hit(offset+2).boundingBox();
  const end=await hit(offset+7).boundingBox();
  await page.mouse.move(a0.x+.5,a0.y+a0.height/2);
  await page.mouse.down();
  await page.mouse.move(mid.x+mid.width-.5,mid.y+mid.height/2);
  await page.waitForFunction(()=>document.querySelector('#sourceMirror .sourceRange')?.textContent==='acc');
  await checkMatch(sample,'acc','',false);
  await page.evaluate(({x,y,width,height})=>{
    canvas.dispatchEvent(new PointerEvent('pointerup',{pointerId:drag.id,clientX:x+width-.5,clientY:y+height/2}));
  },end);
  await page.mouse.up();
  await checkMatch(sample,'accuracy','',false);
  await page.keyboard.press('Escape');
  await hit(sample.indexOf('accuracy')+2).dblclick();
  await page.keyboard.press('Shift+ArrowLeft');
  await checkMatch(sample,'accurac','',false);
  await page.setViewportSize({width:610,height:800});
  await checkMatch(sample,'accurac','',false);
  const preview=await page.locator('#canvas').boundingBox();
  assert(preview.y+preview.height<=(await input.boundingBox()).y);
  await page.click('#cancel');
  await page.click('#sourceToggle');
  await checkMatch(sample,'accurac');
  await page.click('#cancel');
  await page.setViewportSize({width:1080,height:760});

  const word='Several atoms';
  const root=['\\documentclass{article}','\\begin{document}',word+'.','\\newpage',
              'More text.','\\newpage','Last part.','\\newpage','\\input{chapter}','\\end{document}'].join('\n');
  const comments=('% 🧪 '+ 'A long comment to force soft wrapping. '.repeat(6)+'\r\n').repeat(32);
  const child='% '+word+'\r\n'+comments+word+' are moving.\r\n'+comments;
  await page.setInputFiles('#openFile',Object.entries({'main.tex':root,'chapter.tex':child})
    .map(([name,text])=>({name,mimeType:'text/plain',buffer:Buffer.from(text)})));
  const at=child.lastIndexOf(word);
  const first=hit(at,'chapter.tex'),last=hit(at+word.length-1,'chapter.tex');
  await first.scrollIntoViewIfNeeded();
  const a=await first.boundingBox(),b=await last.boundingBox();
  await page.mouse.move(b.x+b.width-.5,b.y+b.height/2);
  await page.mouse.down();
  await page.mouse.move(a.x+.5,a.y+a.height/2,{steps:15});
  await page.mouse.up();
  await page.click('#sourceToggle');
  await checkMatch(child,word,'chapter.tex');

  // Typing in the highlighted source replaces only the selected occurrence.
  // A page click in another file cannot discard that unpublished draft.
  await page.keyboard.type('Many atoms');
  assert.equal(await page.locator('.selection').count(),0);
  await hit(root.indexOf(word),'main.tex').click();
  assert.equal(await page.inputValue('#projectFile'),'chapter.tex');
  assert.equal(await input.inputValue(),normalized(child.slice(0,at)+'Many atoms'+child.slice(at+word.length)));
  assert(await page.isDisabled('#projectFile'));
  assert.deepEqual(errors,[]);
  console.log('PASS LaTeX source and page highlights, Shift and reverse drag, wrapped CRLF include, draft protection');
}

(async()=>{
  const browser=await chromium.launch({channel:'chrome',chromiumSandbox:true});
  try {await exercise(browser);} finally {await browser.close();}
})().catch(err=>{console.error(err);process.exitCode=1;});
