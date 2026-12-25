// Run from the repository root against In Situ TeX on port 8768.
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const {execFileSync}=require('node:child_process');

async function exercise(browser) {
  const page=await browser.newPage({viewport:{width:1280,height:950}});
  page.setDefaultTimeout(20000);
  const errors=[];
  page.on('pageerror',err=>errors.push(err.message));
  const paragraph='Shared text with $x^2$ in both files.';
  const main=['\\documentclass{article}','\\input{setup}','\\begin{document}',
              paragraph,'','\\input{chapter}','','\\end{document}',''].join('\n');
  const child=['% 🧪 Keep these line endings.','','Earlier paragraph.','',
               '\\section{Results}\\label{sec:results}','% Preserve this note.',paragraph].join('\r\n');
  const files={'main.tex':main,'setup.tex':'\\newcommand{\\InSituTeXTaken}{Reserved}\n','chapter.tex':child};
  const id='InSituTeXBodytext';
  const definition='\\newenvironment{InSituTeXBodytext}{\\par\\vspace{12pt}\\sffamily'+
    '\\fontsize{14pt}{16.8pt}\\selectfont\\raggedleft}{\\par\\vspace{8pt}}% Body text';
  const defined=main.replace('\\begin{document}',definition+'\n\\begin{document}');
  const wrap=(text,nl)=>text.replace(paragraph,['\\begin{'+id+'}',paragraph,'\\end{'+id+'}'].join(nl));
  const styledChild=wrap(child,'\r\n'), styledMain=wrap(defined,'\n');
  const updated=styledMain.replace('\\sffamily\\fontsize{14pt}{16.8pt}\\selectfont\\raggedleft',
                                   '\\ttfamily\\fontsize{10pt}{12pt}\\selectfont\\centering');

  const button=page.locator('#styles'), dialog=page.locator('#styleDialog');
  const hit=(name,text,word=paragraph)=>page.locator('.hit[data-file="'+name+'"][data-offset="'+text.indexOf(word)+'"]');
  const ready=async()=>{
    await dialog.waitFor({state:'hidden'});
    await page.waitForSelector('body[data-state=ready] #savePdf:enabled');
    assert(await button.isVisible());
  };
  const check=async(root,chapter)=>{
    await ready();
    const expected={...files,'main.tex':root,'chapter.tex':chapter};
    const download=page.waitForEvent('download');
    await page.click('#saveTex');
    const zip=await (await download).path();
    assert.deepEqual(execFileSync('unzip',['-Z1',zip],{encoding:'utf8'}).trim().split('\n').sort(),
                     Object.keys(expected).sort());
    for (const [name,source] of Object.entries(expected))
      assert.deepEqual(execFileSync('unzip',['-p',zip,name]),Buffer.from(source),name);
  };
  const caret=async(name,text)=>{
    assert.equal(await page.inputValue('#projectFile'),name);
    assert.equal(await page.getAttribute('.caret','data-offset'),String(text.indexOf(paragraph)));
    assert.equal(await page.inputValue('#source'),text.replaceAll('\r\n','\n'));
  };
  const click=async(name,text)=>{
    await hit(name,text).click({position:{x:1,y:5}});
    await caret(name,text);
  };
  await page.goto('http://127.0.0.1:8768/');
  await page.waitForSelector('.hit');
  await page.setInputFiles('#openFile',Object.entries(files).map(([name,text])=>
    ({name,mimeType:'text/plain',buffer:Buffer.from(text)})));
  await hit('chapter.tex',child).waitFor();
  await ready();

  // A drag across a heading must not wrap the section command.
  const earlier=await hit('chapter.tex',child,'Earlier').boundingBox();
  const before=await hit('chapter.tex',child).boundingBox();
  await page.mouse.move(earlier.x+1,earlier.y+5);
  await page.mouse.down();
  await page.mouse.move(before.x+3,before.y+5,{steps:12});
  await page.mouse.up();
  await page.waitForSelector('.selection.blocked');
  await button.click();
  assert(await page.isDisabled('#styleApply'));
  await page.click('#styleClose');

  await click('chapter.tex',child);
  await button.click();
  await page.fill('#styleName','Taken');
  await page.click('#styleSave');
  await page.waitForSelector('#styleError');
  assert(await dialog.isVisible());
  await page.fill('#styleName','Body text');
  await page.selectOption('#styleFont','sf');
  await page.selectOption('#styleAlign','right');
  await page.fill('#styleSize','14');
  await page.fill('#styleBefore','12');
  await page.fill('#styleAfter','8');
  // Simulate a failed build after the candidate has changed both files.
  const revision=await page.getAttribute('#pages','data-revision');
  await page.route('**/render',route=>route.fulfill({json:{error:'Project build failed'}}),{times:1});
  await page.click('#styleApply');
  await page.locator('#styleError',{hasText:'Project build failed'}).waitFor();
  assert.equal(await page.getAttribute('#pages','data-revision'),revision);
  await caret('chapter.tex',child);
  assert(await page.isEnabled('#styleApply'));
  await page.click('#styleApply');
  await check(defined,styledChild);
  await caret('chapter.tex',styledChild);
  const childBox=await hit('chapter.tex',styledChild).boundingBox();
  assert(childBox.height>before.height && childBox.x>before.x+50);

  // One undo must remove the definition and its first use together.
  await page.click('#undo');
  await check(main,child);
  await page.click('#redo');
  await check(defined,styledChild);
  await click('chapter.tex',styledChild);
  await page.keyboard.type('X');
  await check(defined,styledChild.replace(paragraph,'X'+paragraph));
  await page.click('#undo');
  await check(defined,styledChild);

  await click('main.tex',defined);
  await button.click();
  await page.selectOption('#styleList',id);
  await page.click('#styleApply');
  await check(styledMain,styledChild);
  await caret('main.tex',styledMain);
  const mainBox=await hit('main.tex',styledMain).boundingBox();

  // Updating from the child changes only the root source, but both
  // paragraphs must respond and the caret must remain in the child.
  await click('chapter.tex',styledChild);
  await button.click();
  assert.equal(await page.inputValue('#styleList'),id);
  await page.selectOption('#styleFont','tt');
  await page.selectOption('#styleAlign','center');
  await page.fill('#styleSize','10');
  await page.click('#styleSave');
  await check(updated,styledChild);
  await caret('chapter.tex',styledChild);
  assert((await hit('chapter.tex',styledChild).boundingBox()).height<childBox.height);
  assert((await hit('main.tex',updated).boundingBox()).height<mainBox.height);
  await page.click('#undo');
  await check(styledMain,styledChild);
  await button.click();
  await page.click('#styleRemove');
  await check(styledMain,child);
  await caret('chapter.tex',child);

  // Saving without applying from an included file only edits the preamble.
  await button.click();
  await page.fill('#styleName','Another');
  await page.click('#styleSave');
  const saved='\\newenvironment{InSituTeXAnother}{\\par\\vspace{0pt}\\rmfamily'+
              '\\fontsize{11pt}{13.2pt}\\selectfont}{\\par\\vspace{0pt}}% Another';
  await check(styledMain.replace('\\begin{document}',saved+'\n\\begin{document}'),child);
  await caret('chapter.tex',child);
  await page.click('#undo');
  await check(styledMain,child);
  assert.deepEqual(errors,[]);
  console.log('PASS project Styles, name conflicts, protected selection, apply, reuse, update all, caret, typing, clear, CRLF, exact ZIP and undo/redo');
}

(async()=>{
  const browser=await chromium.launch({channel:'chrome',chromiumSandbox:true});
  try {await exercise(browser);} finally {await browser.close();}
})().catch(err=>{console.error(err);process.exitCode=1;});
