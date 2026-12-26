// Run from the repository root with live.py on INSITUTEX_PORT.
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const {execFileSync}=require('node:child_process');
const fs=require('node:fs');

async function exercise(browser) {
  const page=await browser.newPage({viewport:{width:1300,height:900}});
  const errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  await page.addInitScript(()=>{
    window.clip={text:'',async readText(){return this.text;},async writeText(t){this.text=t;}};
    Object.defineProperty(navigator,'clipboard',{value:window.clip});
  });
  const key=k=>page.keyboard.press(k),type=s=>page.keyboard.type(s);
  const hit=at=>page.locator('.hit[data-offset="'+at+'"]');
  const click=at=>hit(at).click({position:{x:.5,y:5}});
  const caret=()=>page.evaluate(()=>Number(document.querySelector('.caret')?.dataset.offset));
  const ready=async expected=>{
    await page.waitForFunction(()=>document.body.dataset.state!=='busy' && !inFlight);
    const state=await page.evaluate(()=>[document.body.dataset.state,$('notice').textContent,doc.source]);
    assert.equal(state[0],'ready',state[1]);
    assert.equal(state[2],expected);
  };
  const paste=async text=>{
    await page.evaluate(s=>window.clip.text=s,text);
    await page.click('#editToggle');
    await page.click('#paste');
  };
  const download=async id=>{
    const pending=page.waitForEvent('download');
    await page.click(id);
    return (await pending).path();
  };
  const head='\\documentclass{article}\n% Preserve 🧪\n\\begin{document}\n';
  const tail='\\end{document}\n', sentence='The signal is stable.';
  const phrase='(ABC: not sure)';
  const special='50% & $5_ #{} \\^~|<>[]`';
  const encoded='50\\% \\& \\$5\\_ \\#\\{\\} \\textbackslash{}\\textasciicircum{}\\textasciitilde{}'+
    '\\textbar{}\\textless{}\\textgreater{}{[}{]}\\textasciigrave{}';
  await page.goto('http://127.0.0.1:'+(process.env.INSITUTEX_PORT||8768)+'/');
  await page.waitForSelector('body[data-state=ready] .hit');
  for (const project of [false,true]) {
    const original=project?'% 🧪\r\n'+sentence+'\r\n':head+sentence+'\n'+tail;
    const main=project?head+'\\input{part}\n'+tail:original;
    const files=project?{'main.tex':main,'part.tex':original}:{'main.tex':main};
    await page.setInputFiles('#openFile',Object.entries(files).map(([name,text])=>
      ({name,mimeType:'text/plain',buffer:Buffer.from(text)})));
    const at=original.indexOf(sentence)+sentence.length;
    await page.waitForSelector('body[data-state=ready] .hit[data-offset="'+(at-1)+'"]');
    await click(at-1);
    await key('ArrowRight');
    assert.equal(await caret(),at);
    const insert=s=>original.slice(0,at)+s+original.slice(at);
    // Stop after the opening parenthesis. An unmatched one must compile,
    // remain text and leave a usable caret even at the end of a paragraph.
    await type(' (');
    await ready(insert(' ('));
    assert.equal(await caret(),at+2);
    await type(phrase.slice(1));
    const prose=insert(' '+phrase);
    await ready(prose);
    assert.equal(await page.locator('.equation').count(),0);
    const pos=at+1+phrase.length;
    assert.equal(await caret(),pos);
    await type('%');
    await page.waitForSelector('#notice');
    assert.match(await page.innerText('#notice'),/escaped/);
    await key('Backspace');
    await ready(prose);
    await type('_');
    await ready(insert(' '+phrase+'\\_'));
    assert.equal(await caret(),pos+2);
    await key('ArrowLeft');
    assert.equal(await caret(),pos);
    await key('Delete');
    await ready(prose);
    await paste(' '+special);
    const current=insert(' '+phrase+' '+encoded), end=pos+1+encoded.length;
    await ready(current);
    assert.equal(await caret(),end);
    const path=await download('#saveTex');
    if (project) {
      assert.deepEqual(execFileSync('unzip',['-p',path,'main.tex']),Buffer.from(main));
      assert.deepEqual(execFileSync('unzip',['-p',path,'part.tex']),Buffer.from(current));
    } else assert.deepEqual(fs.readFileSync(path),Buffer.from(current));
    const pdf=execFileSync('.venv/bin/python',['-c',
      'import pymupdf,sys;print(" ".join(pymupdf.open(sys.argv[1])[0].get_text().split()))',
      await download('#savePdf')],{encoding:'utf8'});
    assert(pdf.includes(phrase+' '+special),pdf);
    await click(pos+1);
    for (const _ of special) await key('Shift+ArrowRight');
    assert.equal(await caret(),end);
    await key('Meta+c');
    assert.equal(await page.evaluate(()=>window.clip.text),special);
    await key('Meta+x');
    await ready(insert(' '+phrase+' '));
    await paste(special);
    await ready(current);
    const slash=current.indexOf('\\textbackslash');
    await hit(slash).dblclick();
    await key('Meta+c');
    assert.equal(await page.evaluate(()=>window.clip.text),'\\');
    await type('()');
    await ready(current.replace('\\textbackslash{}','()'));
    await key('Meta+z');
    await ready(current.replace('\\textbackslash{}','('));
    await key('Meta+z');
    await ready(current);
    await click(slash);
    await key('Delete');
    await ready(current.replace('\\textbackslash{}',''));
    await key('Meta+z');
    await ready(current);
    console.log('PASS literal page typing, PDF, exact save, cursor, clipboard, atomic deletion, undo',project?'chapter':'single file');
  }
  // A literal dollar and a real equation can coexist. Pasted commands
  // stay printed text even when they would otherwise try to load a file.
  const paper=head+'Check $x+1$ here.\n'+tail;
  await page.setInputFiles('#openFile',{name:'main.tex',mimeType:'text/plain',buffer:Buffer.from(paper)});
  await page.waitForSelector('body[data-state=ready] .equation');
  await click(paper.indexOf('Check'));
  await paste('Café $5 \\input{absent} ');
  const mixed=paper.replace('Check','Café \\$5 \\textbackslash{}input\\{absent\\} Check');
  await ready(mixed);
  await page.locator('.equation').first().dblclick();
  await page.waitForSelector('#formulaDialog[open]');
  assert.equal(await page.inputValue('#formulaInput'),'x+1');
  await page.click('#formulaCancel');
  await ready(mixed);
  console.log('PASS Unicode, literal commands and price beside editable inline math');
  assert.deepEqual(errors,[]);
}
(async()=>{
  const browser=await chromium.launch({channel:'chrome',chromiumSandbox:true});
  try {await exercise(browser);} finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
