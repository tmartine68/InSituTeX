const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const fs=require('node:fs');

async function test(browser) {
  const page=await browser.newPage({viewport:{width:1120,height:740}});
  page.setDefaultTimeout(12000);
  const errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  const ready=()=>page.waitForSelector('body[data-state=ready] .caret');
  const key=k=>page.keyboard.press(k);
  const offset=async()=>Number(await page.locator('.caret').getAttribute('data-offset'));
  const hit=i=>page.locator('.hit[data-offset="'+i+'"]');
  const select=i=>hit(i).click({position:{x:1,y:6}});
  const box=()=>page.locator('.caret').boundingBox();
  await page.goto('http://127.0.0.1:8768/');
  await ready();
  const sample=fs.readFileSync('latex-word-prototype/sample.tex','utf8');
  const source=page.locator('#source');
  const first=sample.indexOf('Machine Learned');
  assert.equal(await offset(),first);
  assert.equal(await page.evaluate(()=>document.activeElement.id),'canvas');
  const caret=await box();
  assert(caret.width>=2 && caret.height>10);
  await key('ArrowLeft');
  assert.equal(await offset(),first);
  await key('ArrowRight');
  assert.equal(await offset(),first+1);
  await key('ArrowLeft');
  assert.equal(await offset(),first);
  const pos=sample.indexOf('molecule');
  await select(pos);
  const initial=await box();
  await key('ArrowDown');
  const below=await box();
  assert(below.y>initial.y && Math.abs(below.x-initial.x)<8);
  await key('ArrowUp');
  assert.equal(await offset(),pos);
  await page.screenshot({path:'.local/caret.png'});
  await key('ArrowRight');
  assert.equal(await offset(),pos+1);
  const end=sample.indexOf('We develop')-2;
  await select(end-1);
  await key('ArrowRight');
  assert.equal(await offset(),end);
  await key('ArrowRight');
  assert.equal(await offset(),sample.indexOf('We develop'));
  await key('ArrowLeft');
  assert.equal(await offset(),end);
  assert.equal(await source.inputValue(),sample);

  const fixture=String.raw`\documentclass{article}
\begin{document}
A long line with several words.

Short.

A long line with several words.
\[ x^2=1 \]
Another line.
\newpage
Another page.
\end{document}
`;
  await page.click('#sourceToggle');
  await source.fill(fixture);
  await page.click('#applySource');
  await ready();
  await page.click('#cancel');
  const word=fixture.indexOf('words');
  await select(word);
  await key('ArrowDown');
  assert.equal(await offset(),fixture.indexOf('Short.')+6);
  await key('ArrowDown');
  assert.equal(await offset(),fixture.lastIndexOf('words'));
  await key('ArrowDown');
  assert.equal(await offset(),fixture.indexOf('Another line.')+13);
  await key('ArrowDown');
  assert.equal(await offset(),fixture.indexOf('Another page.')+13);
  const rect=await box();
  assert(rect.y>110 && rect.y+rect.height<=708);
  await key('ArrowRight');
  assert.equal(await offset(),fixture.indexOf('Another page.')+13);
  await key('ArrowUp');
  await key('ArrowUp');
  assert.equal(await offset(),fixture.lastIndexOf('words'));
  await key('ArrowLeft');
  assert.equal(await offset(),fixture.lastIndexOf('words')-1);
  await page.click('#plus');
  await key('ArrowUp');
  assert.equal(await offset(),fixture.indexOf('Short.')+6);

  // Force a delayed render, then move and type before the engine responds.
  await select(fixture.indexOf('Short'));
  let release,received;
  const blocked=new Promise(r=>{release=r});
  const sent=new Promise(r=>{received=r});
  await page.route('**/render',async route=>{
    const response=await route.fetch();
    received();
    await blocked;
    await route.fulfill({response});
  },{times:1});
  await page.keyboard.type('Z');
  await sent;
  await key('ArrowDown');
  await key('Shift+ArrowLeft');
  await page.keyboard.type('Q');
  release();
  const expected=fixture.replace('Short','ZShort').replace('A long line with several words.\n\\[','Q long line with several words.\n\\[');
  await page.waitForFunction(s=>document.querySelector('#source').value===s,expected,{timeout:4000});
  await ready();
  assert.equal(await offset(),expected.indexOf('Q long')+1);
  assert.deepEqual(errors,[]);
  console.log('PASS navigation, visible caret, wrapped lines, skipped math, short lines, page boundaries, zoom and pending reflow');
}
(async()=>{
  const browser=await chromium.launch({channel:'chrome',chromiumSandbox:true});
  try {await test(browser);} finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1});
