// Run from the repository root against In Situ TeX on port 8768.
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const {execFileSync}=require('node:child_process');

async function exercise(browser) {
  const page=await browser.newPage({viewport:{width:1280,height:950}});
  page.setDefaultTimeout(20000);
  const errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  const dialog=page.locator('#styleDialog'), id='InSituTeXDisplayface';
  const source=()=>page.inputValue('#source');
  const ready=async()=>{
    await page.waitForSelector('#styleDialog:not([open]), #styleError:not([hidden])',{state:'attached'});
    assert(await dialog.isHidden(),await page.textContent('#styleError'));
    await page.waitForSelector('body[data-state=ready] #savePdf:enabled');
  };
  const press=async button=>{await page.click('#'+button); await ready();};
  const hit=(text,word,file)=>{
    const at=text.indexOf(word);
    assert(at>=0,word);
    return page.locator('.hit[data-offset="'+at+'"]'+(file?'[data-file="'+file+'"]':''));
  };
  const open=async(text,word,file,expectedStyle='',select=false)=>{
    await hit(text,word,file).click({position:{x:1,y:4}});
    if (file) assert.equal(await page.inputValue('#projectFile'),file);
    assert.equal(await page.getAttribute('.caret','data-offset'),String(text.indexOf(word)));
    if (select) {
      await page.keyboard.press('Shift+ArrowRight');
      await page.waitForSelector('.selection');
    }
    await page.click('#styles');
    await dialog.waitFor();
    assert(await page.isEnabled('#styleApply'),await page.innerText('#styleHelp'));
    assert.equal(await page.inputValue('#styleList'),expectedStyle);
  };
  const create=async()=>{
    await page.fill('#styleName','Display face');
    await page.selectOption('#styleFont','sf');
    await page.selectOption('#styleAlign','left');
    await page.fill('#styleSize','22');
    await page.fill('#styleBefore','6');
    await page.fill('#styleAfter','8');
    await press('styleApply');
  };
  const reuse=async()=>{
    await page.selectOption('#styleList',id);
    assert.equal(await page.inputValue('#styleSize'),'22');
    await press('styleApply');
  };
  const download=async button=>{
    const saved=page.waitForEvent('download');
    await page.click('#'+button);
    return (await saved).path();
  };

  // Exercise native single-file heading tags, including typing after a reflow.
  await page.goto('http://127.0.0.1:8768/');
  await ready();
  const sample=fs.readFileSync('latex-word-prototype/sample.tex','utf8');
  const title='Machine Learned Hamiltonians', intro='Introduction';
  const initial=await hit(sample,title).boundingBox();
  const section=await hit(sample,intro).boundingBox();
  const sibling=await hit(sample,'Results').boundingBox();
  await open(sample,title,null,'',true);
  assert.equal(await page.innerText('#styleTitle'),'Title style');
  await create();
  const one=await source();
  assert(one.includes('\\title{'+title+'}'));
  const moved=await hit(one,title).boundingBox();
  assert(moved.height>initial.height && moved.x<initial.x-20,'Title font and left alignment');
  await hit(one,title).click({position:{x:1,y:4}});
  await page.keyboard.type('X');
  await ready();
  assert.equal(await source(),one.replace(title,'X'+title));
  await press('undo');
  assert.equal(await source(),one);
  await open(one,intro);
  await reuse();
  const two=await source();
  assert(two.includes('\\section{Introduction}'));
  assert((await hit(two,intro).boundingBox()).height>section.height);
  assert(Math.abs((await hit(two,'Results').boundingBox()).height-sibling.height)<1);
  await open(two,intro,null,id);
  await press('styleRemove');
  const body=s=>s.slice(s.indexOf('\\begin{document}'));
  assert.equal(body(await source()),body(one));
  await press('undo');
  assert.equal(await source(),two);
  await press('undo');
  await press('undo');
  assert.equal(await source(),sample);

  // Use original file bytes for offsets and restoration, including CRLF.
  const main=String.raw`\documentclass{article}
\title{Reaction kinetics}
\author{Test Author}
\date{}
\begin{document}
\maketitle
\input{chapter}
See section \ref{sec:results}.
\end{document}
`;
  const child=['% 🧪 Preserve offsets.','\\section[Short]{Measurements}\\label{sec:results}',
               'First paragraph.','','\\subsection*{Kinetic models}','Second paragraph.','',
               '\\subsection{Control}','Final paragraph.'].join('\r\n');
  const root='main.tex', part='chapter.tex';
  await page.setInputFiles('#openFile',[[root,main],[part,child]].map(([name,s])=>
    ({name,mimeType:'text/plain',buffer:Buffer.from(s)})));
  await hit(child,'Measurements',part).waitFor();
  await ready();
  const archive=async()=>{
    const zip=await download('saveTex');
    return [root,part].map(n=>execFileSync('unzip',['-p',zip,n],{encoding:'utf8'}));
  };
  const heights=async (r,c)=>Promise.all([
    hit(r,'Reaction kinetics',root),hit(c,'Measurements',part),
    hit(c,'Kinetic models',part),hit(c,'Control',part)
  ].map(async el=>(await el.boundingBox()).height));
  const base=await heights(main,child);
  await open(main,'Reaction kinetics',root);
  await create();
  await open(child,'Measurements',part);
  assert.equal(await page.innerText('#styleTitle'),'Section heading style');
  await reuse();
  const [,first]=await archive();
  assert(first.includes('\\section[Short]{Measurements}\\label{sec:results}'));
  await open(first,'Kinetic models',part);
  assert.equal(await page.innerText('#styleTitle'),'Subsection heading style');
  await reuse();
  const [styled,chapter]=await archive();
  assert(chapter.includes('\\subsection*{Kinetic models}'));
  assert(await hit(chapter,'First paragraph',part).isVisible());
  assert(await hit(chapter,'Second paragraph',part).isVisible());
  const large=await heights(styled,chapter);
  for (let i=0;i<3;i++) assert(large[i]>base[i],'Expected a larger heading '+i);
  assert(Math.abs(large[3]-base[3])<1,'Unstyled sibling changed');
  await open(chapter,'Kinetic models',part,id);
  await page.fill('#styleSize','10');
  await page.selectOption('#styleAlign','right');
  await press('styleSave');
  const [updated,unchanged]=await archive();
  assert.equal(unchanged,chapter);
  const small=await heights(updated,unchanged);
  for (let i=0;i<3;i++) assert(small[i]<large[i],'Update all missed heading '+i);
  const pdf=await download('savePdf');
  const text=execFileSync('.venv/bin/python',['-c',
    'import sys,pymupdf;print(" ".join(p.get_text() for p in pymupdf.open(sys.argv[1])))',pdf],{encoding:'utf8'});
  assert.match(text,/See\s+section\s+1\./);
  assert(!text.includes('??'));
  await press('undo');
  assert.deepEqual(await archive(),[styled,chapter]);
  await open(chapter,'Kinetic models',part,id);
  await press('styleRemove');
  assert.equal((await archive())[1],first);
  await open(first,'Measurements',part,id);
  await press('styleRemove');
  assert.equal((await archive())[1],child);
  await press('undo');
  assert.equal((await archive())[1],first);

  // A two-line custom title and titlesec use different TeX paths.
  const custom=String.raw`\documentclass{article}
\usepackage{titlesec,hyperref}
\titleformat{\section}{\Large\bfseries}{\thesection}{.7em}{}
\newcommand{\bigtitle}[1]{\noindent{\Large\bfseries #1\par}}
\begin{document}
\bigtitle{Scientific\\Models}
\input{chapter}
\end{document}
`;
  const sectionText='\\section{Observations}\\label{sec:obs}\nA body paragraph.\n\\section{Another}\nFinal paragraph.\n';
  await page.setInputFiles('#openFile',[[root,custom],[part,sectionText]].map(([name,s])=>
    ({name,mimeType:'text/plain',buffer:Buffer.from(s)})));
  await hit(custom,'Scientific',root).waitFor();
  await ready();
  const titleBefore=await hit(custom,'Scientific',root).boundingBox();
  const siblingBefore=await hit(sectionText,'Another',part).boundingBox();
  await open(custom,'Models',root);
  await create();
  const [customStyled]=await archive();
  assert((await hit(customStyled,'Scientific',root).boundingBox()).height>titleBefore.height);
  await open(sectionText,'Observations',part);
  await reuse();
  const [,sectionStyled]=await archive();
  assert((await hit(sectionStyled,'Observations',part).boundingBox()).height>siblingBefore.height);
  assert(Math.abs((await hit(sectionStyled,'Another',part).boundingBox()).height-siblingBefore.height)<1);
  await open(sectionStyled,'Observations',part,id);
  await press('styleRemove');
  assert.deepEqual(await archive(),[customStyled,sectionText]);
  await open(customStyled,'Models',root,id);
  await press('styleRemove');
  assert.equal((await archive())[0].replace(/^\\newenvironment.*\n/m,''),custom);

  // Reopen the same title and headings as saved before the rename. Clearing
  // a style must only remove that instance and its last unused helper.
  const old=s=>s.replaceAll('InSituTeX','PageTeX');
  await page.setInputFiles('#openFile',[[root,old(styled)],[part,old(chapter)]].map(([name,s])=>
    ({name,mimeType:'text/plain',buffer:Buffer.from(s)})));
  await hit(old(chapter),'Kinetic models',part).waitFor();
  await ready();
  assert.deepEqual(await archive(),[old(styled),old(chapter)]);
  await open(old(chapter),'Kinetic models',part,old(id));
  await press('styleRemove');
  assert.deepEqual(await archive(),[old(styled),old(first)]);
  await open(old(first),'Measurements',part,old(id));
  await press('styleRemove');
  assert.equal((await archive())[1],child);
  await open(old(styled),'Reaction kinetics',root,old(id));
  await press('styleRemove');
  assert.equal((await archive())[0].replace(/^\\newenvironment.*\n/m,''),main);
  assert.deepEqual(errors,[]);
  console.log('PASS title, section and subsection styles, reuse, update all, typing, clear, undo, CRLF, ZIP and PDF references');
}

(async()=>{
  const browser=await chromium.launch({channel:'chrome',chromiumSandbox:true});
  try {await exercise(browser);} finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
