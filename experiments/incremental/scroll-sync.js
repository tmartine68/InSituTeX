'use strict';

// The scroll map is for navigation only. Never use interpolation to place
// the caret, create an editable range or change a document revision.
function createScrollLink() {
  const enabled=$('linkScroll'), measure=$('sourceMeasure');
  const dialogs=Array.from(document.querySelectorAll('dialog'));
  let layout, width, rows, files, measured, frame=0;
  const tops=new Map();

  // Reuse the current page geometry until a render or a zoom changes it.
  // Keep one representative glyph per typeset line, plus object locations
  // on pages with little or no directly editable text.
  function indexPages() {
    if (layout===pageLayout && width===pages.offsetWidth) return;
    layout=pageLayout;
    width=pages.offsetWidth;
    files=new Map();
    rows=[];
    measured=null;
    const origin=canvas.getBoundingClientRect().top-canvas.scrollTop;
    layout.data.pages.forEach((p,i)=>{
      const rect=pages.children[i].getBoundingClientRect();
      const lines=new Map();
      for (const items of [p.hits,p.equations,p.captions,p.cells,p.citations,p.figures,p.comments]) {
        for (const item of items??[]) {
          const name=(items===p.hits?item[5]:item[6])??doc.name;
          const mid=(item[2]+item[4])/2;
          const key=name+'\n'+Math.round(mid/4);
          if (!lines.has(key))
            lines.set(key,{name,offset:item[0],pageY:rect.top-origin+mid*rect.height/p.height});
        }
      }
      for (const row of lines.values()) {
        rows.push(row);
        if (!files.has(row.name)) files.set(row.name,[]);
        files.get(row.name).push(row);
      }
    });
    rows.sort((a,b)=>a.pageY-b.pageY);
    for (const entries of files.values()) entries.sort((a,b)=>a.offset-b.offset);
  }

  // A single intact text node at the textarea's width accounts for soft
  // wraps, tabs and Unicode. The offsets on the page include the CR in CRLF.
  function indexSource(name) {
    const entries=files.get(name);
    if (!entries || (measured?.name===name && measured.width===input.clientWidth)) return entries;
    const source=doc.project?.files[name]??doc.source;
    const text=input.value;
    measure.textContent=text+'\u200b';
    const node=measure.firstChild, range=document.createRange();
    const top=measure.getBoundingClientRect().top;
    let cr=source.indexOf('\r\n'), skipped=0;
    for (const row of entries) {
      while (cr>=0 && cr<row.offset) {
        skipped++;
        cr=source.indexOf('\r\n',cr+2);
      }
      const at=row.offset-skipped;
      range.setStart(node,at);
      range.setEnd(node,at+1);
      const r=range.getBoundingClientRect();
      row.sourceY=r.top-top+r.height/2;
    }
    measured={name,width:input.clientWidth};
    return entries;
  }

  // On crossing an input boundary, show the other file without relocating
  // an existing page caret or giving keystrokes a new editing destination.
  let browsing=null;
  function showFile(name) {
    if (name===(browsing?.name??doc.name)) return;
    if (name===doc.name) return restore();
    if (!browsing) {
      browsing={start:input.selectionStart,end:input.selectionEnd,
                direction:input.selectionDirection,top:input.scrollTop};
      input.readOnly=true;
    }
    browsing.name=name;
    input.value=doc.project.files[name];
    $('projectFile').value=name;
  }
  function restore() {
    if (!browsing) return;
    const {start,end,direction,top}=browsing;
    browsing=null;
    input.readOnly=false;
    input.value=doc.source;
    input.setSelectionRange(start,end,direction);
    input.scrollTop=top;
    $('projectFile').value=doc.name;
    remember(input);
  }
  function editVisibleFile() {
    if (!browsing) return;
    const {name}=browsing, top=input.scrollTop;
    restore();
    activateFile(name);
    input.scrollTop=top;
    remember(input);
  }
  input.addEventListener('pointerdown',e=>{
    if (e.button===0 && e.offsetX<input.clientWidth) editVisibleFile();
  });
  input.addEventListener('focus',editVisibleFile);

  // Use the central reading position, biased towards the first and last
  // lines at the ends. Never interpolate across files or reordered floats.
  function follow(from) {
    if (!enabled.checked || $('sourcePanel').hidden || !pageLayout ||
        rendered!==revision || draft() || drag || sourcePointer!==null || dialogs.some(d=>d.open)) return;
    indexPages();
    const forward=from===input, to=forward?canvas:input;
    const points=forward?indexSource(browsing?.name??doc.name):rows;
    if (!points?.length) return;
    const key=forward?'sourceY':'pageY', other=forward?'pageY':'sourceY';
    const half=from.clientHeight/2, top=from.scrollTop;
    const remaining=from.scrollHeight-from.clientHeight-top;
    const y=top+half+Math.max(0,half-remaining)-Math.max(0,half-top);
    let lo=0, hi=points.length;
    while (lo<hi) {
      const mid=(lo+hi)>>>1;
      if (points[mid][key]<y) lo=mid+1;
      else hi=mid;
    }
    const a=points[Math.max(0,lo-1)], b=points[Math.min(lo,points.length-1)];
    const near=y-a[key]<=b[key]-y?a:b;
    if (!forward) {
      showFile(near.name);
      indexSource(near.name);
    }
    let target=near[other];
    if (a.name===b.name && a[key]<b[key] && a[other]<=b[other] && b[other]-a[other]<to.clientHeight) {
      target=a[other]+(y-a[key])*(b[other]-a[other])/(b[key]-a[key]);
    }
    to.scrollTop=target-to.clientHeight/2;
    if (to===input) sourceMirror.scrollTop=input.scrollTop;
    remember(to);
  }

  // Reflow can move the line being read several pages. Follow a visible
  // caret or a line near the middle, even when it belongs to another file.
  function readingPosition() {
    if (!pageLayout) return;
    const rect=canvas.getBoundingClientRect();
    const caret=pages.querySelector('.caret')?.getBoundingClientRect();
    if (caret && caret.top>=rect.top && caret.bottom<=rect.bottom)
      return {caret:true,y:caret.top-rect.top};
    indexPages();
    const center=canvas.scrollTop+canvas.clientHeight/2;
    let near;
    for (const row of rows)
      if (!near || Math.abs(row.pageY-center)<Math.abs(near.pageY-center)) near=row;
    if (near) return {...near,y:near.pageY-canvas.scrollTop};
  }
  function restorePosition(point) {
    if (!point) return;
    const top=canvas.getBoundingClientRect().top;
    if (point.caret) {
      const caret=pages.querySelector('.caret');
      if (caret) canvas.scrollTop+=caret.getBoundingClientRect().top-top-point.y;
    } else {
      const g=filePositions.get(point.name)?.get(point.offset);
      if (!g) return;
      const rect=g.page.getBoundingClientRect();
      canvas.scrollTop+=rect.top-top+(g.y+g.bottom)*rect.height/(2*g.p.height)-point.y;
    }
    remember(canvas);
  }

  // Scroll events arrive asynchronously, including those from our own
  // caret, selection and zoom operations. Remember the actual clamped
  // position so that a genuine immediate reversal is still accepted.
  function remember(el) {
    if (frame) cancelAnimationFrame(frame);
    frame=0;
    if (el) tops.set(el,el.scrollTop);
    else {
      tops.set(canvas,canvas.scrollTop);
      tops.set(input,input.scrollTop);
    }
  }
  for (const el of [canvas,input]) el.addEventListener('scroll',()=>{
    if (tops.get(el)===el.scrollTop) return;
    remember(el);
    if (enabled.checked && !$('sourcePanel').hidden) {
      frame=requestAnimationFrame(()=>{frame=0;follow(el);});
    }
  });
  enabled.onchange=()=>remember();
  function reset() {
    layout=rows=files=measured=null;
    if (measure.firstChild) measure.replaceChildren();
    if (!$('sourcePanel').hidden) remember();
  }
  return {remember,restore,reset,readingPosition,restorePosition,get file(){return browsing?.name??doc.name;}};
}
