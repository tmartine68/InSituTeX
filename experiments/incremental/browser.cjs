// Run from the project root against live.py. No changes to the on-disk sample.
const {chromium} = require('playwright');
const fs = require('node:fs');
const assert = require('node:assert/strict');
const sample = fs.readFileSync('latex-word-prototype/sample.tex','utf8');
const url = 'http://127.0.0.1:8768/';

async function exercise(browser) {
  const page = await browser.newPage({viewport:{width:1280,height:960}});
  page.setDefaultTimeout(18000);
  const errors = [];
  page.on('pageerror',e=>errors.push(e.message));
  const input=page.locator('#source');
  const rendered = async expected => {
    await page.waitForSelector('body[data-state="ready"] #savePdf:enabled');
    assert.equal(await input.inputValue(),expected);
  };
  const hit = i => page.locator('.hit[data-offset="'+i+'"]');
  async function select(i) {
    await hit(i).click({position:{x:1,y:5}});
    await page.waitForSelector('.caret');
  }
  async function download(button) {
    const [file]=await Promise.all([page.waitForEvent('download'),page.click(button)]);
    return fs.readFileSync(await file.path());
  }
  await page.goto(url);
  await rendered(sample);
  await page.click('#highlight');
  assert(await page.locator('#pages.show').isVisible());
  await page.click('#highlight');
  const i=sample.indexOf('molecule');
  await select(i);
  // Hold the first changed image until all remaining keys have entered the source.
  let release, started;
  const sent = new Promise(resolve=>{started=resolve});
  const gate = new Promise(resolve=>{release=resolve});
  await page.route('**/render',async route=>{
    const response=await route.fetch();
    started();
    await gate;
    await route.fulfill({response});
  },{times:1});
  await page.keyboard.type('s');
  await sent;
  await page.keyboard.type('mall ');
  assert(await page.isDisabled('#savePdf'));
  const edited=sample.slice(0,i)+'small '+sample.slice(i);
  assert.equal(await input.inputValue(),edited);
  release();
  await rendered(edited);
  assert.equal(await page.locator('#pages').getAttribute('data-revision'),'6');
  await page.click('#undo');
  await rendered(edited.replace('small molecule','smallmolecule'));
  await page.click('#redo');
  await rendered(edited);
  await select(i);
  await page.keyboard.press('ArrowRight');
  await page.keyboard.press('Backspace');
  await rendered(edited.replace('small molecule','mall molecule'));
  await select(i);
  await page.keyboard.press('Delete');
  await rendered(edited.replace('small molecule','all molecule'));
  await page.click('#sourceToggle');
  const title=edited.replace('Machine Learned Hamiltonians','Tested Hamiltonians');
  await input.fill(title);
  assert(await page.isDisabled('#saveTex'));
  await page.click('#applySource');
  await rendered(title);
  const image=await page.locator('.page img').getAttribute('src');
  await input.fill(title.replace('\\maketitle','\\invalidInSituTeXCommand'));
  await page.click('#applySource');
  await page.waitForSelector('body[data-state="error"] #notice:visible');
  assert(await page.isDisabled('#savePdf'));
  assert.equal(await page.locator('.page img').getAttribute('src'),image);
  await page.click('#undo');
  await rendered(title);
  assert.deepEqual(await download('#saveTex'),Buffer.from(title));
  const pdf=await download('#savePdf');
  assert.equal(pdf.subarray(0,5).toString(),'%PDF-');
  fs.writeFileSync('.local/export-8768.pdf',pdf);

  const shifted=title.replace('The electronic','% shifted 😀\nThe electronic');
  await input.fill(shifted);
  await page.click('#applySource');
  await rendered(shifted);
  assert.equal(await page.locator('.page img').getAttribute('src'),image);
  assert.equal(await hit(shifted.indexOf('molecule')).count(),1);
  const two=shifted.replace('\\end{document}','\\newpage\nAnother page here.\n\\end{document}');
  await input.fill(two);
  await page.click('#applySource');
  await rendered(two);
  await page.click('#cancel');
  assert.equal(await page.locator('.page').count(),2);
  await select(two.indexOf('Another'));
  await page.keyboard.type('Z');
  await rendered(two.replace('Another','ZAnother'));
  await page.setInputFiles('#openFile','experiments/mapping.tex');
  const repeated=fs.readFileSync('experiments/mapping.tex','utf8');
  await rendered(repeated);
  await select(repeated.lastIndexOf('Repeated'));
  await page.keyboard.type('Z');
  const changed=repeated.replace(/Repeated words\.(?![\s\S]*Repeated)/,'ZRepeated words.');
  await rendered(changed);
  assert.deepEqual(await download('#saveTex'),Buffer.from(changed));
  await page.click('#reset');
  await rendered(sample);
  await select(i);
  // Measure a browser frame boundary after DOM replacement and image decoding.
  const runs=await page.evaluate(async()=>{
    const times=[];
    for(let i=0;i<20;i++) {
      const t=performance.now();
      const canvas=document.querySelector('#canvas');
      canvas.dispatchEvent(new KeyboardEvent('keydown',{key:i%2?'Backspace':'Z',bubbles:true}));
      await new Promise((resolve,reject)=>{
        const observer=new MutationObserver(()=>{
          if(document.body.dataset.state==='busy') return;
          observer.disconnect();
          if(document.body.dataset.state!=='ready') reject(Error('compile failed'));
          requestAnimationFrame(()=>requestAnimationFrame(resolve));
        });
        observer.observe(document.body,{attributes:true,attributeFilter:['data-state']});
      });
      times.push(Math.round((performance.now()-t)*10)/10);
    }
    return times;
  });
  await rendered(sample);
  assert.deepEqual(errors,[]);
  console.log(JSON.stringify({browser:browser.version(),runs}));
  await page.close();
}
(async()=>{
  const browser=await chromium.launch({channel:'chrome',chromiumSandbox:true});
  try {await exercise(browser);}
  finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1});
