// Run from the project root against live.py with a rebuilt native browser.
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const {execFileSync}=require('node:child_process');

async function check(browser,multi) {
  const page=await browser.newPage();
  page.setDefaultTimeout(90000);
  const errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  const head='\\documentclass{article}\n\\begin{document}\n', tail='\\end{document}\n';
  const extra='Waves on the ocean move past the barrier and reach the inner coast.\n'
    .repeat(process.env.DENSE_PAGES==='1'?32:0);
  const contents=Array.from({length:100},(_,i)=>
    'Measured page '+(i+1)+'.\n'+extra+'Closing paragraph.\n').join('\n\\newpage\n');
  const main=head+(multi?'\\input{chapter}\n':contents)+tail;
  const files={'main.tex':main};
  if (multi) files['chapter.tex']=contents;
  const source=multi?contents:main, offset=source.lastIndexOf('Closing');
  const changed=source.slice(0,offset)+'Z'+source.slice(offset);
  const ready=()=>page.waitForFunction(()=>document.body.dataset.state==='ready' && rendered===revision);
  await page.goto('http://127.0.0.1:'+(process.env.INSITUTEX_PORT||8768)+'/');
  await ready();
  await page.setInputFiles('#openFile',Object.entries(files).map(([name,text])=>
    ({name,mimeType:'text/plain',buffer:Buffer.from(text)})));
  await page.waitForSelector('body[data-state=ready] .page:nth-child(100)');
  assert.equal(await page.textContent('#count'),'100 pages');
  const last=page.locator('.page').last();
  const hit=last.locator('.hit[data-offset="'+offset+'"]');
  assert.equal(await hit.getAttribute('data-file'),multi?'chapter.tex':null);
  const open=await page.textContent('#status');
  await hit.click({position:{x:1,y:4}});
  await page.keyboard.type('Z');
  await ready();
  assert.equal(await page.inputValue('#source'),changed);
  assert.equal(await last.locator('.caret').getAttribute('data-offset'),String(offset+1));
  if (multi) assert.deepEqual(await page.evaluate(()=>doc.project.files),{...files,'chapter.tex':changed});
  const edit=await page.textContent('#status');
  const [pdf]=await Promise.all([page.waitForEvent('download'),page.click('#savePdf')]);
  execFileSync('.venv/bin/python',['-c',`
import pymupdf, sys
with pymupdf.open(sys.argv[1]) as doc:
    assert len(doc)==100 and 'ZClosing' in doc[-1].get_text()
`,await pdf.path()]);
  await page.click('#sourceToggle');
  const overflow=changed.replace('ZClosing','\\newpage\nZClosing');
  await page.fill('#source',overflow);
  await page.click('#applySource');
  await page.waitForSelector('body[data-state=error] #notice');
  assert.match(await page.textContent('#notice'),/101 pages.*up to 100 pages/);
  assert.equal(await page.locator('.page').count(),100);
  assert.equal(await page.inputValue('#source'),overflow);
  assert(await page.isDisabled('#savePdf'));
  await page.click('#undo');
  await ready();
  assert.equal(await page.inputValue('#source'),changed);
  assert.equal(await page.locator('.page').count(),100);
  assert.equal(await last.locator('.hit[data-offset="'+offset+'"]').count(),1);
  assert.deepEqual(errors,[]);
  console.log('PASS',multi?'project':'single file','100 pages, page 100 edit and PDF, 101 rejected, undo restored.',open,edit);
  await page.close();
}

(async()=>{
  const browser=await chromium.launch({channel:'chrome',chromiumSandbox:true});
  try { for (const multi of [false,true]) await check(browser,multi); }
  finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
