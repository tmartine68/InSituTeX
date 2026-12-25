const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const fs=require('node:fs');

async function exercise(browser) {
  const page=await browser.newPage({viewport:{width:1260,height:840}});
  const errors=[];
  page.on('pageerror',error=>errors.push(error.message));
  page.setDefaultTimeout(8000);
  await page.goto('http://127.0.0.1:8768/');
  const sample=fs.readFileSync('latex-word-prototype/sample.tex','utf8');
  const at=sample.indexOf('molecule');
  const hit=i=>page.locator('.hit[data-offset="'+i+'"]');
  const field=page.locator('#formulaInput'), dialog=page.locator('#formulaDialog');
  const check=async text=>{
    await dialog.waitFor({state:'hidden'});
    await page.waitForSelector('body[data-state=ready]');
    assert.equal(await page.inputValue('#source'),text);
  };
  const live=()=>page.waitForFunction(()=>document.querySelector('#previewStatus').textContent==='Live');
  const pixels=()=>page.locator('#formulaPreview canvas').evaluate(c=>c.toDataURL());
  const open=async()=>{
    await hit(at).click({position:{x:1,y:6}});
    await page.click('#insertFormula');
    assert.equal(await field.inputValue(),'');
    assert(await page.isDisabled('#formulaApply'));
    assert(await page.isChecked('[value="inline"]'));
  };
  const body='\\frac{a}{b}';
  await check(sample);
  await open();
  await field.fill(body);
  await live();
  const inline=await pixels();
  await page.click('[value="display"]');
  await live();
  assert.notEqual(await pixels(),inline);
  assert.equal(await page.inputValue('#source'),sample);
  await page.screenshot({path:'.local/insert.png'});
  await page.click('#formulaCancel');
  await check(sample);
  for (const mode of ['inline','display']) {
    await open();
    if (mode==='display') await page.click('[value="display"]');
    await field.fill(body);
    await live();
    const prefix=mode==='inline'?'\\(':'\n\\[\n';
    const content=prefix+body+(mode==='inline'?'\\)':'\n\\]\n');
    const updated=sample.slice(0,at)+content+sample.slice(at);
    await page.keyboard.press('Meta+Enter');
    await check(updated);
    assert(await hit(at-2).isVisible());
    assert(await hit(at+content.length).isVisible());
    assert.equal(await page.getAttribute('.caret','data-offset'),String(at+content.length));
    await page.keyboard.type('Z');
    await check(updated.replace('molecule','Zmolecule'));
    await page.click('#undo');
    await check(updated);
    await page.locator('.equation[data-source="'+(at+prefix.length)+'"]').first().dblclick();
    assert.equal(await field.inputValue(),body);
    assert(await page.isHidden('#formulaMode'));
    await field.fill('y=2');
    await page.click('#formulaApply');
    await check(updated.replace(body,'y=2'));
    await page.click('#undo');
    await check(updated);
    await page.click('#undo');
    await check(sample);
    await page.click('#redo');
    await check(updated);
    await page.click('#undo');
    await check(sample);
  }
  assert.deepEqual(errors,[]);
  console.log('PASS placement switching, previews, cancel, both insertions, surrounding prose, reopen, edit and undo/redo');
}
(async()=>{
  const browser=await chromium.launch({channel:'chrome',chromiumSandbox:true});
  try {await exercise(browser);} finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1});
