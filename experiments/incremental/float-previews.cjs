// Run against an isolated live.py with INSITUTEX_PORT set.
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const port=Number(process.env.INSITUTEX_PORT);
assert(Number.isInteger(port) && port>0 && port<65536 && ![8768,8769].includes(port));

async function exercise(page) {
  page.setDefaultTimeout(30000);
  const errors=[];
  let requests=0;
  page.on('pageerror',e=>errors.push(e.message));
  page.on('request',()=>requests++);
  const ready=()=>page.waitForFunction(()=>document.body.dataset.state==='ready' && revision===rendered);
  const card=page.locator('#referencePreview');
  const hide=async()=>{
    await page.mouse.move(2,2);
    await card.waitFor({state:'hidden'});
  };
  const open=async files=>{
    const before=await page.evaluate(()=>revision);
    await page.setInputFiles('#openFile',Object.entries(files).map(([name,data])=>({
      name,mimeType:name.endsWith('.png')?'image/png':'text/plain',buffer:Buffer.from(data)
    })));
    await page.waitForFunction(n=>revision>n,before);
    await ready();
  };
  const state=()=>page.evaluate(()=>[doc.name,doc.cursor,selection,revision,doc.source,doc.project?.files]);
  const hit=offset=>page.locator('.page').first().locator('.hit[data-offset="'+offset+'"]');
  const ref=offset=>page.locator('.reference[data-source="'+offset+'"]');
  const check=async (target,kind,number,shot)=>{
    await hide();
    await target.scrollIntoViewIfNeeded();
    const before=await state(),count=requests;
    await target.hover();
    await card.waitFor({state:'visible',timeout:3500});
    assert.deepEqual(await state(),before);
    assert.equal(requests,count,'hover must use already rendered pages');
    const title=await card.locator('h3').textContent();
    assert(title.startsWith(kind) && title.includes('Page '+number),title);
    // Compare the interior of the actual figure or grid with the popup.
    // Use the independent object geometry so a caption-only crop fails.
    const preview=card.locator('canvas');
    assert.equal(await preview.count(),1);
    const match=await preview.evaluate((canvas,{kind,number})=>{
      const image=pageLayout.images[number-1],page=pageLayout.data.pages[number-1];
      const boxes=kind==='Figure'?page.figures:page.cells;
      if (!boxes.length) return false;
      const sx=image.naturalWidth/page.width,sy=image.naturalHeight/page.height;
      const x=Math.ceil(Math.min(...boxes.map(b=>b[1]))*sx)+2;
      const y=Math.ceil(Math.min(...boxes.map(b=>b[2]))*sy)+2;
      const w=Math.floor(Math.max(...boxes.map(b=>b[3]))*sx)-x-2;
      const h=Math.floor(Math.max(...boxes.map(b=>b[4]))*sy)-y-2;
      if (w<50 || h<26 || canvas.height>image.naturalHeight/2) return false;
      const copy=document.createElement('canvas');
      copy.width=w;
      copy.height=h;
      const ctx=copy.getContext('2d');
      ctx.drawImage(image,-x,-y);
      const expected=ctx.getImageData(0,0,w,h).data;
      const actual=canvas.getContext('2d').getImageData(0,0,canvas.width,canvas.height).data;
      // Locate a distinctive inked pixel first, then verify every row.
      const ink=expected.findIndex((r,i)=>i%4===0 && (kind==='Figure'?
        r>200 && expected[i+1]<80 && expected[i+2]<80:r<80));
      if (ink<0) return false;
      const anchor=Math.floor(ink/(4*w))*canvas.width*4+ink%(4*w);
      for (let j=0;j<=canvas.height-h;j++) {
        candidate: for (let i=0;i<=canvas.width-w;i++) {
          const start=(j*canvas.width+i)*4;
          if (actual[start+anchor]!==expected[ink] || actual[start+anchor+1]!==expected[ink+1]) continue;
          for (let r=0;r<h;r++) {
            const at=start+r*canvas.width*4;
            for (let k=0;k<w*4;k++) if (actual[at+k]!==expected[r*w*4+k]) continue candidate;
          }
          return true;
        }
      }
      return false;
    },{kind,number});
    assert(match,'missing or incorrect rendered '+kind+' on page '+number);
    if (shot && process.env.HOVER_SCREEN)
      await page.screenshot({path:process.env.HOVER_SCREEN+'-'+shot+'.png'});
    return preview.evaluate(c=>c.toDataURL());
  };

  await page.goto('http://127.0.0.1:'+port+'/');
  await ready();
  const image=Buffer.from(await page.evaluate(()=>{
    const c=document.createElement('canvas');
    c.width=120;
    c.height=70;
    const ctx=c.getContext('2d');
    ctx.fillStyle='red';
    ctx.fillRect(0,0,120,70);
    ctx.fillStyle='navy';
    ctx.fillRect(10,15,45,35);
    return c.toDataURL().split(',')[1];
  }),'base64');
  const main=String.raw`\documentclass{article}
\usepackage{graphicx,hyperref}
\begin{document}
\section{Context}\label{intro}
\input{story}
\clearpage
\begin{figure}[!ht]
\centering
\includegraphics[width=100bp]{plot.png}
\caption{Measured signal.}\label{plot}
\end{figure}
\clearpage
\input{data}
\end{document}`;
  const story='% 🧪 Test UTF-16 offsets.\r\n'+String.raw`Compare Figure~\ref{plot} with Table~\ref{grid}.
See Section~\ref{intro}.`;
  const table=String.raw`\begin{table}[!ht]
\centering
\caption{Sample values.}\label{grid}
\begin{tabular}{|l|r|}
\hline
Sample & Value \\ \hline
Alpha & 42 \\ \hline
Beta & 17 \\ \hline
\end{tabular}
\end{table}`;
  await open({'main.tex':main,'story.tex':story,'data.tex':table,'plot.png':image});
  assert.equal(await page.locator('.page').count(),3);
  assert.equal(await page.locator('.reference').count(),2,'expected only the figure and table references');
  const figureWord=hit(story.indexOf('Figure')+2),tableWord=hit(story.indexOf('Table')+2);
  const figureNumber=ref(story.indexOf('\\ref{plot}')),tableNumber=ref(story.indexOf('\\ref{grid}'));
  await hit(story.indexOf('Compare')).click({position:{x:1,y:4}});
  await page.keyboard.press('Shift+ArrowRight');
  assert(await page.evaluate(()=>!!selection));
  const figurePreview=await check(figureNumber,'Figure',2,'figure');
  assert(figurePreview===await check(figureWord,'Figure',2));
  // Some printed words have no editable glyph underneath. The read-only
  // extension of the number should still respond in the same place.
  await hide();
  const wordBox=await figureWord.boundingBox();
  await figureWord.evaluate(el=>el.style.pointerEvents='none');
  await page.mouse.move(wordBox.x+wordBox.width/2,wordBox.y+wordBox.height/2);
  await card.waitFor({state:'visible',timeout:3500});
  assert(figurePreview===await card.locator('canvas').evaluate(c=>c.toDataURL()));
  await figureWord.evaluate(el=>el.style.removeProperty('pointer-events'));
  const tablePreview=await check(tableNumber,'Table',3,'table');
  assert(tablePreview===await check(tableWord,'Table',3));
  console.log('PASS figure and table words and numbers, distant page pixels, selection preserved, no requests');

  await tableWord.click({position:{x:1,y:4}});
  await card.waitFor({state:'hidden'});
  await page.keyboard.type('X');
  await ready();
  assert.equal(await page.evaluate(()=>doc.project.files['story.tex']),story.replace('Table','TaXble'));
  await page.click('#undo');
  await ready();
  assert.equal(await page.evaluate(()=>doc.project.files['story.tex']),story);
  assert(tablePreview===await check(tableWord,'Table',3));
  await page.locator('.caption[data-kind="table"]').first().dblclick();
  await card.waitFor({state:'hidden'});
  await page.waitForSelector('#captionDialog');
  assert.equal(await page.inputValue('#captionKey'),'grid');
  await page.fill('#captionInput','Revised sample values.');
  await page.click('#captionApply');
  await page.waitForSelector('#captionDialog',{state:'hidden'});
  await ready();
  assert.equal(await page.evaluate(()=>doc.project.files['data.tex']),table.replace('Sample values.','Revised sample values.'));
  await check(tableNumber,'Table',3);
  await page.click('#undo');
  await ready();
  assert.equal(await page.evaluate(()=>doc.project.files['data.tex']),table);
  assert(tablePreview===await check(tableNumber,'Table',3));
  console.log('PASS direct word editing, caption editing and exact undo');

  const standalone=String.raw`\documentclass{article}
\begin{document}
Read Table~\ref{grid} for the values.
\clearpage
${table}
\end{document}`;
  await open({'single.tex':standalone});
  assert.equal(await page.textContent('#saveLabel'),'Save .tex');
  const number=ref(standalone.indexOf('\\ref{grid}'));
  const original=await check(number,'Table',2);
  assert(original===await check(hit(standalone.indexOf('Table')+1),'Table',2));
  await page.click('#sourceToggle');
  await page.fill('#source',standalone.replace('42','900'));
  await number.hover();
  await page.waitForTimeout(450);
  assert(await card.isHidden(),'draft exposed an obsolete preview');
  await page.click('#applySource');
  await ready();
  assert(original!==await check(number,'Table',2));
  assert.deepEqual(errors,[]);
  console.log('PASS standalone table, hidden during source draft and refreshed after apply');
}

(async()=>{
  const browser=await chromium.launch({channel:'chrome',chromiumSandbox:true});
  try {
    await exercise(await browser.newPage({viewport:{width:1190,height:840}}));
  } finally {await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
