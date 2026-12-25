// Run from the repository root against In Situ TeX on port 8768.
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const {execFileSync}=require('node:child_process');

async function exercise(browser) {
  const page=await browser.newPage({viewport:{width:1300,height:900}});
  page.setDefaultTimeout(20000);
  const errors=[];
  page.on('pageerror',err=>errors.push(err.message));
  const dialog=page.locator('#figureDialog');
  const preview=page.locator('#figurePreview canvas');
  const ready=()=>page.waitForSelector('body[data-state=ready] #savePdf:enabled');
  const upload=(name,buffer)=>({name,buffer:Buffer.from(buffer),
    mimeType:name.endsWith('.png')?'image/png':name.endsWith('.pdf')?'application/pdf':
      /\.jpe?g$/i.test(name)?'image/jpeg':'text/plain'});
  const raster=async (color,type='image/png')=>Buffer.from(await page.evaluate(({color,type})=>{
    const canvas=document.createElement('canvas');
    canvas.width=120;
    canvas.height=60;
    const ctx=canvas.getContext('2d');
    ctx.fillStyle=color;
    ctx.fillRect(0,0,120,60);
    ctx.fillStyle='white';
    ctx.fillRect(20,20,80,20);
    return canvas.toDataURL(type).split(',')[1];
  },{color,type}),'base64');
  const zip=async files=>{
    const pending=page.waitForEvent('download');
    await page.click('#saveTex');
    const name=await (await pending).path();
    assert.deepEqual(execFileSync('unzip',['-Z1',name],{encoding:'utf8'}).trim().split('\n').sort(),
                     Object.keys(files).sort());
    for (const [file,data] of Object.entries(files))
      assert.deepEqual(execFileSync('unzip',['-p',name,file]),Buffer.from(data),file);
  };
  await page.goto('http://127.0.0.1:8768/');
  await ready();
  const figure=key=>[
    '\\begin{figure}[!ht]','\\centering','\\includegraphics[width=3cm]{plot.png} % keep options',
    '\\caption{Measured signal.}\\label{fig:'+key+'}','\\end{figure}',''
  ].join('\n');
  const main='\\documentclass{article}\n\\usepackage{graphicx}\n\\begin{document}\n'+
    'See Figures~\\ref{fig:one} and~\\ref{fig:two}.\n'+figure('one')+
    '\\clearpage\n\\input{chapter}\n\\end{document}\n';
  const chapter=('% 🧪 Preserve Unicode and line endings.\nSecond result.\n'+figure('two')).replaceAll('\n','\r\n');
  const files={'main.tex':main,'chapter.tex':chapter,'plot.png':await raster('blue')};
  const replacement=upload('plot.png',await raster('red'));
  const pdf=upload('replacement.pdf',fs.readFileSync('latex-word-prototype/demo-render.pdf'));
  await page.setInputFiles('#openFile',Object.entries(files).map(([name,data])=>upload(name,data)));
  const first=page.locator('.page').first(), second=page.locator('.page').nth(1);
  const target=second.locator('.figure');
  await target.waitFor();
  await ready();
  assert.equal(await page.locator('.figure').count(),2);
  const pixels=where=>where.locator('img').getAttribute('src');
  const original=await pixels(first), before=await pixels(second);
  const edit=async()=>{
    await target.dblclick();
    await dialog.waitFor();
    assert.equal(await target.getAttribute('data-file'),'chapter.tex');
    assert.equal(await target.getAttribute('data-source'),String(chapter.indexOf('plot.png')));
    assert.equal(await target.getAttribute('data-end'),String(chapter.indexOf('plot.png')+'plot.png'.length));
    assert.equal(await page.inputValue('#projectFile'),'chapter.tex');
    assert(await page.isDisabled('#figureApply'));
  };
  const choose=async file=>{
    const initial=await preview.evaluate(c=>c.toDataURL());
    await page.setInputFiles('#figureFile',file);
    await page.waitForSelector('#figureApply:enabled');
    assert(initial!==await preview.evaluate(c=>c.toDataURL()));
    assert(await page.isHidden('#figureError'));
    assert(before===await pixels(second),'The preview must leave the page untouched until Apply');
  };
  const finish=async button=>{
    await page.click(button);
    await dialog.waitFor({state:'hidden'});
    await ready();
  };
  const check=async (name,data)=>{
    assert(original===await pixels(first),'The other occurrence of the same graphic changed');
    assert(before!==await pixels(second),'The edited page did not update');
    await zip({...files,'chapter.tex':chapter.replace('plot.png',name),[name]:data});
  };
  await edit();
  await choose(pdf);
  await finish('#figureCancel');
  await zip(files);

  await edit();
  await page.setInputFiles('#figureFile',upload('broken.png','Invalid image data'));
  await page.waitForSelector('#figureError');
  assert(await dialog.isVisible());
  assert(await page.isDisabled('#figureApply'));
  await choose(replacement);
  await finish('#figureApply');
  const name=await target.getAttribute('data-kind');
  assert.match(name,/^[A-Za-z0-9_][A-Za-z0-9_.-]*\.png$/);
  assert.notEqual(name.toLowerCase(),'plot.png');
  await check(name,replacement.buffer);
  await page.click('#undo');
  await ready();
  assert(before===await pixels(second));
  await zip(files);
  await page.click('#redo');
  await ready();
  await check(name,replacement.buffer);

  await page.click('#undo');
  await ready();
  await edit();
  await choose(pdf);
  await finish('#figureApply');
  await check(pdf.name,pdf.buffer);

  // Both extensionless references must keep resolving to the intended
  // asset, even when the new file has the same stem and another extension.
  const body=main.replace('\\clearpage\n\\input{chapter}',figure('two'))
    .replaceAll('\\includegraphics[','\\includegraphics*[').replaceAll('{plot.png}','{./panel}');
  const small={'pair.tex':body,'panel.png':files['plot.png']};
  await page.setInputFiles('#openFile',Object.entries(small).map(([name,data])=>upload(name,data)));
  const pair=page.locator('.figure[data-kind="panel.png"]');
  await pair.nth(1).waitFor();
  await pair.first().dblclick();
  await dialog.waitFor();
  const jpeg=upload('panel.JPEG',await raster('purple','image/jpeg'));
  // Hold the first response until the second image is already ready.
  let release,notify;
  const delay=new Promise(resolve=>release=resolve), started=new Promise(resolve=>notify=resolve);
  await page.route('**/render',async route=>{
    const response=await route.fetch();
    notify();
    await delay;
    await route.fulfill({response});
  },{times:1});
  await page.setInputFiles('#figureFile',pdf);
  await started;
  assert(await page.isDisabled('#figureApply'));
  await page.setInputFiles('#figureFile',jpeg);
  await page.waitForSelector('#figureApply:enabled');
  const chosen=await preview.evaluate(c=>c.toDataURL());
  const delayed=page.waitForResponse(r=>r.url().endsWith('/render'));
  release();
  await (await delayed).finished();
  await page.evaluate(()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r))));
  assert(chosen===await preview.evaluate(c=>c.toDataURL()));
  const renamed=await page.innerText('#figureName');
  assert.match(renamed,/^panel-\d+\.jpeg$/);
  await finish('#figureApply');
  assert.equal(await pair.count(),1);
  await zip({...small,'pair.tex':body.replace('./panel','./'+renamed),[renamed]:jpeg.buffer});
  await page.locator('.caption').first().dblclick();
  await page.waitForSelector('#captionDialog');
  await page.click('#captionCancel');
  assert.deepEqual(errors,[]);
  console.log('PASS figure replacement, preview, cancel, invalid image, shared PNG, PDF, JPEG, extensionless paths, late preview, captions, CRLF, ZIP and undo/redo');
}
(async()=>{
  const browser=await chromium.launch({channel:'chrome',chromiumSandbox:true});
  try {await exercise(browser);} finally {await browser.close();}
})().catch(err=>{console.error(err);process.exitCode=1;});
