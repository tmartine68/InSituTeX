// Run from the repository root against In Situ TeX on port 8768.
const {chromium}=require('playwright');
const assert=require('node:assert/strict');

async function exercise(browser) {
  const page=await browser.newPage({viewport:{width:1180,height:770}});
  page.setDefaultTimeout(15000);
  const errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  const input=page.locator('#source'), canvas=page.locator('#canvas');
  const main='main.tex', child='chapter.tex', single='single.tex';
  // Each page has one long, soft-wrapped paragraph. Repeated prose makes
  // matching by string ambiguous, and includes differ in newline encoding.
  const prose='The atoms move in a ring and turn at a steady rate. '.repeat(12);
  const block=name=>prose+name+' sample. '+prose;
  const files={
    [main]:['\\documentclass{article}','\\begin{document}',block('Alpha'),'\\newpage',
            block('Bravo'),'\\newpage',block('Charlie'),'\\input{chapter}','\\end{document}'].join('\n'),
    [child]:['% 🧪 experiment','\\newpage',block('Delta'),'\\newpage',
             block('Echo'),'\\newpage',block('Foxtrot')].join('\r\n')
  };
  const project=Object.entries(files);
  files[single]=files[main].replace('\\input{chapter}','');
  const hit=(file,word)=>page.locator('.hit[data-offset="'+files[file].indexOf(word)+'"]'+
    (file===single?'':'[data-file="'+file+'"]'));
  const top=pane=>pane.evaluate(el=>el.scrollTop);
  const pause=()=>page.evaluate(async()=>{
    for (let i=0;i<8;i++) await new Promise(requestAnimationFrame);
  });
  const selection=()=>page.evaluate(()=>{
    const el=document.getElementById('source');
    return [document.activeElement.id,el.selectionStart,el.selectionEnd,el.selectionDirection,
            document.querySelector('.caret')?.dataset.offset,document.querySelectorAll('.selection').length];
  });
  // Measure a specific source word independently of the editor's scroll map.
  async function sourceY(word) {
    return input.evaluate((el,word)=>{
      const div=document.createElement('div'), css=getComputedStyle(el);
      Object.assign(div.style,{position:'fixed',visibility:'hidden',boxSizing:'border-box',
        width:el.clientWidth+'px',font:css.font,padding:css.padding,whiteSpace:'pre-wrap',overflowWrap:'break-word'});
      div.textContent=el.value;
      document.body.append(div);
      const r=document.createRange(), start=el.value.indexOf(word);
      r.setStart(div.firstChild,start);
      r.setEnd(div.firstChild,start+word.length);
      const y=r.getBoundingClientRect().top-div.getBoundingClientRect().top;
      div.remove();
      return y;
    },word);
  }
  async function scroll(pane,file,word,wheel=false) {
    const box=await pane.boundingBox();
    const delta=pane===input ? await sourceY(word)-await top(input)-box.height/2 :
      (await hit(file,word).boundingBox()).y-box.y-box.height/2;
    if (wheel) {
      await page.mouse.move(box.x+box.width/2,box.y+box.height/2);
      await page.mouse.wheel(0,Math.round(delta));
    } else await pane.evaluate((el,dy)=>el.scrollTop+=dy,delta);
    await pause();
  }
  async function matched(file,word) {
    if (file!==single) assert.equal(await page.inputValue('#projectFile'),file);
    assert.equal(await input.inputValue(),files[file].replaceAll('\r\n','\n'));
    const y=await sourceY(word)-await top(input);
    assert(y>=0 && y<(await input.boundingBox()).height,word+' outside source');
    const view=await canvas.boundingBox(), glyph=await hit(file,word).boundingBox();
    assert(glyph.y>=view.y && glyph.y+glyph.height<=view.y+view.height,word+' outside preview');
    const before=[await top(input),await top(canvas)];
    await pause();
    assert.deepEqual([await top(input),await top(canvas)],before,'Unexpected scroll feedback');
  }

  await page.goto('http://127.0.0.1:8768/');
  await page.waitForSelector('body[data-state=ready] .hit');
  await page.setInputFiles('#openFile',{name:single,mimeType:'text/plain',buffer:Buffer.from(files[single])});
  await page.waitForSelector('body[data-state=ready] .page:nth-child(3)');
  await page.click('#sourceToggle');
  await scroll(input,single,'Charlie');
  await matched(single,'Charlie');
  await page.click('#plus');
  await page.setViewportSize({width:980,height:740});
  await pause();
  await scroll(canvas,single,'Bravo');
  await matched(single,'Bravo');
  await page.click('#cancel');
  await page.selectOption('#zoom','width');
  await page.setViewportSize({width:1180,height:770});
  await page.setInputFiles('#openFile',project.map(([name,text])=>
    ({name,mimeType:'text/plain',buffer:Buffer.from(text)})));
  await page.waitForSelector('body[data-state=ready] .page:nth-child(6)');
  let renders=0;
  page.on('request',r=>{if (r.url().endsWith('/render')) renders++;});
  await page.click('#sourceToggle');
  await input.evaluate(el=>{const at=el.value.indexOf('Alpha');el.setSelectionRange(at,at+5,'backward');});
  await page.waitForSelector('.selection');
  await pause();
  const selected=await selection();
  await scroll(input,main,'Charlie',true);
  await matched(main,'Charlie');
  assert.deepEqual(await selection(),selected);
  await scroll(canvas,main,'Bravo',true);
  await matched(main,'Bravo');
  assert.deepEqual(await selection(),selected);

  // Reading a different include must not replace an existing selection,
  // move the page caret or change where the author can type by accident.
  await scroll(canvas,child,'Echo');
  await matched(child,'Echo');
  assert(await input.evaluate(el=>el.readOnly));
  assert.deepEqual((await selection()).slice(4),selected.slice(4));
  await scroll(canvas,main,'Alpha');
  await matched(main,'Alpha');
  assert.deepEqual(await selection(),selected);

  await page.keyboard.press('ArrowRight');
  await page.waitForSelector('.selection',{state:'detached'});
  await pause();
  const caret=await selection();
  assert.equal(caret[0],'source');
  assert.equal(caret[1],caret[2]);
  assert.equal(caret[4],String(caret[1]));
  await scroll(input,main,'Charlie');
  await matched(main,'Charlie');
  assert.deepEqual(await selection(),caret);
  await page.uncheck('#linkScroll');
  const fixed=await top(canvas);
  await scroll(input,main,'Alpha',true);
  assert.equal(await top(canvas),fixed);
  const pinned=await top(input);
  await scroll(canvas,child,'Echo',true);
  assert.equal(await top(input),pinned);
  assert.equal(await page.inputValue('#projectFile'),main);
  await page.check('#linkScroll');
  await canvas.focus();
  await scroll(canvas,child,'Foxtrot');
  await matched(child,'Foxtrot');
  await scroll(input,child,'Delta');
  await matched(child,'Delta');

  // A draft cannot be replaced by another file or drive the old page map.
  await input.click({position:{x:85,y:100}});
  const delta=files[child].replaceAll('\r\n','\n');
  const offset=await input.evaluate(el=>el.selectionStart);
  assert(offset>0 && offset<delta.indexOf('Echo'));
  await page.keyboard.insertText('pending ');
  await pause();
  const draft=await input.inputValue(), previewTop=await top(canvas);
  assert.equal(draft,delta.slice(0,offset)+'pending '+delta.slice(offset));
  assert(await page.isDisabled('#projectFile'));
  await scroll(input,child,'Foxtrot');
  assert.equal(await top(canvas),previewTop);
  const draftTop=await top(input);
  await scroll(canvas,main,'Alpha');
  assert.notEqual(await top(canvas),previewTop);
  assert.equal(await page.inputValue('#projectFile'),child);
  assert.equal(await input.inputValue(),draft);
  assert.equal(await top(input),draftTop);
  assert.equal(renders,0);
  assert.deepEqual(errors,[]);
  console.log('PASS linked wheel and scrollbar scrolling, stable selection, CRLF include, draft protection and no renders');
}

(async()=>{
  const browser=await chromium.launch({channel:'chrome',chromiumSandbox:true});
  try {await exercise(browser);} finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
