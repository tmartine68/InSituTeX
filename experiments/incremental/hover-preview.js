'use strict';

// Only inspect the last verified typesetting. Neither hovering nor reading
// the card should activate another source file, move the caret or run TeX.
window.referencePreview=(()=>{
  const card=document.createElement('div');
  card.id='referencePreview';
  card.hidden=true;
  card.setAttribute('role','tooltip');
  document.body.append(card);
  let target,anchor,openTimer,closeTimer;

  // The generated number has its own target. Associate the preceding
  // literal word with it without putting anything over the editable text.
  function linkWord(page,el,p,x,y,right,bottom) {
    const {file,source,kind}=el.dataset;
    if (kind!=='figure' && kind!=='table') return;
    const text=doc.project?doc.project.files[file]:doc.source;
    if (typeof text!=='string') return;
    const prefix=text.slice(Math.max(0,+source-64),+source);
    const word=/\b((?:fig(?:ure)?s?|tab(?:le)?s?)\.?)(?:[\s~]|\\[, ])+$/i.exec(prefix);
    if (!word || word[1][0].toLowerCase()!==kind[0]) return;
    const first=+source-word[0].length;
    const links=page.referenceWords??=new Map();
    for (let i=first;i<+source;i++) links.set(file+':'+i,el);
    // A printed word can be missing from the editable glyphs. Extend
    // the hit area *under* those glyphs only if the printed line also
    // has this word immediately before the verified number.
    for (const [line,top,base,edges] of p.search??[]) {
      if ((y+bottom)/2<top || (y+bottom)/2>base) continue;
      const index=edges.findIndex((v,i)=>i%2===0 && Math.abs(v-x)<.1);
      if (index<0) continue;
      const before=Array.from(line).slice(0,index/2).join('').trimEnd();
      const end=Array.from(before).length;
      if (!before.endsWith(word[1]) || x-edges[2*end-1]>bottom-y) continue;
      const left=edges[2*(end-word[1].length)];
      el.style.setProperty('--word-width',100*(x-left)/(right-x)+'%');
      break;
    }
  }
  function referenceAt(el) {
    if (el?.matches?.('.citation,.reference')) return el;
    if (el?.matches?.('.hit')) {
      const links=el.parentElement?.referenceWords;
      if (links) return links.get(el.dataset.file+':'+el.dataset.offset);
    }
  }

  function dismiss() {
    if (!target) return;
    clearTimeout(openTimer);
    clearTimeout(closeTimer);
    target?.removeAttribute('aria-describedby');
    target=anchor=null;
    card.hidden=true;
    card.replaceChildren();
  }

  function citedEntries(el) {
    const {source,end,file}=el.dataset;
    const text=doc.project?doc.project.files[file]:doc.source;
    const parts=text && citationParts(text.slice(+source,+end));
    if (!parts) return [];
    const entries=new Map([...new Set(parts.keys)].map(key=>[key,[]]));
    pageLayout.data.pages.forEach((page,i)=>{
      for (const [key,...box] of page.bibliography??[]) entries.get(key)?.push([i,...box]);
    });
    return [...entries.values()];
  }

  function preview() {
    if (!target?.isConnected || drag || draft() || revision!==rendered ||
        document.body.dataset.state!=='ready' || document.querySelector('dialog[open]'))
      return dismiss();
    const kind=target.dataset.kind;
    const entries=kind?[target.previewRegions]:citedEntries(target);
    if (!entries.some(entry=>entry?.length)) return dismiss();
    const heading=document.createElement('h3'), location=document.createElement('small');
    card.dataset.kind=kind??'citation';
    heading.textContent=kind?kind[0].toUpperCase()+kind.slice(1):
      entries.length===1?'Reference':'References ('+entries.length+')';
    heading.append(location);
    card.replaceChildren(heading);
    const numbers=new Set();
    for (const regions of entries) {
      // Each key has its own crop. A range such as [1,3] must never
      // include the bibliography entry between the requested references.
      const entry=document.createElement('div');
      entry.className='entry';
      if (regions.length) {
        // An entry can continue at the top of the next column, even on
        // the same page. Joining those rectangles would capture its neighbors.
        for (const box of regions) {
          entry.append(pageCrop(pageLayout,box[0],[box],kind?3:1));
          numbers.add(box[0]+1);
        }
      } else {
        const message=document.createElement('small');
        message.textContent='No typeset entry available for this reference.';
        entry.append(message);
      }
      card.append(entry);
    }
    const ordered=[...numbers].sort((a,b)=>a-b);
    location.textContent=ordered.length===1?'Page '+ordered[0]:
      ordered.length<=4?'Pages '+ordered.join(', '):ordered.length+' pages';
    const box=anchor.getBoundingClientRect(), gap=8, edge=12;
    const below=innerHeight-box.bottom-gap-edge, above=box.top-gap-edge;
    const fraction=kind==='figure' || kind==='table' ? .67 : .55;
    const limit=Math.min(innerHeight*fraction,Math.max(above,below));
    card.style.maxHeight=limit+'px';
    // Fit the entire illustration where possible. Long tables scroll
    // inside the card so their text can retain its normal size.
    if (kind==='figure') card.querySelector('canvas').style.maxHeight=Math.max(200,limit-64)+'px';
    card.hidden=false;
    card.scrollTop=0;
    const left=(box.left+box.right-card.offsetWidth)/2;
    card.style.left=Math.max(edge,Math.min(left,innerWidth-card.offsetWidth-edge))+'px';
    card.style.top=(card.offsetHeight<=below || below>=above?
      box.bottom+gap:box.top-gap-card.offsetHeight)+'px';
    target.setAttribute('aria-describedby',card.id);
  }

  // Delegation also covers targets installed by an incremental redraw.
  pages.addEventListener('pointerover',event=>{
    const el=referenceAt(event.target);
    if (!el || event.buttons || event.pointerType==='touch') return;
    clearTimeout(closeTimer);
    if (target===el) { anchor=event.target; return; }
    dismiss();
    target=el;
    anchor=event.target;
    openTimer=setTimeout(preview,275);
  });
  function leave() {
    if (card.hidden) return dismiss();
    // Give the pointer time to cross the gap to a scrollable group.
    clearTimeout(closeTimer);
    closeTimer=setTimeout(dismiss,180);
  }
  pages.addEventListener('pointerout',event=>{
    if (target && event.target===anchor && referenceAt(event.relatedTarget)!==target) leave();
  });
  card.addEventListener('pointerenter',()=>clearTimeout(closeTimer));
  card.addEventListener('pointerleave',leave);
  document.addEventListener('pointerdown',event=>{
    if (target && !card.contains(event.target)) dismiss();
  },true);
  document.addEventListener('keydown',event=>{
    if (!target) return;
    if (event.key==='Escape' && !card.hidden) {
      event.preventDefault();
      event.stopPropagation();
    }
    dismiss();
  },true);
  canvas.addEventListener('scroll',()=>{
    // The last scroll event can arrive after the pointer has already
    // landed on the new number. Keep that pending hover if it still fits.
    if (card.hidden && anchor?.matches(':hover')) return;
    dismiss();
  });
  input.addEventListener('input',dismiss);
  window.addEventListener('blur',dismiss);
  window.addEventListener('resize',dismiss);
  return {dismiss,linkWord};
})();
