// Run with INSITUTEX_PORT set to an isolated instance of live.py.
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const fs=require('node:fs'), os=require('node:os'), path=require('node:path');
const port=Number(process.env.INSITUTEX_PORT);
assert(Number.isInteger(port) && port>0 && port<65536 && ![8768,8769].includes(port));

async function exercise(browser,folder,nested) {
  const page=await browser.newPage({viewport:{width:1320,height:960}});
  page.setDefaultTimeout(30000);
  const errors=[];
  page.on('pageerror',err=>errors.push(err.message));
  const nl='\r\n', paragraph=nl+nl, forced='\\\\{}'+nl;
  const root='main.tex', file=nested?'chapters/part.tex':root;
  const head=['\\documentclass{article}','\\setlength{\\parindent}{24pt}','\\begin{document}'];
  const long='We saw warm rain over the red sand. '.repeat(7).trimEnd();
  const body=['% 🧪 Keep offsets and comments.','\\section{Opening note}','A short sentence.','',
    'The result was AlphaBeta in each trial.','',long,'',
    'One original paragraph.','','Another paragraph starts here.','',
    'Our sample was','Blue when warm.',''].join(nl);
  const files=nested?{
    [root]:[...head,'\\input{chapters/part}','\\input{appendix/part}','\\end{document}',''].join('\n'),
    [file]:body,'appendix/part.tex':'\nAn unchanged appendix.\n'
  }:{[root]:head.join(nl)+nl+body+'\\end{document}'+nl};
  const source=files[file];
  const key=k=>page.keyboard.press(k);
  const hit=i=>page.locator('.hit[data-offset="'+i+'"]'+(nested?'[data-file="'+file+'"]':''));
  async function ready() {
    await page.waitForFunction(()=>document.body.dataset.state==='error' ||
      (document.body.dataset.state==='ready' && rendered===revision && !inFlight && !pendingKeys.length));
    assert.equal(await page.getAttribute('body','data-state'),'ready',await page.textContent('#notice'));
  }
  async function check(expected,offset) {
    await ready();
    assert.deepEqual(await page.evaluate(()=>doc.project?.files??{[doc.name]:doc.source}),
      {...files,[file]:expected});
    assert.equal(await page.inputValue('#source'),expected.replaceAll(nl,'\n'));
    if (nested) assert.equal(await page.inputValue('#projectFile'),file);
    if (offset!=null) {
      assert.equal(await page.getAttribute('.caret','data-offset'),String(offset));
      assert(await page.isVisible('.caret'));
    }
  }
  async function click(i,after=false) {
    await hit(i).scrollIntoViewIfNeeded();
    const b=await hit(i).boundingBox();
    await page.mouse.click(b.x+b.width*(after ? .8 : .2),b.y+b.height/2);
    assert.equal(await page.getAttribute('.caret','data-offset'),String(i+Number(after)));
  }
  await page.goto('http://127.0.0.1:'+port+'/');
  await ready();
  if (nested) {
    for (const [name,data] of Object.entries(files)) {
      const target=path.join(folder,name);
      fs.mkdirSync(path.dirname(target),{recursive:true});
      fs.writeFileSync(target,data);
    }
    await page.setInputFiles('#openFile',path.join(folder,root));
    await page.waitForSelector('#folderDialog');
    const chooser=page.waitForEvent('filechooser');
    await page.click('#chooseFolder');
    await (await chooser).setFiles(folder);
  } else {
    await page.setInputFiles('#openFile',{name:root,mimeType:'text/plain',buffer:Buffer.from(source)});
  }
  await page.waitForFunction(root=>doc.name===root,root);
  await ready();
  const heading=source.indexOf('note');
  await click(heading);
  for (const command of ['Enter','Shift+Enter']) {
    await key(command);
    await check(source,heading);
  }

  // A real soft wrap has no source newline. Find the printed line end
  // instead of assuming TeX breaks at the same word on every system.
  const start=source.indexOf(long);
  const wrap=await page.locator('.hit').evaluateAll((hits,{file,start,end})=>{
    const boxes=new Map(hits.filter(el=>!el.dataset.file || el.dataset.file===file)
      .map(el=>[Number(el.dataset.offset),el.getBoundingClientRect()]));
    for (let i=start;i<end;i++) {
      const a=boxes.get(i-1), b=boxes.get(i+1);
      if (doc.source[i]===' ' && a?.width>4 && b && b.y>a.y+a.height*.7) return i;
    }
  },{file,start,end:start+long.length});
  assert(wrap>start,'Missing soft wrap in the long source line');
  await hit(wrap-1).scrollIntoViewIfNeeded();
  const last=await hit(wrap-1).boundingBox();
  await page.mouse.click(last.x+last.width+5,last.y+last.height/2);
  assert.equal(await page.getAttribute('.caret','data-offset'),String(wrap));
  const split=source.slice(0,wrap)+paragraph+source.slice(wrap+1);
  await key('Enter');
  await check(split,wrap+paragraph.length);
  await key('Backspace');
  await check(source);
  await key('Meta+z');
  await check(split,wrap+paragraph.length);
  await key('Meta+Shift+z');
  await check(source);

  // A paragraph starts at the class indentation. A forced line continues
  // at the margin. Joining a freshly split word must not add a space.
  const mid=source.indexOf('Beta');
  const indent=await hit(source.indexOf('The result')).boundingBox();
  for (const [command,br] of [['Enter',paragraph],['Shift+Enter',forced]]) {
    await click(mid);
    await key(command);
    await check(source.slice(0,mid)+br+source.slice(mid),mid+br.length);
    const next=await hit(mid+br.length).boundingBox();
    assert(next.y>indent.y+indent.height*.7);
    if (command==='Enter') assert(Math.abs(next.x-indent.x)<3,'Paragraph lost its indent');
    else assert(next.x<indent.x-10,'Forced break created a paragraph');
    await key('Backspace');
    await check(source,mid);
  }
  const existing=source.indexOf('Another');
  await click(existing);
  await key('Backspace');
  await check(source.replace('.'+paragraph+'Another','. Another'));
  await key('Meta+z');
  await check(source,existing);

  // Forward Delete joins from the end of the first paragraph. Keep the
  // cursor on the left, so typing here stays before the joining space.
  const end=existing-paragraph.length;
  await click(end-1,true);
  await key('Delete');
  const joined=source.replace('.'+paragraph+'Another','. Another');
  await check(joined,end);
  await key('Meta+z');
  await check(source,end);
  await key('Meta+Shift+z');
  await check(joined,end);
  await key('Meta+z');
  await check(source,end);
  // The keystroke can arrive while the new end of the paragraph is
  // being typeset. It must neither disappear nor eat the next letter.
  await key('!');
  await key('Delete');
  await check(joined.slice(0,end)+'!'+joined.slice(end),end+1);
  await key('Meta+z');
  await key('Meta+z');
  await check(source,end);
  const final=source.indexOf('warm.')+'warm.'.length;
  await click(final-1,true);
  await key('Delete');
  await check(source,final);

  // At an existing paragraph end there isn't yet any ink on the new
  // line. The insertion point must still accept typing and undo.
  const edge=source.indexOf('sentence.')+'sentence.'.length;
  for (const [command,br] of [['Enter',paragraph],['Shift+Enter',forced]]) {
    await click(edge-1,true);
    await key(command);
    const empty=source.slice(0,edge)+br+source.slice(edge);
    await check(empty,edge+br.length);
    assert.equal(await page.getAttribute('.caret','data-break'),command==='Enter'?'¶':'↵');
    await key('Delete');
    await check(source.slice(0,edge)+br+source.slice(edge+paragraph.length),edge+br.length);
    await key('Meta+z');
    await check(empty,edge+br.length);
    await key('X');
    await check(source.slice(0,edge)+br+'X'+source.slice(edge),edge+br.length+1);
    assert.equal(await page.getAttribute('.caret','data-break'),null);
    await key('Backspace');
    await check(empty,edge+br.length);
    await key('Backspace');
    await check(source,edge);
    await key(command);
    await page.keyboard.type('*Next.');
    await check(source.slice(0,edge)+br+'*Next.'+source.slice(edge),edge+br.length+6);
    for (let i=0;i<7;i++) await key('Meta+z');
    await check(source,edge);
  }

  // A single source newline represents a space. Hold the render while
  // typing into the new paragraph to check which side receives the text.
  const blue=source.indexOf('Blue');
  await click(blue);
  let resume;
  const hold=new Promise(resolve=>{resume=resolve;});
  let renders=0;
  page.on('request',r=>{if (r.url().endsWith('/render')) renders++;});
  await page.route('**/render',async route=>{await hold; await route.continue();},{times:1});
  try {
    await key('Enter');
    await page.keyboard.type('New ');
  } finally { resume(); }
  await check(source.replace('was'+nl+'Blue','was'+paragraph+'New Blue'),blue+nl.length+4);
  assert(renders<=(nested?2:3),'Queued typing recompiled each letter ('+renders+' requests)');
  console.log('Return and four queued characters used',renders,'render requests in',file);
  for (let i=0;i<5;i++) await key('Meta+z');
  await check(source);
  assert.deepEqual(errors,[]);
  await page.close();
  console.log('PASS paragraph split, visual wrap, line break, Backspace and Delete joins, typing during reflow, heading safety and CRLF undo',file);
}

(async()=>{
  const browser=await chromium.launch({channel:'chrome',chromiumSandbox:true});
  const folder=fs.mkdtempSync(path.join(os.tmpdir(),'paragraphs-'));
  try {
    for (const nested of [false,true]) await exercise(browser,folder,nested);
  } finally {
    await browser.close();
    fs.rmSync(folder,{recursive:true,force:true});
  }
})().catch(err=>{console.error(err);process.exitCode=1;});
