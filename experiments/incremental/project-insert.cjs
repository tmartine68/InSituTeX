// Run from the repository root against In Situ TeX on port 8768.
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const {execFileSync}=require('node:child_process');

async function exercise(browser) {
  const page=await browser.newPage({viewport:{width:1280,height:900}});
  page.setDefaultTimeout(20000);
  const errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  const main=String.raw`\documentclass{article}
\begin{document}
\noindent Main text.
\input{first}
\newpage
\input{second}
\end{document}
`;
  const child='% 🧪 Keep CRLF.\r\n\\noindent The symbol follows.\r\n';
  const at=child.indexOf('symbol');
  const splice=text=>child.slice(0,at)+text+child.slice(at);
  const first=splice('\\(a^2+42\\)')+'\\begin{equation}\na=1\\label{eq:first}\n\\end{equation}\n';
  const files={'main.tex':main,'first.tex':first,'second.tex':child};
  const ready=()=>page.waitForSelector('body[data-state=ready] .page:nth-child(2)');
  const button=page.locator('#insertFormula'), dialog=page.locator('#formulaDialog');
  const field=page.locator('#formulaInput'), error=page.locator('#formulaError');
  const label=page.locator('#equationLabel'), source=page.locator('#source');
  const inlineStart=at+2;
  const equation=(name,start)=>page.locator('.equation[data-file="'+name+'"][data-source="'+start+'"]').first();
  const open=async()=>{
    await page.locator('.hit[data-file="second.tex"][data-offset="'+at+'"]').click({position:{x:1,y:4}});
    assert.equal(await page.inputValue('#projectFile'),'second.tex');
    assert.equal(await page.getAttribute('.caret','data-offset'),String(at));
    await button.click();
    await dialog.waitFor();
    assert.equal(await field.inputValue(),'');
    assert(await page.isChecked('#formulaMode [value=inline]'));
  };
  const preview=async()=>{
    await page.locator('#previewStatus',{hasText:/^Live$/}).waitFor();
    assert.equal(await page.locator('#formulaPreview canvas').count(),1);
    assert.equal(await source.inputValue(),child.replaceAll('\r\n','\n'));
  };
  const check=async (expected,root=main)=>{
    await dialog.waitFor({state:'hidden'});
    await ready();
    const updated={...files,'main.tex':root,'second.tex':expected};
    assert.equal(await source.inputValue(),updated[await page.inputValue('#projectFile')].replaceAll('\r\n','\n'));
    const download=page.waitForEvent('download');
    await page.click('#saveTex');
    const zip=await (await download).path();
    for (const [name,text] of Object.entries(updated))
      assert.deepEqual(execFileSync('unzip',['-p',zip,name]),Buffer.from(text));
  };

  await page.goto('http://127.0.0.1:8768/');
  await page.waitForSelector('.hit');
  await page.setInputFiles('#openFile',Object.entries(files).map(([name,text])=>
    ({name,mimeType:'text/plain',buffer:Buffer.from(text)})));
  await ready();
  assert(await button.isVisible(),'Equation toolbar button missing in a multi-file project');
  assert(await equation('first.tex',inlineStart).isVisible());
  await open();
  await field.fill('x^2+13');
  await preview();
  await page.click('#formulaCancel');
  await check(child);

  // The first file already has math at precisely the same UTF-16 range.
  // Its mapping must never validate invisible math in the second file.
  await open();
  await field.fill('\\relax');
  await page.click('#formulaApply');
  await error.waitFor();
  assert(await dialog.isVisible());
  await field.fill('x^2+13');
  await preview();
  await page.keyboard.press('Meta+Enter');
  const inline=splice('\\(x^2+13\\)');
  await check(inline);
  assert.equal(await page.getAttribute('.caret','data-offset'),String(inline.indexOf('symbol')));
  await equation('second.tex',inlineStart).dblclick();
  assert.equal(await field.inputValue(),'x^2+13');
  await page.click('#formulaCancel');
  await dialog.waitFor({state:'hidden'});
  await page.click('#undo');
  await check(child);

  await open();
  await page.click('#formulaMode [value=display]');
  await page.check('#numberEquation');
  await field.fill('y=2');
  await label.fill('eq:first');
  await page.click('#formulaApply');
  await error.waitFor();
  assert.match(await error.innerText(),/already in use|duplicate/i);
  await label.fill('eq:second');
  await preview();
  await page.click('#formulaApply');
  const display=splice('\r\n\\begin{equation}\r\ny=2\\label{eq:second}\r\n\\end{equation}\r\n');
  await check(display);
  assert.equal(await page.getAttribute('.caret','data-offset'),String(display.indexOf('symbol')));
  const numbered=equation('second.tex',display.indexOf('y=2'));
  await numbered.dblclick();
  assert.equal(await field.inputValue(),'y=2');
  assert.equal(await label.inputValue(),'eq:second');
  await page.click('#formulaCancel');
  await dialog.waitFor({state:'hidden'});

  await page.locator('.hit[data-file="main.tex"][data-offset="'+main.indexOf('text')+'"]').click({position:{x:1,y:4}});
  assert.equal(await page.inputValue('#projectFile'),'main.tex');
  await page.click('#insertRef');
  await page.selectOption('#refList','eq:second');
  await page.click('#refForm [type=submit]');
  await check(display,main.replace('Main text','Main (\\ref{eq:second}) text'));
  await numbered.dblclick();
  await page.uncheck('#numberEquation');
  await page.click('#formulaApply');
  await error.waitFor();
  assert.match(await error.innerText(),/referenced/i);
  await page.click('#formulaCancel');
  await dialog.waitFor({state:'hidden'});
  await page.click('#undo');
  await check(display);
  await page.click('#undo');
  await check(child);
  assert.deepEqual(errors,[]);
  console.log('PASS project Equation toolbar, previews, cancel, file-specific ranges, inline and numbered display, caret, duplicate labels, cross-file references, CRLF, ZIP and undo');
}
(async()=>{
  const browser=await chromium.launch({channel:'chrome',chromiumSandbox:true});
  try {await exercise(browser);} finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
