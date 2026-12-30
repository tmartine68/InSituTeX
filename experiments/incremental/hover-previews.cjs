// Run against an isolated live.py with INSITUTEX_PORT set.
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const port=Number(process.env.INSITUTEX_PORT);
assert(Number.isInteger(port) && port>0 && port<65536 && ![8768,8769].includes(port));

async function exercise(page) {
  const errors=[];
  page.on('pageerror',error=>errors.push(error.message));
  let requests=0;
  page.on('request',()=>requests++);
  page.setDefaultTimeout(25000);
  const card=page.locator('#referencePreview');
  const hidden=()=>card.waitFor({state:'hidden'});
  const ready=()=>page.waitForFunction(()=>document.body.dataset.state==='ready' && rendered===revision);
  const open=async files=>{
    const revisionBefore=await page.evaluate(()=>revision);
    await page.setInputFiles('#openFile',Object.entries(files).map(([name,text])=>
      ({name,mimeType:'text/plain',buffer:Buffer.from(text)})));
    await page.waitForFunction(before=>revision>before,revisionBefore);
    await ready();
  };
  const snapshot=()=>page.evaluate(()=>[doc.name,doc.cursor,revision,doc.source,doc.project?.files]);
  const check=async (target,keys,shot,n=keys?.length??1)=>{
    await target.scrollIntoViewIfNeeded();
    const state=await snapshot(),before=requests;
    await target.hover();
    await card.waitFor({state:'visible',timeout:3000});
    await page.waitForFunction(()=>!document.querySelector('#referencePreview').hidden);
    assert.deepEqual(await snapshot(),state);
    assert.equal(requests,before,'hover requested another render or network resource');
    // Compare actual tooltip pixels with the real destination page for
    // each key, including multiple disjoint items and a distant display.
    const result=await target.evaluate((el,keys)=>{
      const card=document.querySelector('#referencePreview');
      const bounds=card.getBoundingClientRect(), link=el.getBoundingClientRect();
      const canvases=[...card.querySelectorAll('canvas')];
      const boxes=keys?keys.flatMap(key=>pageLayout.data.pages.flatMap((p,i)=>
        p.bibliography.filter(b=>b[0]===key).map(b=>[i,...b.slice(1)]))):el.previewRegions;
      const matches=boxes.map(([i,x,y,right,bottom],k)=>{
        const img=pageLayout.images[i],p=pageLayout.data.pages[i],pad=keys?1:3;
        const sx=img.naturalWidth/p.width,sy=img.naturalHeight/p.height;
        const left=Math.floor((x-pad)*sx),top=Math.floor((y-pad)*sy);
        const copy=document.createElement('canvas');
        copy.width=Math.ceil((right+pad)*sx)-left;
        copy.height=Math.ceil((bottom+pad)*sy)-top;
        const ctx=copy.getContext('2d');
        ctx.drawImage(img,-left,-top);
        return canvases[k]?.toDataURL()===copy.toDataURL() &&
          ctx.getImageData(0,0,copy.width,copy.height).data.some((n,k)=>k%4!==3 && n<120);
      });
      return {inView:bounds.left>=0 && bounds.top>=0 && bounds.right<=innerWidth &&
        bounds.bottom<=innerHeight && (link.top>=bounds.bottom || link.bottom<=bounds.top),
        count:canvases.length,matches};
    },keys);
    assert.deepEqual(result,{inView:true,count:n,matches:Array(n).fill(true)});
    if (process.env.HOVER_SCREEN && shot)
      await page.screenshot({path:process.env.HOVER_SCREEN+'-'+shot+'.png'});
  };

  await page.goto('http://127.0.0.1:'+port+'/');
  await ready();
  const main=String.raw`\documentclass{article}
\usepackage{amsmath,hyperref}
\begin{document}
\section{Background}\label{intro}
\input{chapter}
\newpage
\begin{equation}
E=\frac{p^2}{2m}+V(x)\label{energy}
\end{equation}
\newpage
\bibliographystyle{plain}
\bibliography{refs}
\end{document}`;
  const chapter='% 🧪\r\n'+String.raw`Several experiments \cite{alpha,gamma} support this model.
The relation in Eq.~\eqref{energy} also appears in a later analysis \cite{beta}.
See Section~\ref{intro}.`;
  const refs=['Adams','Bell','Curie'].map((name,i)=>'@article{'+['alpha','beta','gamma'][i]+
    ',author={'+name+', Jane},title={Study '+(i+1)+' of the interaction energy},'+
    'journal={Journal of Physics},volume={42},pages={15--20},year={'+(2000+i)+'}}').join('\n');
  const files={'main.tex':main,'chapter.tex':chapter,'refs.bib':refs};
  await open(files);
  const group=page.locator('.citation').first(), single=page.locator('.citation').last();
  const ref=page.locator('.reference');
  assert.equal(await ref.count(),1,'section reference is not an equation');
  await check(group,['alpha','gamma'],'bib');
  assert.match(await card.textContent(),/Page 3/);
  await card.hover();
  await page.waitForTimeout(300);
  assert(await card.isVisible());
  await page.keyboard.press('Escape');
  await hidden();
  await check(single,['beta']);
  await page.mouse.move(2,2);
  await hidden();
  await check(ref,null,'math');
  assert.match(await card.textContent(),/Page 2/);
  await page.mouse.wheel(0,160);
  await hidden();
  console.log('PASS exact grouped/single bibliography and equation pixels, source and caret, no requests, Escape, leave, scroll');

  await check(group,['alpha','gamma']);
  await group.dblclick();
  await hidden();
  await page.waitForSelector('#citeDialog');
  assert.deepEqual(await page.locator('#citeList :checked').evaluateAll(items=>items.map(i=>i.value)),['alpha','gamma']);
  await page.uncheck('#citeList input[value="alpha"]');
  await page.click('#citeApply');
  await page.waitForSelector('#citeDialog',{state:'hidden'});
  await ready();
  await check(group,['gamma']);
  await page.click('#undo');
  await ready();
  assert.deepEqual(await page.evaluate(()=>doc.project.files),files);
  await check(group,['alpha','gamma']);
  await page.locator('.equation').first().dblclick();
  await hidden();
  assert.equal(await page.inputValue('#equationLabel'),'energy');
  await page.click('#formulaCancel');
  console.log('PASS double-click editors, BibTeX renumbering and exact undo');

  const acs=String.raw`\documentclass[journal=jctcce,manuscript=article,layout=onecolumn]{achemso}
\title{A short study}
\author{Academic Author}
\affiliation{Example Laboratory}
\email{a@example.org}
\begin{document}
Several groups obtained these results \cite{alpha,beta,gamma}.
For the derivation in Ref.~\citenum{beta}, see the discussion below.
\bibliography{refs}
\end{document}`;
  await open({'study.tex':acs,'refs.bib':refs});
  await check(group,['alpha','beta','gamma'],'acs');
  const numerical=page.locator('.citation[data-source="'+acs.indexOf('\\citenum')+'"]');
  // A queued scroll notification can follow pointerover even if the
  // viewport is already at rest. It must not cancel this hover.
  await numerical.evaluate(el=>el.addEventListener('pointerover',()=>{
    requestAnimationFrame(()=>document.querySelector('#canvas').dispatchEvent(new Event('scroll')));
  },{once:true}));
  await check(numerical,['beta'],'citenum');
  await numerical.dblclick();
  await hidden();
  await page.waitForSelector('#citeDialog');
  assert.deepEqual(await page.locator('#citeList :checked').evaluateAll(items=>items.map(i=>i.value)),['beta']);
  await page.uncheck('#citeList input[value="beta"]');
  await page.check('#citeList input[value="gamma"]');
  await page.click('#citeApply');
  await page.waitForSelector('#citeDialog',{state:'hidden'});
  await ready();
  assert.equal(await page.inputValue('#source'),acs.replace('\\citenum{beta}','\\citenum{gamma}'));
  await check(numerical,['gamma']);
  await page.click('#undo');
  await ready();
  assert.equal(await page.inputValue('#source'),acs);
  await check(numerical,['beta']);
  console.log('PASS ACS numerical citation hover, edit, preserved command, punctuation and undo');
  await page.mouse.move(2,2);
  await hidden();
  const keys=Array.from({length:12},(_,i)=>'item'+(i+1));
  const list=['\\documentclass{article}','\\begin{document}',
    'Many studies \\cite{'+keys.join(',')+'}.',
    '\\begin{thebibliography}{12}',
    ...keys.map(key=>'\\bibitem{'+key+'} Printed entry for '+key+'.'),
    '\\end{thebibliography}','\\end{document}'].join('\n');
  await open({'manual.tex':list});
  await check(group,keys);
  const y=await page.locator('#canvas').evaluate(el=>el.scrollTop);
  await card.hover();
  await page.mouse.wheel(0,200);
  await page.waitForFunction(()=>document.querySelector('#referencePreview').scrollTop>0);
  assert.equal(await page.locator('#canvas').evaluate(el=>el.scrollTop),y);
  await page.keyboard.press('Escape');
  await hidden();
  console.log('PASS ACS superscript and scrollable manual bibliography without scrolling the paper');

  const split=String.raw`\documentclass[twocolumn]{article}
\usepackage{hyperref}
\pagestyle{myheadings}
\markboth{Excluded Header}{Excluded Header}
\setlength{\textheight}{130pt}
\begin{document}
One \cite{bar} sentence.\footnote{Excluded Footnote}
\begin{thebibliography}{3}
\bibitem{foo} Neighboring entry.
\bibitem{bar} SPLIT. ${'More words to check for a long paragraph of bibliography lines. '.repeat(9)}TO END.
\bibitem{baz} Last reference.
\end{thebibliography}
\end{document}`;
  await open({'split.tex':split});
  await check(group,['bar'],'split',2);
  assert.equal(await card.locator('.entry').count(),1);
  assert.match(await card.textContent(),/Page 1/);
  console.log('PASS same-page column break, separate crops for one entry');

  const plain=String.raw`\documentclass{article}
\begin{document}
This result (\ref{eq:test}) follows.
\begin{equation}
a=b+c\label{eq:test}
\end{equation}
\end{document}`;
  await open({'simple.tex':plain});
  await page.setViewportSize({width:810,height:540});
  await check(ref,null,'simple');
  await page.click('#sourceToggle');
  await hidden();
  await page.fill('#source',plain+'% draft');
  await ref.hover();
  await page.waitForTimeout(450);
  assert(await card.isHidden());
  assert.deepEqual(errors,[]);
  console.log('PASS standalone reference on a narrow page and no stale preview while drafting');
}

(async()=>{
  const browser=await chromium.launch({channel:'chrome',chromiumSandbox:true});
  try {
    await exercise(await browser.newPage({viewport:{width:1190,height:840}}));
  } finally {await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
