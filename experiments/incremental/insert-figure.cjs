// Run from the repository root against live.py. Set INSITUTEX_PORT for an isolated server.
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const {execFileSync}=require('node:child_process');
const fs=require('node:fs');

async function exercise(browser) {
  const page=await browser.newPage({viewport:{width:1300,height:900}});
  page.setDefaultTimeout(20000);
  const errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  const ready=()=>page.waitForSelector('body[data-state=ready] #savePdf:enabled');
  const dialog=page.locator('#figureDialog'), button=page.locator('#insertFigure');
  const source=page.locator('#source'), image=page.locator('.figure');
  const download=async selector=>{
    const pending=page.waitForEvent('download');
    await page.click(selector);
    return (await pending).path();
  };
  const archive=async()=>{
    const path=await download('#saveTex');
    const names=execFileSync('unzip',['-Z1',path],{encoding:'utf8'}).trim().split('\n');
    return Object.fromEntries(names.map(n=>[n,execFileSync('unzip',['-p',path,n])]));
  };
  const open=async files=>{
    const old=await page.getAttribute('#pages','data-revision');
    await page.setInputFiles('#openFile',Object.entries(files).map(([name,text])=>
      ({name,buffer:Buffer.from(text),mimeType:'text/plain'})));
    await page.waitForFunction(r=>document.querySelector('#pages').dataset.revision!==r,old);
    await ready();
    assert(await button.isVisible());
  };
  await page.goto('http://127.0.0.1:'+(process.env.INSITUTEX_PORT||8768)+'/');
  await ready();
  const png=Buffer.from(await page.evaluate(()=>{
    const c=document.createElement('canvas');
    c.width=320;
    c.height=90;
    const ctx=c.getContext('2d');
    ctx.fillStyle='#14665c';
    ctx.fillRect(0,0,c.width,c.height);
    ctx.fillStyle='white';
    ctx.fillRect(20,42,280,6);
    return c.toDataURL().split(',')[1];
  }),'base64');

  const preamble='\\documentclass{article}\n% Keep the original preamble.\n';
  const start='\\begin{document}\nSee Figure~\\ref{fig:trace}.\n';
  const text='The measured signal remains stable.\n';
  const end='\\end{document}\n';
  const caption='Measured trace.';
  for (const project of [false,true]) {
    const main=project ? preamble+'\\usepackage{graphicx}\n'+start+
      '\\section{Data}\\label{fig:used}\n\\clearpage\n\\input{part}\n'+end :
      preamble+start+text+end;
    const part=('% 🧪 Preserve the comment and CRLF.\n'+text).replaceAll('\n','\r\n');
    const files=project?{'main.tex':main,'part.tex':part}:{'main.tex':main};
    const file=project?'part.tex':'main.tex', original=files[file], at=original.indexOf('signal');
    const normalized=original.replaceAll('\r\n','\n');
    await open(files);
    const place=async()=>{
      const hit='.hit[data-offset="'+at+'"]'+(project?'[data-file="part.tex"]':'');
      await page.locator(hit).click({position:{x:1,y:4}});
      assert.equal(await page.getAttribute('.caret','data-offset'),String(at));
      if (project) assert.equal(await page.inputValue('#projectFile'),file);
    };
    const blocked=async expected=>{
      if (await button.isEnabled()) await button.click();
      assert(await dialog.isHidden());
      assert.equal(await source.inputValue(),expected);
      assert.equal(await image.count(),0);
    };
    await place();
    await page.keyboard.press('Shift+ArrowRight');
    await page.waitForSelector('.selection');
    await blocked(normalized);
    await place();
    await page.click('#sourceToggle');
    await source.fill(normalized+'% Draft');
    await blocked(normalized+'% Draft');
    await source.fill(normalized);
    await page.click('#cancel');

    const preview=async (duplicate,chooseFirst=false)=>{
      await place();
      await button.click();
      await dialog.waitFor();
      assert(await page.isDisabled('#figureApply'));
      const asset={name:'trace.png',mimeType:'image/png',buffer:png};
      let release, requests=0;
      const count=r=>{if(r.url().endsWith('/render')) requests++;};
      if (chooseFirst) {
        // Simulate typing while the first image preview is still arriving.
        const delay=new Promise(resolve=>release=resolve);
        page.on('request',count);
        await page.route('**/render',async route=>{
          const response=await route.fetch();
          await delay;
          await route.fulfill({response});
        },{times:1});
        const loading=page.waitForRequest(r=>r.url().endsWith('/render'));
        await page.setInputFiles('#figureFile',asset);
        await loading;
        await page.fill('#figureCaption','Discarded draft');
        await page.waitForTimeout(450);
      }
      await page.fill('#figureCaption',caption);
      await page.fill('#figureLabel',duplicate?'fig:used':'fig:trace');
      if (chooseFirst) {
        await page.waitForTimeout(450);
        assert.equal(requests,1);
        assert(await page.isDisabled('#figureApply'));
        release();
      } else await page.setInputFiles('#figureFile',asset);
      if (duplicate) {
        await page.locator('#figureError',{hasText:/duplicate|already|in use/i}).waitFor();
        assert(await page.isDisabled('#figureApply'));
        await page.fill('#figureLabel','fig:trace');
      }
      await page.waitForSelector('#figureApply:enabled');
      if (chooseFirst) {
        page.off('request',count);
        assert.equal(requests,2);
      }
      await page.locator('#figurePreview canvas').first().waitFor();
      assert(await page.isHidden('#figureError'));
      assert.equal(await source.inputValue(),normalized);
      assert.equal(await image.count(),0);
    };
    const assertOriginal=async()=>{
      await ready();
      assert.equal(await image.count(),0);
      if (project) assert.deepEqual(await archive(),{'main.tex':Buffer.from(main),'part.tex':Buffer.from(part)});
      else {
        assert.equal(await page.innerText('#saveLabel'),'Save .tex');
        assert.deepEqual(fs.readFileSync(await download('#saveTex')),Buffer.from(main));
      }
    };
    await preview(project);
    await page.click('#figureCancel');
    await dialog.waitFor({state:'hidden'});
    await assertOriginal();
    await preview(false,!project);
    if (!project) await dialog.screenshot({path:'.local/insert-figure.png'});
    await page.click('#figureApply');
    await dialog.waitFor({state:'hidden'});
    await ready();
    assert.equal(await image.count(),1);
    assert.equal(await image.getAttribute('data-file'),file);
    const saved=await archive();
    assert.deepEqual(Object.keys(saved).sort(),[...Object.keys(files),'trace.png'].sort());
    assert.deepEqual(saved['trace.png'],png);
    if (project) assert.deepEqual(saved['main.tex'],Buffer.from(main));
    const result=saved[file].toString();
    const graphicx=/\\usepackage\s*(?:\[[^\]]*\]\s*)?\{graphicx\}[^\S\r\n]*\r?\n/g;
    const root=saved['main.tex'].toString();
    assert.equal(root.slice(0,root.indexOf('\\begin{document}')).match(graphicx)?.length,1);
    // Removing the one package declaration and the new float must recover
    // the original source on both sides of the exact UTF-16 insertion point.
    const body=project?result:result.replace(graphicx,'');
    assert(body.startsWith(original.slice(0,at)));
    assert(body.endsWith(original.slice(at)));
    const inserted=body.slice(at,body.length-(original.length-at));
    if (project) assert(!/(?<!\r)\n/.test(inserted));
    assert.match(inserted,/^(?:\s|%[^\r\n]*)*\\begin\{figure\}[\s\S]*\\end\{figure\}(?:\s|%[^\r\n]*)*$/);
    assert.match(inserted,/\\includegraphics\*?\s*(?:\[[^\]]*\]\s*)?\{trace\.png\}/);
    assert.match(inserted,/\\caption\s*\{Measured trace\.\}[\s\S]*\\label\s*\{fig:trace\}/);
    assert.equal(+await image.getAttribute('data-source'),result.indexOf('trace.png'));
    const after=result.indexOf('signal remains');
    assert.equal(+await page.getAttribute('.caret','data-offset'),after);
    assert(await page.locator('.hit[data-offset="'+after+'"][data-file="'+file+'"]').isVisible());
    const pdf=execFileSync('.venv/bin/python',['-c',
      'import pymupdf,sys; print(" ".join(" ".join(p.get_text().split()) for p in pymupdf.open(sys.argv[1])))',
      await download('#savePdf')],{encoding:'utf8'});
    assert.match(pdf,/See Figure 1\./);
    assert.match(pdf,/Figure 1: Measured trace\./);
    assert.match(pdf,/The measured signal remains stable\./);

    await image.dblclick();
    await dialog.waitFor();
    assert.equal(await page.innerText('#figureName'),'trace.png');
    await page.click('#figureCancel');
    await dialog.waitFor({state:'hidden'});
    await page.locator('.caption').first().dblclick();
    await page.waitForSelector('#captionDialog');
    assert.equal(await page.inputValue('#captionInput'),caption);
    await page.click('#captionCancel');
    await page.click('#undo');
    await assertOriginal();
    await page.click('#redo');
    await ready();
    assert.deepEqual(await archive(),saved);
    const refAt=result.indexOf('measured');
    await page.locator('.hit[data-file="'+file+'"][data-offset="'+refAt+'"]').click({position:{x:1,y:4}});
    await page.click('#insertRef');
    await page.selectOption('#refList','fig:trace');
    await page.click('#refForm [type=submit]');
    await ready();
    const referenced=await archive();
    const updated=result.slice(0,refAt)+'Figure~\\ref{fig:trace} '+result.slice(refAt);
    assert.deepEqual(referenced,{...saved,[file]:Buffer.from(updated)});
    await page.click('#undo');
    await ready();
    assert.deepEqual(await archive(),saved);
  }
  assert.deepEqual(errors,[]);
  console.log('PASS Figure insertion, standalone and included sources, selection and draft guards, preview, cancel, duplicate labels, reference, PDF, ZIP, caption and image editors, undo/redo');
}
(async()=>{
  const browser=await chromium.launch({channel:'chrome',chromiumSandbox:true});
  try {await exercise(browser);} finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
