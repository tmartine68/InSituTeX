// Run from the checkout against a separate live.py with INSITUTEX_PORT set.
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const port=Number(process.env.INSITUTEX_PORT);
assert(Number.isInteger(port) && port>0 && port<65536 && ![8768,8769].includes(port),
       'Set INSITUTEX_PORT to the isolated editor service.');

async function exercise(page,dir) {
  page.setDefaultTimeout(30000);
  const errors=[];
  page.on('pageerror',error=>errors.push(error.message));
  const root='paper/main.tex';
  const cases=[
    ['acknowledgement','The authors thank the laboratory team.','laboratory'],
    ['suppinfo','Files include the revised results.','revised']
  ];
  const files={
    [root]:['\\documentclass[journal=jctcce,manuscript=article,layout=onecolumn]{achemso}',
      '\\title{A short study}','\\author{A. Author}','\\affiliation{Example Lab}',
      '\\email{a@example.org}','\\begin{document}','Our results follow.',
      ...cases.map(([env])=>'\\input{'+env+'/notes}'),'\\end{document}',''].join('\n')
  };
  // Equal basenames distinguish the two nested files. Keep the very first
  // run of prose next to the environment opener, without a blank paragraph.
  for (const [env,line] of cases) {
    files[env+'/notes.tex']=['% 🧪 Keep this comment.','\\begin{'+env+'}',line,
      '\\end{'+env+'}',''].join('\r\n');
  }
  for (const [name,text] of Object.entries(files)) {
    const file=path.join(dir,name);
    fs.mkdirSync(path.dirname(file),{recursive:true});
    fs.writeFileSync(file,text);
  }
  const ready=()=>page.waitForFunction(()=>document.body.dataset.state==='ready' && rendered===revision);
  await page.goto('http://127.0.0.1:'+port+'/');
  await ready();
  await page.setInputFiles('#openFile',path.join(dir,root));
  const chooser=page.waitForEvent('filechooser');
  await page.click('#chooseFolder');
  await (await chooser).setFiles(dir);
  await page.waitForFunction(name=>doc.project?.root===name,root);
  await ready();

  for (const [env,line,word] of cases) {
    const file=env+'/notes.tex',source=files[file];
    const from=source.indexOf(word),to=from+word.length,end=source.indexOf(line)+line.length;
    const hit=at=>page.locator('.hit[data-file="'+file+'"][data-offset="'+at+'"]');
    const caret=async at=>assert.deepEqual(await page.evaluate(()=>[doc.name,doc.cursor?.offset,
      document.querySelector('.caret')?.dataset.offset]),[file,at,String(at)]);
    const check=async text=>{
      await ready();
      assert.deepEqual(await page.evaluate(()=>doc.project.files),{...files,[file]:text});
      assert.equal(await page.inputValue('#projectFile'),file);
      assert.equal(await page.inputValue('#source'),text.replaceAll('\r\n','\n'));
    };
    await hit(from).scrollIntoViewIfNeeded();
    const left=await hit(from).boundingBox(),right=await hit(to-1).boundingBox();
    const y=left.y+left.height/2;
    await page.mouse.move(left.x+1,y);
    await page.mouse.down();
    await caret(from);
    await page.mouse.move(right.x+right.width-1,y,{steps:6});
    await page.mouse.up();
    assert.deepEqual(await page.evaluate(()=>selection && [selection.a,selection.b,selection.safe]),
                     [from,to,true]);
    assert.equal(await page.locator('.selection:not(.blocked)').count(),1);
    await page.keyboard.type('X');
    await check(source.slice(0,from)+'X'+source.slice(to));
    await page.click('#undo');
    await check(source);

    // Click the paper just beyond the last printed glyph. The insertion
    // must precede the original CRLF and the closing environment command.
    await hit(end-1).scrollIntoViewIfNeeded();
    const period=await hit(end-1).boundingBox();
    await page.mouse.click(period.x+period.width+4,period.y+period.height/2);
    await caret(end);
    await page.keyboard.type('Y');
    await check(source.slice(0,end)+'Y'+source.slice(end));
    await caret(end+1);
    await page.click('#undo');
    await check(source);
    console.log('PASS ACS',env,'drag, replacement, final insertion, nested source and exact undo');
  }
  assert.deepEqual(errors,[]);
}

(async()=>{
  const browser=await chromium.launch({channel:'chrome',chromiumSandbox:true});
  const dir=fs.mkdtempSync(path.join(os.tmpdir(),'acs-backmatter-'));
  try {
    await exercise(await browser.newPage({viewport:{width:1280,height:950}}),dir);
  } finally {
    await browser.close();
    fs.rmSync(dir,{recursive:true,force:true});
  }
})().catch(err=>{console.error(err);process.exitCode=1;});
