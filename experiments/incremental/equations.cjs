// Run against live.py. Choose targets by visual order, never by source offset.
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const fs=require('node:fs');

async function exercise(browser) {
  const page=await browser.newPage({viewport:{width:1250,height:780}});
  const errors=[];
  page.on('pageerror',err=>errors.push(err.message));
  page.setDefaultTimeout(9000);
  await page.goto('http://127.0.0.1:8768/');
  const ready=()=>page.waitForSelector('body[data-state=ready] #savePdf:enabled');
  const source=page.locator('#source');
  const sample=fs.readFileSync('latex-word-prototype/sample.tex','utf8');
  const dialog=page.locator('#formulaDialog'), field=page.locator('#formulaInput');
  const check=async text=>{
    assert(await dialog.isVisible());
    assert(await source.isHidden());
    assert.equal(await field.inputValue(),text);
    assert(await field.evaluate(el=>document.activeElement===el));
  };
  const applied=async expected=>{
    await dialog.waitFor({state:'hidden'});
    await ready();
    assert.equal(await source.inputValue(),expected);
  };
  await ready();
  const display=page.locator('.equation').first();
  const image=page.locator('.page img').first();
  const initial=await image.getAttribute('src');
  const body=sample.split('\\begin{equation}')[1].split('\\end{equation}')[0].trim();
  await display.dblclick();
  await check(body);
  await page.screenshot({path:'.local/equation-dialog.png'});
  const preview=page.locator('#formulaPreview canvas').first();
  const live=()=>page.waitForFunction(()=>document.querySelector('#previewStatus').textContent==='Live');
  const pixels=()=>preview.evaluate(el=>el.toDataURL());
  const originalPreview=await pixels();
  const requests=[];
  page.on('request',r=>{if(r.url().endsWith('/render')) requests.push(r.postDataJSON().source);});
  await field.fill('\\frac{a+b}{');
  await page.waitForFunction(()=>document.querySelector('#previewStatus').textContent.includes('braces'));
  assert.equal(await pixels(),originalPreview);
  assert.equal(requests.length,0);
  const before=Date.now();
  await page.keyboard.type('c}=z');
  await live();
  console.log('Preview with debounce (ms)',Date.now()-before);
  const fraction=await pixels();
  assert.notEqual(fraction,originalPreview);
  assert.equal(await image.getAttribute('src'),initial);
  assert.equal(await source.inputValue(),sample);
  await page.screenshot({path:'.local/fraction-preview.png'});
  await field.fill('\\NotARealInSituTeXCommand');
  await page.waitForFunction(()=>document.querySelector('#previewStatus').textContent.includes('Check'));
  assert.equal(await pixels(),fraction);
  await field.fill('y=9');
  await live();
  assert.notEqual(await pixels(),fraction);
  let release,started;
  const gate=new Promise(resolve=>release=resolve);
  const sent=new Promise(resolve=>started=resolve);
  await page.route('**/render',async route=>{
    const response=await route.fetch();
    started();
    await gate;
    await route.fulfill({response});
  },{times:1});
  await field.fill('x=1');
  await sent;
  await field.fill('z=4');
  release();
  await live();
  assert.equal(requests.at(-1),sample.replace(body,'z=4'));
  assert.equal(await source.inputValue(),sample);
  await page.keyboard.press('Escape');
  await applied(sample);
  await display.dblclick();
  await field.fill('\\NotARealInSituTeXCommand');
  await page.click('#formulaApply');
  await page.waitForSelector('#formulaError');
  await check('\\NotARealInSituTeXCommand');
  assert.equal(await source.inputValue(),sample);
  assert.equal(await image.getAttribute('src'),initial);
  await field.fill('2'+body);
  await live();
  const count=requests.length;
  await page.keyboard.press('Meta+Enter');
  await applied(sample.replace(body,'2'+body));
  assert.equal(requests.length,count);
  assert.notEqual(await image.getAttribute('src'),initial);
  await page.click('#undo');
  await ready();
  assert.equal(await source.inputValue(),sample);
  await page.click('#sourceToggle');
  await source.fill(sample+'% draft');
  await display.dblclick();
  assert(await dialog.isHidden());
  assert.equal(await source.inputValue(),sample+'% draft');
  const fixture=[
    '\\documentclass{article}','\\usepackage{amsmath}','% 🧪','\\begin{document}',
    'First paragraph.','\\begin{equation}','x^2=2','\\end{equation}',
    '\\newpage',...Array(65).fill('% extra source lines'),
    'Second paragraph.','\\begin{equation}','x^2=2','\\end{equation}',
    'Some $a=b$ and $a=b$ here.', '\\[ z=3 \\]', '\\end{document}'
  ].join('\n');
  await source.fill(fixture);
  await page.click('#applySource');
  await ready();
  await page.click('#cancel');
  const pages=page.locator('.page');
  assert.equal(await pages.count(),2);
  await pages.first().locator('.equation').first().dblclick();
  await check('x^2=2');
  await field.fill('y=1');
  await live();
  await page.click('#formulaCancel');
  await applied(fixture);
  await page.click('#plus');
  const second=pages.last().locator('.equation');
  assert.equal(await second.count(),5);
  for (const [index,text] of [[0,'x^2=2'],[1,'x^2=2'],[2,'z=3'],[3,'a=b'],[4,'a=b']]) {
    await second.nth(index).dblclick();
    await check(text);
    await page.click('#formulaCancel');
  }
  await second.nth(1).dblclick();
  await field.fill('y^2=3');
  await page.click('#formulaApply');
  const revised=fixture.replace('x^2=2\n\\end{equation}\nSome','y^2=3\n\\end{equation}\nSome');
  await applied(revised);
  assert(await second.first().evaluate(el=>el.getBoundingClientRect().top<innerHeight));
  await second.nth(4).dblclick();
  const inline=await pixels();
  await field.fill('a=c');
  await live();
  assert.notEqual(await pixels(),inline);
  await page.click('#formulaApply');
  await applied(revised.replace('and $a=b$','and $a=c$'));
  await pages.first().locator('.hit').first().dblclick();
  assert(await page.locator('.selection').first().isVisible());
  assert(await source.isHidden());
  assert.deepEqual(errors,[]);
  console.log('PASS formula dialog, errors, draft protection, cancel, edit, undo, repeated displays and inline math, zoom and prose');
}
(async()=>{
  const browser=await chromium.launch({channel:'chrome',chromiumSandbox:true});
  try {await exercise(browser);} finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1});
