// Run against live.py with an isolated INSITUTEX_PORT.
const {chromium}=require('playwright');
const assert=require('node:assert/strict');

async function exercise(browser) {
  const page=await browser.newPage({viewport:{width:1440,height:900}});
  const errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  const zoom=page.getByRole('combobox',{name:'Zoom',exact:true});
  const resize=width=>page.setViewportSize({width,height:900});
  const settle=()=>page.evaluate(()=>new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(done))));
  async function check(value='width') {
    await settle();
    assert.equal(await zoom.inputValue(),value);
    const {available,scroll,left,sheets}=await page.evaluate(()=>({
      available:canvas.clientWidth,scroll:canvas.scrollWidth,left:canvas.scrollLeft,
      sheets:[...pages.querySelectorAll('.page, .page > img')].map(el=>el.clientWidth)
    }));
    const expected=value==='width'?available:Math.round(820*Number(value)/100);
    assert(sheets.length>=2 && sheets.every(w=>w===expected),JSON.stringify({expected,sheets}));
    if (value==='width') {
      assert.equal(scroll,available);
      assert.equal(left,0);
    }
    return expected;
  }

  await page.goto('http://127.0.0.1:'+(process.env.INSITUTEX_PORT||8768)+'/');
  await page.waitForSelector('body[data-state=ready] .hit');
  assert.equal(await zoom.locator('option:checked').innerText(),'Page Width');
  assert(await check()>820);
  if (process.env.ZOOM_CAPTURE) await page.screenshot({path:process.env.ZOOM_CAPTURE});
  const source=['\\documentclass{article}','\\begin{document}','First page.',
    '\\newpage','Second page.','\\newpage','Third page.','\\newpage','Final page.','\\end{document}'].join('\n');
  await page.setInputFiles('#openFile',{name:'zoom.tex',mimeType:'text/plain',buffer:Buffer.from(source)});
  await page.waitForSelector('body[data-state=ready] .page:nth-child(4)');
  const before=await page.evaluate(()=>[revision,doc.source,undoStack.length,redoStack.length]);
  let renders=0;
  page.on('request',request=>{if (request.url().endsWith('/render')) renders++;});
  await resize(1920);
  const wide=await check();
  assert(wide>1640);
  assert.equal(await page.locator('#canvas').evaluate(el=>el.scrollTop),0);
  await page.click('#plus');
  const step=String(Math.round(100*wide/820)+10);
  assert(await check(step)>wide);
  await resize(1240);
  await check(step);
  await page.locator('#canvas').evaluate(el=>el.scrollLeft=250);
  await zoom.selectOption('width');
  const full=await check();
  await page.click('#sourceToggle');
  assert(await check()<full);
  await zoom.selectOption('100');
  await check('100');
  await page.click('#minus');
  await check('90');
  await page.click('#cancel');
  await check('90');
  await zoom.selectOption('width');
  assert.equal(await check(),full);

  // Read a later page without moving the insertion point on the first page.
  const third=page.locator('.page').nth(2);
  await third.evaluate(el=>el.scrollIntoView({block:'center'}));
  for (const action of [()=>resize(1610),()=>page.click('#sourceToggle'),()=>resize(1030),()=>page.click('#cancel')]) {
    await action();
    await check();
    const viewport=await page.locator('#canvas').boundingBox(), sheet=await third.boundingBox();
    assert(Math.abs(sheet.y+sheet.height/2-viewport.y-viewport.height/2)<4,'Lost reading position');
  }
  await resize(310);
  assert(await check()<328);
  await resize(1400);
  await check();
  // Conversely, keep a visible insertion point on screen as the sheet grows.
  await page.click('#sourceToggle');
  const at=source.indexOf('Third');
  await page.locator('.hit[data-offset="'+at+'"]').click({position:{x:1,y:3}});
  const caret=page.locator('.caret[data-offset="'+at+'"]');
  await caret.evaluate(el=>{
    canvas.scrollTop+=el.getBoundingClientRect().bottom-canvas.getBoundingClientRect().bottom+30;
  });
  await settle();
  await page.click('#cancel');
  await check();
  const view=await page.locator('#canvas').boundingBox(), mark=await caret.boundingBox();
  assert(mark.y>=view.y && mark.y+mark.height<=view.y+view.height,'Lost the visible caret');
  assert.deepEqual(await page.evaluate(()=>[revision,doc.source,undoStack.length,redoStack.length]),before);
  assert.equal(renders,0);
  assert.deepEqual(errors,[]);
  console.log('PASS default Page Width, split view, fixed zoom, wide and narrow windows, reading position and no edits or renders');
}

(async()=>{
  const browser=await chromium.launch({channel:'chrome',chromiumSandbox:true});
  try {await exercise(browser);} finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
