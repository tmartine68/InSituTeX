// Use the local server, a clean browser context and synthetic documents.
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const {pathToFileURL}=require('node:url');
const url='http://127.0.0.1:8768/';
const fixture=String.raw`\documentclass{article}
\begin{document}
My own manuscript.
\end{document}
`;

async function openDocument(page) {
  await page.click('#openTex');
  await page.waitForSelector('#trustDialog[open]');
  await page.click('#openCancel');
  await page.click('#openTex');
  const picker=page.waitForEvent('filechooser');
  await page.click('#chooseFiles');
  await (await picker).setFiles({name:'paper.tex',mimeType:'text/plain',buffer:Buffer.from(fixture)});
  await page.waitForFunction(()=>document.getElementById('filename').textContent==='paper.tex');
  await page.waitForSelector('body[data-state=ready] .hit');
  assert.equal(await page.inputValue('#source'),fixture);
  assert.equal(await page.textContent('#filename'),'paper.tex');
  assert(await page.isEnabled('#saveTex'));
}

async function exercise(browser) {
  const page=await browser.newPage();
  page.setDefaultTimeout(10000);
  const errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  // A raw HTML preview has no scripts or sample next to it.
  const dir=fs.mkdtempSync(path.resolve('.local/startup-'));
  const html=path.join(dir,'preview.html');
  fs.copyFileSync(path.join(__dirname,'live.html'),html);
  const file=pathToFileURL(html).href;
  await page.goto(file,{waitUntil:'commit'});
  await page.waitForURL(url).catch(async err=>{
    console.error('Entry state:',page.url(),await page.textContent('#startupMessage'),errors);
    throw err;
  });
  await page.waitForSelector('body[data-state=ready] .hit');
  assert.equal(await page.title(),'In Situ TeX · Live editor');
  assert.equal(await page.textContent('.brand'),'In Situ TeX');
  assert.equal(await page.inputValue('#source'),fs.readFileSync('latex-word-prototype/sample.tex','utf8'));
  await openDocument(page);

  // An unavailable service must not present a toolbar that cannot respond.
  await page.route(url,route=>route.abort());
  await page.goto(file);
  await page.getByText(/needs the local In Situ TeX server/).waitFor();
  assert(await page.isHidden('#openTex'));
  assert.equal(await page.getAttribute('#startLink','href'),url);
  await page.unroute(url);

  // An older server can expose a new toolbar from disk without serving
  // its new script. Keep saving available and explain the failed click.
  await page.route('**/comments.js',route=>route.fulfill({status:404,body:''}));
  await page.goto(url);
  await page.waitForSelector('body[data-state=ready] .hit');
  await page.click('#insertComment');
  await page.waitForSelector('#notice');
  assert.match(await page.textContent('#notice'),/comment editor did not load/i);
  assert(await page.isEnabled('#saveTex'));
  await page.unroute('**/comments.js');

  await page.route('**/sample.tex',route=>route.fulfill({status:404,body:'missing'}));
  await page.goto(url);
  await page.waitForSelector('body[data-state=error]');
  assert.match(await page.textContent('#notice'),/Choose Open/);
  await openDocument(page);
  await page.unroute('**/sample.tex');

  // Deliver the example only after the selected file has been typeset.
  let release;
  const held=new Promise(resolve=>release=resolve);
  await page.route('**/sample.tex',async route=>{await held;await route.continue();});
  await page.goto(url);
  await openDocument(page);
  release();
  await page.waitForFunction(()=>typeof sample==='string' && sample.includes('Hamiltonians'));
  assert.equal(await page.inputValue('#source'),fixture);
  assert.equal(await page.evaluate(()=>doc.source),fixture);

  // Simulate a slow reply from the Mac while a user selects a different
  // manuscript or starts typing. Neither action may be lost on arrival.
  await page.unroute('**/sample.tex');
  await page.addInitScript(source=>{
    window.pageTeXDesktop={
      update(){},
      reopen:()=>new Promise(resolve=>{
        window.finishReopen=()=>{
          const main=new File([source], 'previous.tex');
          resolve({main,files:[main]});
        };
      })
    };
  },fixture.replace('My own','Previous'));
  await page.goto(url);
  await openDocument(page);
  await page.evaluate(()=>finishReopen());
  await page.waitForFunction(()=>!!sample);
  assert.equal(await page.inputValue('#source'),fixture);
  assert.equal(await page.textContent('#filename'),'paper.tex');
  await page.goto(url);
  await page.click('#sourceToggle');
  await page.fill('#source','New draft');
  await page.evaluate(()=>finishReopen());
  await page.waitForFunction(()=>!!sample);
  assert.equal(await page.inputValue('#source'),'New draft');
  assert.equal(await page.evaluate(()=>draft()),true);
  await page.click('#source');
  await page.fill('#source','');

  // No sample response is required to render a restored document.
  await page.route('**/sample.tex',route=>route.abort());
  await page.goto(url);
  await page.evaluate(()=>finishReopen());
  await page.waitForSelector('body[data-state=ready] .hit');
  assert.equal(await page.textContent('#filename'),'previous.tex');
  assert.equal(await page.inputValue('#source'),fixture.replace('My own','Previous'));
  assert(await page.isEnabled('#saveTex'));
  assert(await page.isDisabled('#undo'));
  assert.deepEqual(errors,[]);
  console.log('PASS file entry, offline guidance, Open, failed and late sample, reopen and startup races');
}

(async()=>{
  const browser=await chromium.launch({channel:'chrome',chromiumSandbox:true});
  try {await exercise(browser);} finally {await browser.close();}
})().catch(err=>{console.error(err);process.exitCode=1;});
