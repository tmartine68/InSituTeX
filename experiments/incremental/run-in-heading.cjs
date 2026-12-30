// Run against an isolated live.py with INSITUTEX_PORT set.
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const port=Number(process.env.INSITUTEX_PORT);
assert(Number.isInteger(port) && port>0 && port<65536 && ![8768,8769].includes(port),
       'Set INSITUTEX_PORT to an isolated editor service.');

async function exercise(page) {
  page.setDefaultTimeout(30000);
  const errors=[];
  page.on('pageerror',error=>errors.push(error.message));
  const root='main.tex',chapter='body.tex';
  const source=['% 🧪 Preserve this comment.','The calculation starts here.','',
    '\\paragraph{A short example.} We consider a variable $x$ and compute a sum.',
    '\\begin{align}','  y &= x + 1 \\\\','  z &= y + 2','\\end{align}',
    'These equations determine $z$ for each value of the variable.','',
    'Another paragraph describes the result.',''].join('\r\n');
  const files={
    [root]:['\\documentclass[journal=jctcce,manuscript=article,layout=onecolumn]{achemso}',
      '\\usepackage{amsmath}','\\title{A short study}','\\author{A. Author}',
      '\\affiliation{Example Lab}','\\email{a@example.org}','\\begin{document}',
      '\\input{body}','\\end{document}',''].join('\n'),
    [chapter]:source
  };
  const ready=()=>page.waitForFunction(()=>document.body.dataset.state==='ready' && rendered===revision);
  const check=async text=>{
    await ready();
    assert.deepEqual(await page.evaluate(()=>doc.project.files),{...files,[chapter]:text});
    assert.equal(await page.inputValue('#projectFile'),chapter);
    assert.equal(await page.inputValue('#source'),text.replaceAll('\r\n','\n'));
  };
  await page.goto('http://127.0.0.1:'+port+'/');
  await ready();
  await page.setInputFiles('#openFile',Object.entries(files).map(([name,text])=>
    ({name,mimeType:'text/plain',buffer:Buffer.from(text)})));
  await page.waitForFunction(name=>doc.project?.root===name,root);
  await ready();

  for (const word of ['short','We','These','Another']) {
    const at=source.indexOf(word);
    const hit=page.locator('.hit[data-file="'+chapter+'"][data-offset="'+at+'"]');
    assert.equal(await hit.count(),1,'Missing or ambiguous click target for '+word);
    await hit.scrollIntoViewIfNeeded();
    const box=await hit.boundingBox();
    await page.mouse.click(box.x+box.width/4,box.y+box.height/2);
    assert.deepEqual(await page.evaluate(()=>[doc.name,doc.cursor?.offset,
      document.querySelector('.caret')?.dataset.offset]),[chapter,at,String(at)]);
    await page.keyboard.type('X');
    await check(source.slice(0,at)+'X'+source.slice(at));
    await page.click('#undo');
    await check(source);
    console.log('PASS ACS run-in heading and align, click, type and exact undo before',word);
  }
  assert.deepEqual(errors,[]);
}

(async()=>{
  const browser=await chromium.launch({channel:'chrome',chromiumSandbox:true});
  try {
    await exercise(await browser.newPage({viewport:{width:1280,height:950}}));
  } finally {
    await browser.close();
  }
})().catch(err=>{console.error(err);process.exitCode=1;});
