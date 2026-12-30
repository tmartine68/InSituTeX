// Run from the repository root against the trusted local Live server.
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const fs=require('node:fs'),os=require('node:os'),path=require('node:path');
const {execFileSync}=require('node:child_process');

async function exercise(browser,dir) {
  const main=String.raw`\documentclass{article}
\begin{document}
An opening sentence.
\input{child}
\bibliographystyle{journal}
\bibliography{refs,second}
\end{document}
`;
  const child='Some evidence here. More text \\cite{first}.\n';
  const refs='@book{first, author={Bell, Jane}, title={Alpha {Study}}, year=1988, publisher={House}}\r\n';
  const second='@article{curie:1903, author="Marie Curie", title="First paper", year=1903, journal={Physics}}\n'+
    '@book{second, title={Final {Study}}, author={Gray, Ann}, year={2020}, publisher={House}}\n';
  const style=fs.readFileSync(execFileSync('kpsewhich',['plain.bst'],{encoding:'utf8'}).trim(),'utf8');
  const files={'main.tex':main,'child.tex':child,'refs.bib':refs,'second.bib':second,'journal.bst':style};
  const file=n=>path.join(dir,n);
  for (const [n,s] of Object.entries(files)) fs.writeFileSync(file(n),s);
  fs.writeFileSync(file('unrelated.bib'),'Do not import');
  const page=await browser.newPage({viewport:{width:1300,height:930}});
  const errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  let renders=0;
  page.on('request',request=>{if (request.url().endsWith('/render')) renders++;});
  page.setDefaultTimeout(20000);
  const ready=()=>page.waitForSelector('body[data-state=ready] .page');
  const prepared=()=>page.locator('#citeStatus',{hasText:'Ready to apply'}).waitFor();
  const hit=(offset,name)=>page.locator('.hit[data-offset="'+offset+'"]'+(name?'[data-file="'+name+'"]':'')).click({position:{x:1,y:4}});
  const choose=async key=>page.locator('#citeList input[value="'+key+'"]').check();
  const remove=async key=>page.locator('#citeList input[value="'+key+'"]').uncheck();
  const openEdit=async(name,offset,keys)=>{
    const box=page.locator('.citation[data-file="'+name+'"][data-source="'+offset+'"]').first();
    await box.dblclick();
    await page.waitForSelector('#citeDialog');
    assert.equal(await page.textContent('#citeTitle'),'Edit citation');
    assert.equal(await page.textContent('#citeApply'),'Apply changes');
    assert.deepEqual(await page.locator('#citeList :checked').evaluateAll(items=>items.map(i=>i.value)),keys);
  };
  const insert=async()=>{
    await page.click('#citeApply');
    await page.waitForSelector('#citeDialog',{state:'hidden'});
    await ready();
  };
  const download=async id=>{
    const pending=page.waitForEvent('download');
    await page.click(id);
    return (await pending).path();
  };
  const pdf=async()=>execFileSync('.venv/bin/python',['-c',
    'import sys,pymupdf;print(" ".join(p.get_text() for p in pymupdf.open(sys.argv[1])))',await download('#savePdf')],{encoding:'utf8'});
  const zip=async expected=>{
    const source=await download('#saveTex');
    assert.deepEqual(execFileSync('unzip',['-Z1',source],{encoding:'utf8'}).trim().split('\n').sort(),Object.keys(expected).sort());
    for (const [n,data] of Object.entries(expected))
      assert.equal(execFileSync('unzip',['-p',source,n],{encoding:'utf8'}),data);
  };
  await page.goto('http://127.0.0.1:'+(process.env.INSITUTEX_PORT||8768)+'/');
  await ready();
  const sample=await page.inputValue('#source');
  await hit(sample.indexOf('above'));
  await page.click('#cite');
  await page.setInputFiles('#bibFile',file('refs.bib'));
  await choose('first');
  await page.selectOption('#bibStyle','unsrt');
  await insert();
  assert.equal(await page.textContent('#saveLabel'),'Save ZIP');
  const linked=sample.replace('above','\\cite{first} above').replace('\\end{document}',
    '\n\\bibliographystyle{unsrt}\n\\bibliography{refs}\n\\end{document}');
  assert.equal(await page.inputValue('#source'),linked);
  await zip({'sample.tex':linked,'refs.bib':refs});
  await page.click('#undo');
  await ready();
  assert.equal(await page.inputValue('#source'),sample);
  assert.equal(await page.textContent('#saveLabel'),'Save .tex');

  await page.setInputFiles('#openFile',file('main.tex'));
  await page.waitForSelector('#folderDialog');
  assert.match(await page.textContent('#missingFiles'),/refs\.bib/);
  const chooser=page.waitForEvent('filechooser');
  await page.click('#chooseFolder');
  await (await chooser).setFiles(dir);
  await ready();
  await hit(child.indexOf('here'),'child.tex');
  await page.click('#cite');
  if (process.env.PAGETEX_CITE_SCREENSHOT)
    await page.locator('#citeDialog').screenshot({path:process.env.PAGETEX_CITE_SCREENSHOT});
  await page.fill('#citeSearch','marie');
  assert.equal(await page.locator('#citeList input').count(),1);
  await choose('curie:1903');
  await page.fill('#citeSearch','Final Study');
  await choose('second');
  await insert();
  const edited=child.replace('here','\\cite{curie:1903,second} here');
  assert.equal(await page.inputValue('#source'),edited);
  await zip({...files,'child.tex':edited});
  const output=await pdf();
  for (const year of ['1903','1988','2020']) assert(output.includes(year));
  assert(!output.includes('?'));
  await page.click('#sourceToggle');
  await page.selectOption('#projectFile','refs.bib');
  await page.fill('#source',refs.replace('1988','1999'));
  await page.click('#applySource');
  await ready();
  const revised=await pdf();
  assert(revised.includes('1999') && !revised.includes('1988'));
  await zip({...files,'child.tex':edited,'refs.bib':refs.replace('1988','1999')});
  await page.click('#undo');
  await ready();
  await zip({...files,'child.tex':edited});
  await page.click('#cancel');
  await page.setInputFiles('#openFile',Object.keys(files).map(file));
  await ready();
  await zip(files);
  const at=child.indexOf('\\cite');
  await openEdit('child.tex',at,['first']);
  await choose('second');
  await prepared();
  assert.equal(await page.inputValue('#source'),child);
  await page.click('#citeCancel');
  assert.equal(await page.inputValue('#source'),child);
  await openEdit('child.tex',at,['first']);
  await choose('second');
  await prepared();
  const requests=renders;
  await insert();
  assert.equal(renders,requests,'Apply duplicated a completed render');
  assert.match(await page.innerText('#status'),/Incremental/);
  await zip({...files,'child.tex':child.replace('{first}','{first,second}')});
  await openEdit('child.tex',at,['first','second']);
  await remove('first');
  await prepared();
  await insert();
  assert.match(await page.getAttribute('#status','title'),/refreshed labels/);
  await zip({...files,'child.tex':child.replace('{first}','{second}')});
  const replaced=await pdf();
  assert(replaced.includes('2020') && !replaced.includes('1988'));
  await openEdit('child.tex',at,['second']);
  await remove('second');
  assert.equal(await page.textContent('#citeApply'),'Remove citation');
  await insert();
  assert.match(await page.innerText('#status'),/Incremental/);
  await zip({...files,'child.tex':child.replace(' \\cite{first}','')});
  assert.equal(await page.locator('.citation').count(),0);
  for (let i=0;i<3;i++) {
    await page.click('#undo');
    await ready();
  }
  await zip(files);
  const natbib=main.replace('\\begin{document}','\\usepackage{natbib}\n\\usepackage[colorlinks]{hyperref}\n\\begin{document}')
    .replace('{journal}','{plainnat}');
  fs.writeFileSync(file('main.tex'),natbib);
  await page.setInputFiles('#openFile',Object.keys(files).map(file));
  await ready();
  await hit(child.indexOf('here'),'child.tex');
  await page.click('#cite');
  await page.selectOption('#citeMode','citep');
  await choose('second');
  await insert();
  assert.match(await page.innerText('#status'),/Incremental/);
  assert.equal(await page.inputValue('#source'),child.replace('here','\\citep{second} here'));
  assert(!(await pdf()).includes('?'));
  await page.click('#sourceToggle');
  await page.fill('#source',child.replace('{first}','{missing}'));
  await page.click('#applySource');
  await ready();
  assert.match(await page.getAttribute('#status','title'),/missing/);
  await openEdit('child.tex',at,['missing']);
  assert.match(await page.innerText('#citeList'),/Not found/);
  await page.click('#citeCancel');
  await page.click('#undo');
  await ready();
  assert.doesNotMatch(await page.innerText('#status'),/warning/);
  await page.click('#cancel');
  const repeated='First \\citet{first}. Next \\citep*[see][p.~5]{first, second}. Last \\citet{first}.\r\n';
  const many=Array.from({length:105},(_,i)=>'@book{unused'+i+', title={Extra '+i+'}}\n').join('')+refs;
  fs.writeFileSync(file('refs.bib'),many);
  fs.writeFileSync(file('child.tex'),repeated);
  await page.setInputFiles('#openFile',Object.keys(files).map(file));
  await ready();
  await openEdit('child.tex',repeated.lastIndexOf('\\citet'),['first']);
  await page.fill('#citeSearch','Final Study');
  await choose('second');
  await page.fill('#citeSearch','');
  assert.equal(await page.locator('#citeList :checked').count(),2);
  await insert();
  const last=repeated.replace('Last \\citet{first}','Last \\citet{first,second}');
  // plainnat comes from TeX Live. journal.bst is no longer linked.
  const natFiles={'main.tex':natbib,'child.tex':last,'refs.bib':many,'second.bib':second};
  await zip(natFiles);
  await openEdit('child.tex',last.indexOf('\\citep'),['first','second']);
  if (process.env.PAGETEX_EDIT_SCREENSHOT)
    await page.locator('#citeDialog').screenshot({path:process.env.PAGETEX_EDIT_SCREENSHOT});
  await remove('first');
  await page.fill('#citeSearch','marie');
  await choose('curie:1903');
  await insert();
  await zip({...natFiles,'child.tex':last.replace('first, second','second, curie:1903')});
  const manual='\\documentclass{article}\n\\begin{document}\nText~\\cite{a}. More \\cite{a}.\n'+
    '\\begin{thebibliography}{9}\n\\bibitem{a} Alpha\n\\bibitem{b} Beta\n\\end{thebibliography}\n\\end{document}\n';
  fs.writeFileSync(file('manual.tex'),manual);
  await page.setInputFiles('#openFile',file('manual.tex'));
  await ready();
  await openEdit('manual.tex',manual.indexOf('\\cite'),['a']);
  // A second selection while an earlier render is in flight must win.
  const pending=page.waitForRequest(r=>r.url().endsWith('/render'));
  await choose('b');
  await pending;
  await remove('b');
  await remove('a');
  await insert();
  assert.match(await page.innerText('#status'),/Incremental/);
  assert.equal(await page.textContent('#saveLabel'),'Save .tex');
  assert.equal(fs.readFileSync(await download('#saveTex'),'utf8'),manual.replace('~\\cite{a}',''));
  await page.click('#undo');
  await ready();
  assert.equal(await page.inputValue('#source'),manual);
  assert.deepEqual(errors,[]);
  console.log('PASS insertion, double-click editing, add/remove, cancel, notes, repeated keys, manual lists, undo, ZIP and PDF');
}
(async()=>{
  const browser=await chromium.launch({channel:'chrome',chromiumSandbox:true});
  const dir=fs.mkdtempSync(path.join(os.tmpdir(),'pagetex-bib-'));
  try {await exercise(browser,dir);} finally {await browser.close();fs.rmSync(dir,{recursive:true,force:true});}
})().catch(e=>{console.error(e);process.exitCode=1});
