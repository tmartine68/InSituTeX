const { chromium } = require('playwright');
const fs = require('node:fs');
const assert = require('node:assert/strict');

async function exercise(browser, port) {
  const page = await browser.newPage({viewport:{width:1280,height:960}});
  const errors = [];
  page.on('pageerror', e => errors.push(e.message));
  const input = page.locator('#source');
  const ready = () => page.waitForSelector('#savePdf:enabled');
  async function check(expected) {
    await ready();
    assert.equal(await input.inputValue(),expected);
  }
  async function clickGlyph(i) {
    await page.locator('.hit[data-offset="'+i+'"]').click({position:{x:1,y:5}});
    await page.waitForSelector('.caret');
  }
  async function download(button) {
    const [file] = await Promise.all([page.waitForEvent('download'),page.click(button)]);
    return fs.readFileSync(await file.path());
  }
  await page.goto('http://127.0.0.1:'+port);
  const before = fs.readFileSync('latex-word-prototype/sample.tex','utf8');
  await check(before);
  const i = before.indexOf('molecule');
  const edited = before.slice(0,i)+'small '+before.slice(i);
  await clickGlyph(i);
  await page.keyboard.type('small ');
  await check(edited);
  await page.click('#undo');
  await check(edited.replace('small molecule','smallmolecule'));
  await page.click('#redo');
  await check(edited);
  await clickGlyph(i);
  await page.keyboard.press('ArrowRight');
  await page.keyboard.press('Backspace');
  await check(edited.replace('small molecule','mall molecule'));
  await clickGlyph(i);
  await page.keyboard.press('Delete');
  await check(edited.replace('small molecule','all molecule'));
  await page.click('#sourceToggle');
  const title = edited.replace('Machine Learned Hamiltonians','Tested Hamiltonians');
  await input.fill(title);
  await page.click('#applySource');
  await check(title);
  const image = await page.locator('.page img').getAttribute('src');
  await input.fill(title.replace('\\maketitle','\\invalidPageTexCommand'));
  await page.click('#applySource');
  await page.waitForSelector('#error:visible');
  assert(await page.isDisabled('#savePdf'));
  assert.equal(await page.locator('.page img').getAttribute('src'),image);
  await page.click('#undo');
  await check(title);
  assert.deepEqual(await download('#saveTex'),Buffer.from(title));
  const pdf = await download('#savePdf');
  assert.equal(pdf.subarray(0,5).toString(),'%PDF-');
  fs.writeFileSync('.local/export-'+port+'.pdf',pdf);
  if (port===8767) {
    await page.setInputFiles('#openFile','experiments/mapping.tex');
    const repeated = fs.readFileSync('experiments/mapping.tex','utf8');
    await check(repeated);
    const j = repeated.lastIndexOf('Repeated');
    await clickGlyph(j);
    await page.keyboard.type('Z');
    await check(repeated.slice(0,j)+'Z'+repeated.slice(j));
    assert.deepEqual(await download('#saveTex'),Buffer.from(await input.inputValue()));
  }
  assert.deepEqual(errors,[]);
  await page.close();
  console.log('PASS', port);
}
(async()=>{
  const browser=await chromium.launch({channel:'chrome',chromiumSandbox:true});
  try { for (const port of [8766,8767]) await exercise(browser,port); }
  finally { await browser.close(); }
})().catch(e=>{console.error(e);process.exitCode=1});
