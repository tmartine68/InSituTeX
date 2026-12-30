'use strict';
const $ = id => document.getElementById(id);
const canvas = $('canvas'), pages = $('pages'), input = $('source');
const undoStack = [], redoStack = [];
let doc = {source:'', name:'sample.tex', cursor:null}, sample, saved='';
let revision = 0, rendered = -1, inFlight = false, exporting = false;
let positions = new Map(), filePositions = new Map(), ends = new Map(), timer, typingTimer;
let typingDue=0;
// Each verified glyph contributes two edges. A shared edge is only one stop.
let lines=[], stops=[], byOffset=new Map(), preferredX=null;
const pendingKeys=[];
const hint = $('hint').textContent;
const scrollLink=createScrollLink();
const literalNotice='Inserted as text and escaped in the LaTeX source. Use Equation for math.';
const missingText='The page typing tools did not load. Save your work and reopen In Situ TeX.';
// Standalone objects like tables and comments need the project mapping pass.
// Keep the save format and the undo history as a single .tex file.
function usesProjectEngine(source=doc.source,project=doc.project) {
  return !!project || /\\begin\s*\{(?:thebibliography|tabular\*?)\}/.test(source) ||
    (source.includes('\\label') && /\\(?:eqref|(?:auto|[cC])?ref\*?)\s*\{/.test(source) &&
     /\\begin\{(?:equation|align|alignat|flalign|gather|multline)\*?\}/.test(source)) ||
    (source.includes('achemso') && /\\begin\{(?:acknowledgement|suppinfo)\}/.test(source)) ||
    ((source.includes('\\todo') || source.includes('todonotes')) &&
     /\\todo(?![a-zA-Z@])|\\(?:usepackage|RequirePackage)\s*(?:\[[^\]]*\]\s*)?\{[^{}]*\btodonotes\b/.test(citationCode(source))) ||
    (source.includes('\\caption') && /\\begin\s*\{(?:figure|table)\*?\}/.test(source)) ||
    (typeof pageText!=='undefined' && pageText.needsMapping(source));
}
function pageHint() {
  return usesProjectEngine()?'Double-click a comment, figure, cell, caption, citation or equation to edit it.':hint;
}
function notice(text, permanent=false) {
  clearTimeout(timer);
  $('notice').classList.toggle('transient',!permanent);
  $('notice').hidden = !text;
  $('notice').textContent = text;
  if (!permanent) timer = setTimeout(() => $('notice').hidden=true, 3400);
}
// A development server can serve fresh HTML while its older Python
// process still lacks the route for a newly added editor script.
function requestComment(target) {
  if (typeof openComment!=='function')
    return notice('The comment editor did not load. Save your work, then reopen In Situ TeX or restart the local server and reload this page.',true);
  openComment(target);
}
$('insertComment').onclick=()=>requestComment();
function draft() { return !input.readOnly && !$('sourcePanel').hidden && input.value !== doc.source.replace(/\r\n?/g,'\n'); }
function controls() {
  $('undo').disabled = !undoStack.length || draft();
  $('redo').disabled = !redoStack.length || draft();
  $('savePdf').disabled = exporting || revision!==rendered || draft();
  const main=doc.project?.files[doc.project.root]??doc.source;
  $('spacing').value=typeof documentSpacing==='undefined'?'original':documentSpacing.inspect(main).value;
  $('spacing').disabled = !doc.source || exporting || draft() || document.body.dataset.state==='busy';
  $('saveTex').disabled = (!sample && !revision) || draft();
  $('reset').disabled = !sample;
  if (window.localProject) {
    $('reset').disabled=$('openTex').disabled=true;
    window.localProject.observe();
  }
  const project=doc.project;
  $('filename').textContent=(project?.root??doc.name)+(saved===(project?.files??doc.source)?'':' •');
  $('saveLabel').textContent=project?'Save ZIP':'Save .tex';
  $('engineName').textContent=(usesProjectEngine()?'XeLaTeX':'TeXpresso')+' · Local · Trusted files only';
  const picker=$('projectFile');
  picker.hidden=!project;
  if (project) {
    const names=Object.keys(project.files).filter(n=>/\.(tex|bib)$/.test(n));
    if (names.join()!==Array.from(picker.options,o=>o.value).join())
      picker.replaceChildren(...names.map(name=>new Option(name,name)));
    picker.value=scrollLink.file;
    picker.disabled=draft() || document.body.dataset.state==='busy';
  }
  window.pageTeXDesktop?.update();
}
function status(state,text) {
  window.referencePreview?.dismiss();
  if (state==='busy') window.documentFind?.dismiss();
  if (document.body.dataset.state!==state) document.body.dataset.state=state;
  $('status').title='';
  $('status').textContent=text;
  controls();
}
function edit(next, stack=undoStack, prepared, reflow) {
  clearFeedback();
  clearSelection();
  stack.push(doc);
  if (stack.length>300) stack.shift();
  preferredX=null;
  doc=next;
  revision++;
  input.value=doc.source;
  // Keep the short explanation readable while the rest of a word is typed.
  if ($('notice').textContent!==literalNotice) notice('');
  status('busy','Typesetting…');
  // Start the first project edit immediately. Coalesce typing that
  // outruns rendering and bypass this timer for explicit navigation.
  const typing=usesProjectEngine() && doc.cursor && !doc.cursor.awaitingLayout &&
    stack===undoStack && !prepared && !reflow;
  const pause=typingTimer || inFlight || pendingKeys.length ? 120 : 0;
  typingDue=typing ? performance.now()+pause : 0;
  if (!inFlight) scheduleRender(prepared,reflow);
}
function scheduleRender(prepared,reflow) {
  clearTimeout(typingTimer);
  const wait=typingDue-performance.now();
  if (wait>0 && !(pendingKeys.length && needsLayout(pendingKeys[0][0])))
    typingTimer=setTimeout(()=>render(),wait);
  else render(prepared,reflow);
}
function change(source,cursor=null,name=doc.name,prepared,project=doc.project,reflow) {
  if (!cursor) pendingKeys.length=0;
  if (source===doc.source && name===doc.name && project===doc.project) return;
  if (project && project.files[name]!==source) project={...project,files:{...project.files,[name]:source}};
  redoStack.length=0;
  edit({source,cursor,name,project},undoStack,prepared,reflow);
}
function undo() { pendingKeys.length=0; if (!draft() && undoStack.length) edit(undoStack.pop(),redoStack); }
function redo() { pendingKeys.length=0; if (!draft() && redoStack.length) edit(redoStack.pop()); }
$('undo').onclick=undo;
$('redo').onclick=redo;
$('spacing').onchange=()=>{
  if ($('spacing').disabled || draft() || inFlight) return controls();
  try {
    if (typeof documentSpacing==='undefined')
      throw Error('The spacing editor did not load. Save your work and reopen In Situ TeX.');
    const root=doc.project?.root??doc.name;
    const files=doc.project?.files??{[root]:doc.source};
    const patch=documentSpacing.change(files,root,$('spacing').value);
    if (!patch) return controls();
    const project=doc.project && {...doc.project,files:{...files,[root]:patch.source}};
    // Keep the active chapter and translate only positions in the edited file.
    const map=doc.name===root?patch.map:offset=>offset;
    // Keystrokes during reflow must wait for fresh glyph boundaries.
    const cursor=doc.cursor && {offset:map(doc.cursor.offset),paragraph:doc.cursor.paragraph,awaitingLayout:true};
    if (cursor?.paragraph!=null) cursor.paragraph=map(cursor.paragraph);
    const range=selection?.safe && {a:map(selection.a),b:map(selection.b),from:map(selection.from)};
    if ($('sourcePanel').hidden) focusPage();
    change(project?.files[doc.name]??patch.source,cursor,doc.name,undefined,project,
           {file:doc.name,range,root,map:patch.map});
  } catch (error) {
    controls();
    notice(error.message,true);
  }
};
function post(url,source,revision,previous,project=doc.project) {
  if (window.localProject)
    return window.localProject.post(url,source,revision,previous,project,doc.name);
  if (!project && usesProjectEngine(source,project))
    project={root:doc.name,files:{[doc.name]:source}};
  // unpack() takes the active file from source. Avoid sending a large
  // database twice when its raw text is visible in the source panel.
  if (project && doc.name.endsWith('.bib'))
    project={...project,files:{...project.files,[doc.name]:''}};
  return fetch(url,{method:'POST',headers:{'Content-Type':'application/json'},
                    body:JSON.stringify({source,revision,project:project?
                      {...project,active:doc.name,previous,shiftMaps:url==='/render'}:null})});
}
function expandShift(p,old) {
  const {file,delta,base}=p.shift;
  if (!base || old?.mapping!==base || old.pixels!==p.pixels || !Array.isArray(old.hits) ||
      !Number.isSafeInteger(delta) || !delta || !file || p.hits || p.search)
    throw Error('The previous page map is unavailable. Apply the source again.');
  p.search=old.search;
  p.hits=old.hits.map(hit=>{
    if (hit[5]!==file || hit[0]+delta<0 || (hit.length!==7 && hit.length!==8))
      throw Error('Mismatched character positions. Apply the source again.');
    const next=hit.slice();
    next[0]+=delta;
    if (next.length===8) next[7]+=delta;
    return next;
  });
}
async function typeset(source,r,project=doc.project) {
  const current=r===revision;
  const base=usesProjectEngine(source,project) && pageLayout;
  const previous=base ? base.data.pages.map(({pixels,mapping})=>({pixels,mapping})) : undefined;
  const data=await (await post('/render',source,r,previous,project)).json();
  if (current && r!==revision) throw Error('Superseded page');
  if (data.error) throw Error(data.error);
  const hash=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',new TextEncoder().encode(source))),
                        b=>b.toString(16).padStart(2,'0')).join('');
  if (data.revision!==r || data.hash!==hash) throw Error('Unverified page. Apply the source again.');
  const images=await Promise.all(data.pages.map(async (p,i)=>{
    const old=base?.data?.pages[i];
    if (p.shift) expandShift(p,old);
    if (!p.hits) {
      if (!old?.mapping || p.mapping!==old.mapping) throw Error('Missing page map. Apply the source again.');
      p.hits=old.hits;
      p.search=old.search;
      p.equations=old.equations;
      p.references=old.references;
      p.citations=old.citations;
      p.bibliography=old.bibliography;
      p.captions=old.captions;
      p.cells=old.cells;
      p.figures=old.figures;
      p.comments=old.comments;
    }
    if (!p.image) {
      if (!old?.pixels || p.pixels!==old.pixels) throw Error('Missing page image. Apply the source again.');
      return base.images[i];
    }
    const img=new Image();
    img.src=p.image;
    img.alt='Typeset page '+(i+1);
    await img.decode();
    return img;
  }));
  return {data,images};
}
async function render(prepared,reflow) {
  clearTimeout(typingTimer);
  typingTimer=null;
  typingDue=0;
  const r=revision, source=doc.source;
  inFlight=true;
  try {
    const {data,images}=prepared??await typeset(source,r);
    if (r!==revision) return;
    window.localProject?.include(data.extra);
    clearFeedback();
    const readingPosition=reflow?.merged?reflow.point:reflow && scrollLink.readingPosition();
    if (readingPosition && !reflow.merged && readingPosition.name===reflow.root)
      readingPosition.offset=reflow.map(readingPosition.offset);
    draw(data.pages,images,!prepared && !reflow?.merged,!reflow);
    pageLayout={data,images};
    rendered=r;
    pages.dataset.revision=r;
    pages.dataset.sequence=data.sequence;
    $('count').textContent=data.pages.length+(data.pages.length===1?' page':' pages');
    const cp=data.checkpoint;
    const mode=cp?'Incremental':usesProjectEngine()?'XeLaTeX':'Live';
    status('ready',mode+' · '+data.ms+' ms'+(usesProjectEngine()?'':' backend'));
    if (cp) {
      const prefix=cp.passes===0?'Reused the verified typeset document':
        cp.prefix ? 'Reused '+cp.prefix+' completed page'+(cp.prefix===1?'':'s') : 'Reused the preamble';
      const detail=cp.citation && cp.passes>1?' Rebuilt the bibliography and refreshed labels across the document.':'';
      const timing=cp.mapMs==null?'':` PDF conversion took ${cp.convertMs??0} ms, page rendering ${cp.pageMs} ms and source mapping ${cp.mapMs} ms. Reused ${cp.reusedPages} page images and ${cp.reusedTraces} glyph traces.`;
      $('status').title=prefix+'.'+detail+' TeX took '+cp.texMs+' ms before PDF conversion and mapping.'+timing;
    }
    if (data.warnings?.length) {
      $('status').textContent+=' · Citation warning';
      $('status').title=data.warnings.join('\n');
      notice($('status').title);
    }
    $('hint').textContent=filePositions.size || data.pages.some(p=>p.figures?.length || p.comments?.length) ?
      pageHint() : 'Use LaTeX source to edit this page.';
    // Only reselect text whose endpoints and intervening glyphs still
    // map to the same source file after the paragraph has been rebroken.
    const range=reflow?.range;
    if (range && reflow.file===doc.name && !draft() && editableRange(range.a,range.b))
      setRange(range.from,range.from===range.a?range.b:range.a);
    syncAfterRender();
    scrollLink.restorePosition(readingPosition);
    scrollLink.reset();
  } catch(e) {
    if (r!==revision) return;
    pendingKeys.length=0;
    clearFeedback();
    doc.cursor=null;
    paint();
    status('error',rendered<0?'Could not typeset':'Previous page retained');
    notice(e.message,true);
  } finally {
    inFlight=false;
    if (r!==revision) scheduleRender();
    else if (rendered===revision) {
      // Type a queued word as one burst within the fresh cursor bounds.
      // Only actions that need new glyphs should wait for another render.
      while (pendingKeys.length && !needsLayout(pendingKeys[0][0])) applyKey(...pendingKeys.shift());
    }
  }
}
function place(el,p,x,y,w,h) {
  el.style.cssText='left:'+100*x/p.width+'%;top:'+100*y/p.height+'%;width:'+100*w/p.width+'%;height:'+100*h/p.height+'%';
}
// A changed paragraph often leaves the earlier and later lines in place.
// Retain only hit elements with the same box and file. The current map
// always supplies both source edges, even for a visually identical page.
function reusableHits(entries,p) {
  if (!entries.length) return;
  const before=entries[0][1].p;
  if (before.width!==p.width || before.height!==p.height) return;
  function same(i,j) {
    const g=entries[i][1], [,x,y,right,bottom,file]=p.hits[j];
    return g.x===x && g.y===y && g.right===right && g.bottom===bottom && before.hits[i][5]===file;
  }
  const n=entries.length,m=p.hits.length,limit=Math.min(n,m);
  let start=0,tail=0;
  while (start<limit && same(start,start)) start++;
  while (start+tail<limit && same(n-1-tail,m-1-tail)) tail++;
  if (start || tail) return {start,tail};
}
function draw(data,images,placeDefaultCaret,revealCaret) {
  let updated=0;
  let currentName, currentPositions;
  function register(entries) {
    for (const entry of entries) {
      const name=entry[2];
      if (name!==currentName) {
        currentName=name;
        currentPositions=filePositions.get(name);
        if (!currentPositions) filePositions.set(name,currentPositions=new Map());
      }
      currentPositions.set(entry[0],entry[1]);
    }
  }
  filePositions=new Map();
  data.forEach((p,i)=>{
    const old=pages.children[i];
    const sameImage=old && p.mapping && old.firstChild===images[i];
    if (sameImage && old.mapping===p.mapping) {
      register(old.entries);
      return;
    }
    updated++;
    const reuse=old && p.mapping && reusableHits(old.entries,p);
    const page=reuse?old:document.createElement('div');
    page.mapping=p.mapping;
    const fresh=document.createDocumentFragment();
    if (reuse) {
      if (!sameImage) {
        images[i].draggable=false;
        page.firstChild.replaceWith(images[i]);
      }
      const entries=page.entries, {start,tail}=reuse;
      for (let j=start;j<entries.length-tail;j++) entries[j][3].remove();
      // Slide the unchanged suffix to its new indices after insert/delete.
      if (p.hits.length!==entries.length) {
        const from=entries.length-tail, to=p.hits.length-tail;
        if (to>from) entries.length=p.hits.length;
        entries.copyWithin(to,from,from+tail);
        entries.length=p.hits.length;
      }
      // Object targets have their own source ranges and command metadata.
      page.querySelectorAll('[data-source]').forEach(el=>el.remove());
    } else {
      page.entries=[];
      page.className='page';
      images[i].draggable=false;
      page.append(images[i]);
    }
    page.referenceWords=null;
    const objects=document.createDocumentFragment();
    for (const kind of ['equation','reference','citation','caption','cell','figure','comment']) {
      for (const [offset,x,y,right,bottom,end,file,detail,row,column] of p[kind+'s']??[]) {
        const el=document.createElement('span');
        el.className=kind;
        el.dataset.source=offset;
        el.dataset.end=end;
        if (file) el.dataset.file=file;
        if (kind==='reference') {
          el.previewRegions=row;
          el.dataset.kind=column;
          el.setAttribute('aria-label','Preview '+column+' '+detail);
        } else if (kind==='citation') {
          el.setAttribute('aria-label','Hover to preview references. Double-click to edit citation.');
        } else if (kind==='comment') {
          Object.assign(el.dataset,{commandStart:detail,commandEnd:row});
          el.title='Double-click to edit or delete comment';
        } else if (kind==='cell') {
          Object.assign(el.dataset,{kind,table:detail,row,column});
          if (offset===end) el.classList.add('empty');
          el.title='Double-click to edit table cell';
        } else {
          if (detail) el.dataset.kind=detail;
          el.title=kind==='figure'?'Double-click to replace '+detail:
            'Double-click to edit '+(detail?detail+' caption':kind);
        }
        place(el,p,x,y,right-x,bottom-y);
        if (kind==='reference') window.referencePreview?.linkWord(page,el,p,x,y,right,bottom);
        objects.append(el);
      }
    }
    page.firstChild.after(objects);
    for (let j=0;j<p.hits.length;j++) {
      const [offset,x,y,right,bottom,file,body,end=offset+1]=p.hits[j];
      if (reuse && (j<reuse.start || j>=p.hits.length-reuse.tail)) {
        const entry=page.entries[j], g=entry[1], el=entry[3];
        if (g.offset!==offset) el.dataset.offset=offset;
        if (end!==offset+1) el.dataset.end=end;
        else if (g.end!==g.offset+1) delete el.dataset.end;
        entry[0]=g.offset=offset;
        entry[2]=file??doc.name;
        g.end=end;
        g.body=body;
        g.p=p;
        continue;
      }
      const el=document.createElement('span');
      el.className='hit';
      place(el,p,x,y,right-x,bottom-y);
      if (file) el.dataset.file=file;
      el.dataset.offset=offset;
      if (end!==offset+1) el.dataset.end=end;
      fresh.append(el);
      const g={p,page,x,y,right,bottom,body,end,offset,mid:(y+bottom)/2};
      page.entries[j]=[offset,g,file??doc.name,el];
    }
    if (fresh.firstChild)
      page.insertBefore(fresh,reuse?.tail?page.entries[p.hits.length-reuse.tail][3]:null);
    register(page.entries);
    if (!old) pages.append(page);
    else if (!reuse) old.replaceWith(page);
  });
  while (pages.children.length>data.length) pages.lastChild.remove();
  pages.dataset.updated=updated;
  linkTrailingTable(data);
  indexLines();
  if (doc.cursor) {
    const {offset,restore}=doc.cursor;
    const paragraph=doc.cursor.paragraph??restore?.paragraph;
    doc.cursor=anchor(offset);
    // TeX emits no ink for an empty paragraph. Retain only the break we
    // inserted ourselves, provided its original body edge still verifies.
    if (!doc.cursor && paragraph!=null && byOffset.get(paragraph)?.g.body) {
      const blank=doc.source.slice(paragraph,offset).match(/^(\r\n\r\n|\n\n|\r\r|\\\\\{\}(?:\r\n?|\n)) *$/);
      if (blank) doc.cursor={offset,start:paragraph+blank[1].length,end:offset,paragraph};
    }
    if (doc.cursor && restore) doc.cursor.restore=restore;
    if (!doc.cursor) notice('The new text has no direct glyph mapping. Continue in LaTeX source.');
  } else if (placeDefaultCaret && stops.length) {
    doc.cursor=anchor(stops[0].offset);
    if (rendered===-1 && document.activeElement===document.body) canvas.focus({preventScroll:true});
  }
  paint(revealCaret && document.activeElement===canvas);
}

// A final floating table can fill a page of its own before the references.
// Offer a jump to a verified body edge, never an edit inferred from the
// blank space under a float. Recheck the link even when pages are reused.
function linkTrailingTable(data) {
  pages.querySelector('.continueBody')?.remove();
  if (!doc.project) return;
  const i=data.findLastIndex(p=>p.hits.some(hit=>hit[6]));
  if (i<0 || i+1>=data.length) return;
  const caption=data[i+1].captions?.find(box=>box[7]==='table');
  if (!caption) return;
  const name=caption[6], source=doc.project.files[name];
  const open=source.lastIndexOf('\\begin{table}',caption[0]);
  if (open<0 || !/\\end\{table\}\s*$/.test(source.slice(caption[5]))) return;
  const at=source.slice(0,open).trimEnd().length;
  const g=pages.children[i].entries.find(([,item,file])=>file===name && item.end===at)?.[1];
  if (!g?.body || g.page!==pages.children[i] || !/[\r\n]/.test(source.slice(at,open))) return;
  const button=document.createElement('button');
  button.className='continueBody';
  button.textContent='Continue body text';
  button.title='Move to the end of the paragraph before this floating table';
  button.onclick=()=>{
    if (draft()) return notice('Apply or close the source draft first.');
    if (revision!==rendered || !button.isConnected) return;
    clearSelection();
    activateFile(name);
    focusPage();
    preferredX=null;
    doc.cursor=anchor(at);
    paint();
    pages.querySelector('.caret')?.scrollIntoView({block:'center'});
    revealSourceMatch();
    $('hint').textContent='Type to continue here or press Return for a new paragraph. LaTeX places the table.';
  };
  pages.children[i+1].append(button);
}

// Group by actual TeX line, including soft wraps and page breaks. A source
// newline, a command or a missing word never becomes a deletion target.
function indexLines() {
  // Offsets, selections and queued navigation belong to exactly one file.
  positions=filePositions.get(doc.name)??new Map();
  ({ends,lines,stops,byOffset}=lineIndex(positions));
}
// Sorting and merging adjacent cursor edges depends only on glyph geometry
// and relative source ranges within one file on one page. Glyph objects
// survive a redraw only after reusableHits has verified their boxes.
const rowCache=new WeakMap();
function pageRows(glyphs) {
  const first=glyphs[0], cached=rowCache.get(first);
  if (cached && glyphs.length===cached.order.length) {
    const delta=first.offset-cached.starts[0];
    if (glyphs.every((g,i)=>g===cached.order[i] &&
        g.offset===cached.starts[i]+delta && g.end===cached.ends[i]+delta))
      return cached.rows;
  }
  const rows=[];
  let row;
  for (const g of glyphs.slice().sort((a,b)=>a.mid-b.mid)) {
    if (!row || g.mid-row.mid > (g.bottom-g.y)*.35) {
      row={mid:g.mid,glyphs:[],edges:[]};
      rows.push(row);
    }
    row.glyphs.push(g);
  }
  for (const row of rows) {
    const edges=new Map();
    for (const g of row.glyphs.sort((a,b)=>a.x-b.x)) {
      edges.set(g.offset,{g,x:g.x,right:false});
      edges.set(g.end,{g,x:g.right,right:true});
    }
    row.edges=[...edges.values()].sort((a,b)=>a.x-b.x);
    for (const edge of row.edges) edge.ratio=edge.x/edge.g.p.width;
  }
  rowCache.set(first,{rows,order:glyphs,starts:glyphs.map(g=>g.offset),ends:glyphs.map(g=>g.end)});
  return rows;
}
// Bulk edits also validate ranges in other files without changing the
// active chapter, selection, scroll position or saved project state.
function lineIndex(positions) {
  const ends=new Map(), lines=[], stops=[], byOffset=new Map();
  const groups=new Map();
  for (const g of positions.values()) {
    ends.set(g.end,g.offset);
    let group=groups.get(g.page);
    if (!group) groups.set(g.page,group=[]);
    group.push(g);
  }
  for (const glyphs of groups.values()) {
    for (const row of pageRows(glyphs)) {
      const line=lines.length;
      lines.push(row);
      for (const stop of row.edges) {
        stop.offset=stop.right?stop.g.end:stop.g.offset;
        stop.line=line;
        stop.index=stops.length;
        stops.push(stop);
        byOffset.set(stop.offset,stop);
      }
    }
  }
  return {ends,lines,stops,byOffset};
}

function currentStop() {
  if (!doc.cursor) return null;
  const {offset,start,end,paragraph}=doc.cursor;
  if (paragraph!=null) return byOffset.get(paragraph);
  // TeX can collapse multiple source spaces into a single gap.
  for (let i=offset;i>=start;i--) if (byOffset.has(i)) return byOffset.get(i);
  for (let i=offset+1;i<=end;i++) if (byOffset.has(i)) return byOffset.get(i);
  return null;
}

function move(key,extend=false) {
  const from=currentStop();
  if (!from) return;
  let to;
  if (key==='ArrowLeft' || key==='ArrowRight') {
    to=stops[from.index+(key==='ArrowLeft'?-1:1)];
    if (to) preferredX=null;
  } else {
    preferredX ??= from.ratio;
    const row=lines[from.line+(key==='ArrowUp'?-1:1)];
    if (row) to=row.edges.reduce((best,item)=>
      Math.abs(item.ratio-preferredX)<Math.abs(best.ratio-preferredX) ? item : best);
  }
  if (!to) return;
  if (extend) return setRange(selection?.from??from.offset,to.offset,true);
  doc.cursor=anchor(to.offset);
  paint(true);
}

// Stay inside verified whole glyphs (including complete TeX escapes) and
// plain spaces. No caret or deletion can land midway through a command.
function anchor(offset) {
  const s=doc.source;
  let start=offset,end=offset;
  while (start>0 && (ends.has(start) || s[start-1]===' ')) start=ends.get(start)??start-1;
  while (end<s.length && (positions.has(end) || s[end]===' ')) end=positions.get(end)?.end??end+1;
  if (start===end || !s.slice(start,end).trim()) return null;
  return {offset,start,end};
}
// Until the first letters are typeset, place the empty-line caret below
// the previous line when there is room. Never add a synthetic glyph to the
// source map or use this temporary position for mouse hit testing.
function blankLine(stop) {
  if (!stop) return;
  const {g,line}=stop, h=g.bottom-g.y, dy=h*1.4;
  const next=lines[line+1]?.edges[0]?.g;
  if (g.bottom+dy>g.p.height || (next?.page===g.page && next.y<g.bottom+dy)) return;
  return {...stop,x:lines[line].edges[0].x,g:{...g,y:g.y+dy,bottom:g.bottom+dy}};
}
function paint(reveal=false) {
  pages.querySelector('.caret')?.remove();
  const stop=currentStop();
  if (!stop) return;
  const {g,x}=doc.cursor.paragraph!=null ? blankLine(stop)??stop : stop;
  const el=document.createElement('span');
  el.className='caret';
  el.setAttribute('aria-hidden','true');
  el.dataset.offset=doc.cursor.offset;
  // TeX collapses empty paragraphs. Mark the pending break even when
  // the next row is occupied and the caret must stay at the old edge.
  if (doc.cursor.paragraph!=null)
    el.dataset.break=doc.source.startsWith('\\\\',doc.cursor.paragraph)?'↵':'¶';
  el.style.left=100*x/g.p.width+'%';
  el.style.top=100*g.y/g.p.height+'%';
  el.style.height=100*(g.bottom-g.y)/g.p.height+'%';
  g.page.append(el);
  if (reveal) el.scrollIntoView({block:'nearest',inline:'nearest'});
}
let selection=null, drag=null, scrollFrame=0, mirrorFrame=0;
const menu=$('editMenu');
function stopDrag() {
  cancelAnimationFrame(scrollFrame);
  cancelAnimationFrame(mirrorFrame);
  mirrorFrame=0;
  if (drag && canvas.hasPointerCapture(drag.id)) canvas.releasePointerCapture(drag.id);
  drag=null;
}
function clearSelection() {
  scrollLink.restore();
  stopDrag();
  closeMenu();
  clearSourceMatch();
  selection=null;
  pages.querySelectorAll('.selection').forEach(el=>el.remove());
  $('hint').textContent=pageHint();
}
// Either direction may create a page selection. Only allow replacement
// between verified edges, across ordered glyphs and ordinary whitespace.
function editableRange(a,b,source=doc.source,glyphs=positions,edges=byOffset) {
  if (!edges.has(a) || !edges.has(b)) return false;
  let previous=-1;
  for (let i=a;i<b;) {
    if (' \r\n'.includes(source[i])) { i++; continue; }
    const edge=edges.get(i),g=glyphs.get(i);
    if (!g || g.end>b || !edge || edge.index<=previous) return false;
    previous=edge.index;
    i=g.end;
  }
  return true;
}
function markSelection(g,x,y,width,height) {
  const mark=document.createElement('span');
  mark.className=selection.safe?'selection':'selection blocked';
  place(mark,g.p,x,y,width,height);
  g.page.append(mark);
  return mark;
}
// Keep the text panel current while dragging. Measure wrapped source at
// most once per frame, then commit the exact endpoint on mouse release.
function syncPageRange() {
  if ($('sourcePanel').hidden) return;
  if (!drag) return revealSourceMatch();
  if (!mirrorFrame) mirrorFrame=requestAnimationFrame(()=>{
    mirrorFrame=0;
    if (drag) revealSourceMatch();
  });
}
function setRange(from,to,reveal=false) {
  const a=Math.min(from,to), b=Math.max(from,to);
  doc.cursor=anchor(to);
  paint(reveal);
  pages.querySelectorAll('.selection').forEach(el=>el.remove());
  selection=null;
  $('hint').textContent=pageHint();
  if (a===b) {
    clearSourceMatch();
    syncPageRange();
    return;
  }
  const safe=editableRange(a,b);
  // Keep the fixed end even when the moving caret crosses it.
  selection={from,a,b,safe};
  const start=byOffset.get(a), end=byOffset.get(b);
  const lo=start.index<end.index?start:end, hi=lo===start?end:start;
  for (let i=lo.line;i<=hi.line;i++) {
    const row=lines[i], first=i===lo.line?lo:row.edges[0], last=i===hi.line?hi:row.edges.at(-1);
    // A selected line break has no glyph width. Mark it at the line end.
    const width=last.x-first.x+(i<hi.line?(last.g.bottom-last.g.y)*.3:0);
    if (width<=0) continue;
    const {g}=first;
    markSelection(g,first.x,g.y,width,g.bottom-g.y);
  }
  $('hint').textContent=safe ? 'Selection · ⌘C Copy · ⌘X Cut · ⌘V Paste' :
    'Unmapped text in selection. Choose Edit → Select in LaTeX source.';
  syncPageRange();
}
function dragTo(x,y) {
  const bounds=canvas.getBoundingClientRect();
  const boxes=new Map();
  let closest, distance=Infinity;
  for (const row of lines) {
    const g=row.edges[0].g;
    if (!boxes.has(g.page)) boxes.set(g.page,g.page.getBoundingClientRect());
    const box=boxes.get(g.page);
    const d=Math.abs(y-box.top-row.mid*box.height/g.p.height);
    if (d<distance) {closest=row; distance=d;}
  }
  const rect=boxes.get(closest.edges[0].g.page);
  const target=(x-rect.left)/rect.width;
  const edge=closest.edges.reduce((best,e)=>Math.abs(e.ratio-target)<Math.abs(best.ratio-target)?e:best);
  if (edge.offset!==doc.cursor.offset) setRange(drag.from,edge.offset);
  cancelAnimationFrame(scrollFrame);
  // A horizontal drag on the first or last visible line must not keep
  // extending the selection while the mouse is stationary inside the page.
  const dy=y<bounds.top?-14:y>bounds.bottom?14:0;
  if (dy) scrollFrame=requestAnimationFrame(()=>{
    if (!drag) return;
    const old=canvas.scrollTop;
    canvas.scrollTop+=dy;
    if (old!==canvas.scrollTop) dragTo(x,y);
  });
}
function pageClickPosition(e) {
  const target=e.target;
  if (target.matches('.hit')) {
    const rect=target.getBoundingClientRect();
    const after=e.clientX>rect.left+rect.width/2;
    const start=Number(target.dataset.offset);
    return {name:target.dataset.file,offset:after?Number(target.dataset.end??start+1):start};
  }
  if (!target.matches('.page') || !target.entries.length) return;
  const p=target.entries[0][1].p;
  const rect=target.getBoundingClientRect();
  const x=(e.clientX-rect.left)*p.width/rect.width;
  const y=(e.clientY-rect.top)*p.height/rect.height;
  const objects=[p.equations,p.references,p.citations,p.captions,p.cells,p.figures,p.comments];
  // Allow a narrow strip above and below the glyph boxes. Never choose
  // between competing rows or jump across a separately editable object.
  function near(g) {
    const pad=Math.min(2,(g.bottom-g.y)*.2);
    return y>=g.y-pad && y<=g.bottom+pad;
  }
  const space=/[ \t]*(?:\r\n?|\n)?[ \t]*/y;
  let point,tail;
  for (const [start,left,name] of target.entries) {
    if (!near(left) || x<left.x) continue;
    if (x<left.right) {
      if (point) return;
      point={name,offset:x>(left.x+left.right)/2?left.end:start,g:left};
      continue;
    }
    const h=left.bottom-left.y;
    if (x-left.right>3*h) continue;
    const source=doc.project?.files[name]??doc.source;
    // TeX collapses tabs, spaces and one physical line ending. Use only
    // the two verified edges, never an offset inside the whitespace.
    space.lastIndex=left.end;
    space.test(source);
    const at=space.lastIndex, right=filePositions.get(name).get(at);
    // Allow a short click past the last glyph at either a physical
    // newline or a soft wrap with a verified continuation on another row.
    const wraps=right?.body && at>left.end && (right.page!==target || !near(right));
    if (left.body && y>=left.y && y<=left.bottom &&
        (wraps || /^[ \t]*(?:[\r\n]|$)/.test(source.slice(left.end)))) {
      if (tail) return;
      tail={name,offset:left.end,g:left};
    }
    if (!right || right.page!==target || right.body!==left.body || !near(right)) continue;
    const height=Math.min(h,right.bottom-right.y);
    if (Math.abs((left.y+left.bottom-right.y-right.bottom)/2)>.35*height) continue;
    if (right.x-left.right>height*(at===left.end ? .2 : 1)) continue;
    if (tail?.g===left) tail=null; // The source newline printed as an interior space.
    if (x>=right.x) continue;
    if (point) return;
    point=x<(left.right+right.x)/2 ? {name,offset:left.end,g:left} : {name,offset:at,g:right};
  }
  if (point) {
    if (tail) return;
    const {g}=point;
    if (objects.some(boxes=>boxes?.some(([,a,b,c,d])=>
        a<=x && x<=c && b<=Math.max(y,g.bottom) && d>=Math.min(y,g.y)))) return;
    return point;
  }
  if (!tail) return;
  const g=tail.g, mid=(g.y+g.bottom)/2;
  if (target.entries.some(([,other])=>other.right>g.right && other.y<=mid && other.bottom>=mid)) return;
  for (const boxes of objects) {
    if (boxes?.some(([,,y,right,bottom])=>right>g.right && y<=mid && bottom>=mid)) return;
  }
  return tail;
}
canvas.addEventListener('pointerdown',e=>{
  if (e.button!==0 || e.ctrlKey || !e.isPrimary) return;
  if (e.target.closest('button')) return;
  if (draft()) { e.preventDefault(); input.focus(); notice('Apply or close the source draft first.'); return; }
  // WebKit can select the entire page image on a drag starting in white
  // space. Keep native selection in the source editor and out of the paper.
  const paper=e.target.closest('.page');
  if (paper) {
    e.preventDefault();
    // Preventing the native click also prevents the source editor from
    // losing focus. Don't type at its old selection if this click misses.
    if (document.activeElement===input) input.blur();
  }
  if (rendered!==revision) {
    if (paper && document.activeElement===canvas) canvas.blur();
    if (paper && document.body.dataset.state==='busy')
      notice('Still typesetting. Click again when the page is ready.');
    return;
  }
  clearSelection();
  preferredX=null;
  const point=pageClickPosition(e);
  if (!point) {
    doc.cursor=null;
    paint();
    if (e.target.matches('.citation,.reference')) $('hint').textContent=e.target.getAttribute('aria-label');
    else if (e.target.matches('.equation,.caption,.cell,.figure,.comment')) $('hint').textContent=e.target.title;
    else if (paper) $('hint').textContent='No insertion point here. Use “Show editable text” or edit in LaTeX source.';
    return;
  }
  e.preventDefault();
  const {name,offset}=point;
  if (name) activateFile(name);
  scrollLink.remember();
  canvas.focus({preventScroll:true});
  doc.cursor=anchor(offset);
  paint();
  drag={id:e.pointerId,from:offset,x:e.clientX,y:e.clientY,buttonSeen:!!(e.buttons&1)};
  canvas.setPointerCapture(e.pointerId);
});
canvas.addEventListener('dblclick',e=>{
  if (rendered!==revision || draft() || selection) return;
  // Plain-text hits sit above the cell and can capture both pointer clicks.
  // Keep single-click typing, but edit the whole cell on double-click.
  const targets=document.elementsFromPoint(e.clientX,e.clientY);
  const comments=targets.filter(el=>el.matches('.comment'));
  if (comments.length) {
    e.preventDefault();
    if (comments.some(el=>el.dataset.source!==comments[0].dataset.source || el.dataset.file!==comments[0].dataset.file))
      return notice('Two comments overlap here. Double-click a separate part of the note.');
    return requestComment(comments[0]);
  }
  if (e.target.matches('.figure')) {
    e.preventDefault();
    if (targets.filter(el=>el.matches('.figure')).length!==1)
      return notice('Two images overlap here. Double-click a separate part of the image.');
    openFigure(e.target);
    return;
  }
  const cells=targets.filter(el=>el.matches('.cell'));
  if (cells.length || e.target.matches('.caption')) {
    e.preventDefault();
    if (cells.some(el=>el.dataset.source!==cells[0].dataset.source || el.dataset.file!==cells[0].dataset.file))
      return notice('Two cells overlap here. Double-click farther inside the cell.');
    openCaption(cells[0]??e.target);
    return;
  }
  if (e.target.matches('.citation')) {
    e.preventDefault();
    openCitation(e.target);
    return;
  }
  if (e.target.matches('.equation')) {
    e.preventDefault();
    openFormula(e.target);
    return;
  }
  if (!doc.cursor) return;
  const target=document.elementFromPoint(e.clientX,e.clientY)?.closest('.hit');
  if (!target) return;
  const i=Number(target.dataset.offset);
  let a=i,b=positions.get(i).end;
  if (/[a-z0-9]/i.test(doc.source[i])) {
    while (positions.has(a-1) && /[a-z0-9]/i.test(doc.source[a-1])) a--;
    while (positions.has(b) && /[a-z0-9]/i.test(doc.source[b])) b++;
  }
  setRange(a,b);
});
function trackPageDrag(e) {
  if (!drag || drag.id!==e.pointerId) return;
  if (Math.hypot(e.clientX-drag.x,e.clientY-drag.y)>2 || selection) dragTo(e.clientX,e.clientY);
}
canvas.addEventListener('pointermove',e=>{
  if (drag?.id!==e.pointerId) return;
  // AppKit can deliver a primary press and drag with buttons=0 in WebKit.
  // A zero mask means release only after a held button was reported.
  // Otherwise rely on pointer capture, up/cancel and window focus.
  if (e.buttons&1) drag.buttonSeen=true;
  else if (drag.buttonSeen || !canvas.hasPointerCapture(e.pointerId)) return stopDrag();
  trackPageDrag(e);
});
window.addEventListener('blur',stopDrag);
for (const event of ['pointerup','pointercancel','lostpointercapture']) {
  canvas.addEventListener(event,e=>{
    if (drag?.id!==e.pointerId) return;
    // A quick drag can release beyond the last delivered pointermove.
    if (event==='pointerup') trackPageDrag(e);
    stopDrag();
    revealSourceMatch();
  });
}

function closeMenu() {
  menu.hidden=true;
  $('editToggle').setAttribute('aria-expanded','false');
}
function showMenu(x,y) {
  $('copy').disabled=$('cut').disabled=!selection?.safe || draft() || rendered!==revision;
  $('paste').disabled=!doc.cursor || draft() || rendered!==revision || selection?.safe===false;
  $('inspect').hidden=!selection || draft();
  menu.hidden=false;
  $('editToggle').setAttribute('aria-expanded','true');
  menu.style.left=Math.max(4,Math.min(x,innerWidth-menu.offsetWidth-6))+'px';
  menu.style.top=Math.max(4,Math.min(y,innerHeight-menu.offsetHeight-6))+'px';
}
$('editToggle').onclick=()=>{
  if (!menu.hidden) return closeMenu();
  const r=$('editToggle').getBoundingClientRect();
  showMenu(r.left,r.bottom+4);
  menu.querySelector('button:not([disabled]):not([hidden])')?.focus();
};
canvas.addEventListener('contextmenu',e=>{
  if (draft() || rendered!==revision || (!selection && !e.target.matches('.hit'))) return;
  e.preventDefault();
  if (!selection) {
    if (e.target.dataset.file) activateFile(e.target.dataset.file);
    doc.cursor=anchor(Number(e.target.dataset.offset));
    paint();
  }
  showMenu(e.clientX,e.clientY);
});
document.addEventListener('pointerdown',e=>{
  if (!menu.contains(e.target) && !$('editToggle').contains(e.target)) closeMenu();
});
document.addEventListener('keydown',e=>{
  if (!menu.hidden && e.key==='Escape') {
    e.stopPropagation();
    closeMenu();
    canvas.focus({preventScroll:true});
  }
},true);
canvas.addEventListener('scroll',closeMenu);
function focusPage() {
  closeMenu();
  canvas.focus({preventScroll:true});
}
async function writeSelection(cut) {
  const range=selection,r=revision;
  if (!range?.safe || rendered!==r || draft()) return;
  if (typeof pageText==='undefined') return notice(missingText,true);
  focusPage();
  const text=pageText.toPage(doc.source.slice(range.a,range.b));
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    notice('Clipboard access failed. Nothing was removed. Try copying in LaTeX source.');
    return;
  }
  if (cut && r===revision && selection===range && !draft()) {
    replace(range.a,range.b,'');
  } else notice('Copied to clipboard');
}
$('copy').onclick=()=>writeSelection(false);
$('cut').onclick=()=>writeSelection(true);
$('inspect').onclick=()=>{closeMenu();panel(true);};
$('paste').onclick=async()=>{
  const range=selection,c=doc.cursor,r=revision;
  focusPage();
  try {
    const text=await navigator.clipboard.readText();
    if (text && r===revision && range===selection && c===doc.cursor && !draft()) dispatchKey({text});
  } catch {notice('Use ⌘V to paste from the clipboard.');}
};
// A pending splice is local to the last verified file and revision. Draw
// only the changed line on top of its clean raster. Never hit-test this ink.
let feedback=null;
function clearFeedback() {
  if (!feedback) return;
  for (const layer of feedback.layers) layer.remove();
  feedback=null;
}
function pendingSplice(a,b,next) {
  if (!usesProjectEngine()) return null;
  const base=rendered===revision || (!feedback && doc.cursor.paragraph!=null)
    ? {length:doc.source.length,a,b,paragraph:doc.cursor.paragraph}
    : feedback;
  if (!base) return null;
  return {length:base.length,paragraph:base.paragraph,a:Math.min(base.a,a),
          b:Math.max(base.b,b+base.length-doc.source.length),next,layers:[]};
}
function showFeedback(f) {
  const {a,b,length,next}=f;
  const last=b+next.length-length;
  const text=pageText.toPage(next.slice(a,last));
  // Source spaces may have no corresponding PDF glyph.
  let left=a,right=b;
  while (left>0 && !byOffset.has(left) && next[left-1]===' ') left--;
  while (!byOffset.has(right) && next[right+next.length-length]===' ') right++;
  const start=f.paragraph!=null ? blankLine(byOffset.get(f.paragraph)) : byOffset.get(left)??byOffset.get(right);
  const end=f.paragraph!=null ? start : byOffset.get(right)??start;
  if (!start || end.line<start.line) return;
  const {g}=start,h=g.bottom-g.y;
  // Include antialiasing above the tight PDF box without covering
  // neighboring baselines.
  const pad=h*.10,top=g.y-pad,height=h+pad*1.5;
  const image=g.page.firstChild;
  const scale=3;
  const ink=document.createElement('canvas');
  ink.className='pendingInk';
  ink.setAttribute('aria-hidden','true');
  const ctx=ink.getContext('2d');
  const font=h+'px Palatino, "Palatino Linotype", Georgia, serif';
  ctx.font=font;
  const width=ctx.measureText(text).width;
  const x=Math.max(0,Math.min(start.x,g.p.width-width-6));
  const w=g.p.width-x;
  ink.width=Math.ceil(w*scale);
  ink.height=Math.ceil(height*scale);
  ctx.scale(scale,scale);
  ctx.fillStyle='white';
  ctx.fillRect(0,0,w,height);
  // Shift the unchanged tail as pixels. TeX handles wrapping, ligatures
  // and exact font metrics when the verified layout arrives.
  if (end.line===start.line && end.x<g.p.width) {
    const sx=image.naturalWidth/g.p.width,sy=image.naturalHeight/g.p.height;
    ctx.drawImage(image,end.x*sx,top*sy,(g.p.width-end.x)*sx,height*sy,
                  width,0,g.p.width-end.x,height);
  }
  for (let i=start.line+1;i<=end.line;i++) {
    const row=lines[i],first=row.edges[0],lastEdge=i===end.line?end:row.edges.at(-1);
    const mark=document.createElement('span');
    mark.className='pendingInk';
    const item=first.g;
    place(mark,item.p,first.x,item.y,lastEdge.x-first.x,item.bottom-item.y);
    item.page.append(mark);
    f.layers.push(mark);
  }
  ctx.font=font;
  ctx.fillStyle='#202e37';
  ctx.fillText(text,Math.min(0,w-width-6),pad+h*.73);
  place(ink,g.p,x,top,w,height);
  g.page.append(ink);
  const caret=document.createElement('span');
  caret.className='caret';
  caret.dataset.offset=doc.cursor.offset;
  caret.setAttribute('aria-hidden','true');
  place(caret,g.p,Math.min(x+width,g.p.width-6),g.y,1.4,h);
  pages.querySelector('.caret')?.remove();
  g.page.append(caret);
  f.layers.push(ink,caret);
  $('status').textContent='Typing · Verifying layout…';
}
function joinsCommand(source,a,b,text) {
  // A space after a control word separates the command from its argument.
  const prefix=source.slice(source.lastIndexOf('\n',a-1)+1,a);
  return /\\[A-Za-z@]+$/.test(prefix) && /^[A-Za-z@]/.test(text||source.slice(b,b+1));
}
function replace(a,b,literal) {
  const c=doc.cursor;
  if (!c || draft()) return;
  if (selection) {
    if (!selection.safe || rendered!==revision) {
      notice('This range includes unmapped content. Use Edit → Select in LaTeX source.');
      return;
    }
    ({a,b}=selection);
  } else if (a<c.start || b>c.end) return;
  let text;
  try {text=pageText.toSource(literal);}
  catch (error) {return notice(error.message);}
  if (usesProjectEngine() && joinsCommand(doc.source,a,b,text)) {
    notice('This space separates a LaTeX command. Edit it in LaTeX source.');
    return;
  }
  const next=doc.source.slice(0,a)+text+doc.source.slice(b);
  if (next===doc.source) return;
  // A block can cross paragraph boundaries. Until the next render, confine
  // further edits to the joined edges and the newly inserted text.
  const left=selection ? anchor(a).start : c.start;
  const right=selection ? anchor(b).end : c.end;
  const pending=pendingSplice(a,b,next);
  // If the new line is typed and erased, it still has a valid empty
  // insertion point. Only carry this history for edits after the break.
  const restore=!selection && c.restore && a>=c.restore.a+c.restore.text.length ? c.restore : undefined;
  change(next,{start:left,end:right+text.length-(b-a),offset:a+text.length,paragraph:c.paragraph,restore});
  if (text!==literal) notice(literalNotice);
  if (pending) {
    feedback=pending;
    showFeedback(pending);
  }
}
const arrows=new Set(['ArrowUp','ArrowDown','ArrowLeft','ArrowRight']);
const bodyBefore=at=>positions.get(ends.get(at))?.body;
const bodyAfter=at=>positions.get(at)?.body;
function changeBreak({source,offset,paragraph,restore}) {
  // Neither deletion bounds nor subsequent keystrokes may use geometry
  // from before the split. A new empty line can borrow the preceding edge.
  change(source,{start:offset,end:offset,offset,paragraph,restore,awaitingLayout:true});
  if (paragraph!=null) paint(true);
  revealSourceMatch();
}
function newParagraph(lineOnly) {
  const c=doc.cursor;
  const patch=!selection && c.paragraph==null &&
    pageText.split(doc.source,c.offset,lineOnly,bodyBefore,bodyAfter);
  if (!patch) return notice('Place the cursor after ordinary body text to insert a break.');
  changeBreak(patch);
}
function backspace() {
  const c=doc.cursor,o=c.offset;
  if (!selection && rendered===revision) {
    const patch=pageText.join(doc.source,o,bodyBefore,bodyAfter,c.restore);
    if (patch) return changeBreak(patch);
    if (c.paragraph!=null && o===c.start)
      return changeBreak({source:doc.source.slice(0,c.paragraph)+doc.source.slice(o),offset:c.paragraph});
  }
  replace(pageText.before(doc.source,o,c.start),o,'');
}
function deleteForward() {
  const c=doc.cursor,o=c.offset;
  if (!selection && rendered===revision) {
    const patch=pageText.joinForward(doc.source,o,bodyBefore,bodyAfter,c.paragraph);
    if (patch) return changeBreak(patch);
  }
  replace(o,pageText.after(doc.source,o,c.end),'');
}
function applyKey(key,extend) {
  if (!doc.cursor || draft()) return;
  if (typeof pageText==='undefined' && !arrows.has(key)) return notice(missingText,true);
  const o=doc.cursor.offset;
  if (arrows.has(key)) {
    if (extend) return move(key,true);
    const range=selection;
    clearSelection();
    if (range && (key==='ArrowLeft' || key==='ArrowRight')) {
      preferredX=null;
      doc.cursor=anchor(key==='ArrowLeft'?range.a:range.b);
      paint(true);
    } else move(key);
    revealSourceMatch();
  }
  else if (key==='Backspace') backspace();
  else if (key==='Delete') deleteForward();
  else if (key==='Enter') newParagraph(extend);
  else replace(o,o,typeof key==='string' ? key : key.text);
}
// Navigation and paragraph edits need verified edges in the current file.
function needsLayout(key) {
  if (revision===rendered) return false;
  const c=doc.cursor;
  return c?.awaitingLayout || arrows.has(key) || key==='Enter' ||
    (key==='Backspace' && c && !doc.source.slice(c.start,c.offset).trimStart()) ||
    (key==='Delete' && c && !doc.source.slice(c.offset,c.end).trimEnd());
}
function dispatchKey(key,extend=false) {
  if (pendingKeys.length || needsLayout(key)) {
    pendingKeys.push([key,extend]);
    // An arrow or structural edit needs exact geometry now.
    if (!inFlight && typingTimer) render();
  } else applyKey(key,extend);
}
canvas.addEventListener('keydown',e=>{
  if (e.target!==canvas) return;
  if ((e.metaKey || e.ctrlKey) && !e.altKey && selection && ['c','x'].includes(e.key.toLowerCase())) {
    e.preventDefault();
    writeSelection(e.key.toLowerCase()==='x');
    return;
  }
  if (e.key==='Escape') { clearSelection(); paint(); revealSourceMatch(); return; }
  if (!doc.cursor || e.metaKey || e.ctrlKey || e.isComposing) return;
  const printable=Array.from(e.key).length===1;
  if (!printable && (e.altKey || (!arrows.has(e.key) && !['Backspace','Delete','Enter'].includes(e.key)))) return;
  e.preventDefault();
  dispatchKey(e.key,e.shiftKey);
});
canvas.addEventListener('paste',e=>{
  e.preventDefault();
  const text=e.clipboardData.getData('text/plain');
  if (doc.cursor && text) dispatchKey({text});
});
canvas.addEventListener('compositionend',e=>{
  if (e.target===canvas && doc.cursor && e.data) dispatchKey({text:e.data});
});
const formulaDialog=$('formulaDialog'), formulaInput=$('formulaInput');
let formulaEdit=null, pageLayout;
// Crop the real page in document context, including the document's fonts,
// macros and numbering. Page coordinates are independent of editor zoom.
function showObjectPreview(layout,start,end,kind,container,padding=0) {
  return showPageCrops(layout,container,page=>page[kind]?.filter(
    b=>b[0]===start && b[5]===end && (!b[6] || b[6]===doc.name))??[],padding);
}
function pageCrop(layout,i,boxes,padding) {
  const image=layout.images[i],page=layout.data.pages[i];
  const sx=image.naturalWidth/page.width, sy=image.naturalHeight/page.height;
  const left=Math.floor((Math.min(...boxes.map(b=>b[1]))-padding)*sx);
  const top=Math.floor((Math.min(...boxes.map(b=>b[2]))-padding)*sy);
  const crop=document.createElement('canvas');
  crop.width=Math.ceil((Math.max(...boxes.map(b=>b[3]))+padding)*sx)-left;
  crop.height=Math.ceil((Math.max(...boxes.map(b=>b[4]))+padding)*sy)-top;
  crop.getContext('2d').drawImage(image,-left,-top);
  return crop;
}
function showPageCrops(layout,container,boxesForPage,padding=0) {
  const crops=[];
  layout.data.pages.forEach((page,i)=>{
    const boxes=boxesForPage(page);
    if (boxes.length) crops.push(pageCrop(layout,i,boxes,padding));
  });
  if (!crops.length) return false;
  container.replaceChildren(...crops);
  return true;
}
function showFormulaPreview(layout,start,end) {
  return showObjectPreview(layout,start,end,'equations',$('formulaPreview'));
}
function previewStatus(text) {
  $('previewStatus').textContent=text;
}
// Only manage single displays whose delimiters can be recovered exactly.
// Keep labels at the leading or trailing edge separate from formula text.
function displayInfo(start,end,source=doc.source) {
  const left=source.slice(0,start).match(/(\\begin\{equation\*?\}|\\\[)(\s*)$/);
  const right=source.slice(end).match(/^(\s*)(\\end\{equation\*?\}|\\\])/);
  if (!left || !right || left[1].replace('begin','end').replace('[',']')!==right[2]) return null;
  const numbered=left[1]==='\\begin{equation}';
  const raw=source.slice(start,end);
  if (/\\(?:tag|notag|nonumber)\b/.test(raw)) return null;
  const labels=[...raw.matchAll(/\\label\s*\{([A-Za-z0-9:._-]+)\}/g)];
  if ((raw.match(/\\label\b/g)||[]).length!==labels.length || labels.length>1) return null;
  let before='', after='', label='';
  if (labels.length) {
    const m=labels[0];
    if (!numbered || raw.includes('%')) return null;
    label=m[1];
    if (m.index===0) before=m[0]+raw.slice(m[0].length).match(/^\s*/)[0];
    else if (m.index+m[0].length===raw.length) after=raw.slice(0,m.index).match(/\s*$/)[0]+m[0];
    else return null;
  }
  return {numbered,label,before,after,left,right,body:raw.slice(before.length,raw.length-after.length)};
}
function formulaSettings(field) {
  const display=field.mode==='display' || !!field.display;
  const numbered=display && $('numberEquation').checked;
  const label=numbered?$('equationLabel').value.trim():'';
  return {numbered,label,key:JSON.stringify([field.mode,numbered,label])};
}
function updateNumberControls() {
  const field=formulaEdit;
  $('numberControls').hidden=field.mode!=='display' && !field.display;
  $('labelControls').hidden=!$('numberEquation').checked;
  const {label}=formulaSettings(field);
  $('labelHelp').textContent=label?'Use Reference in the toolbar or type (\\ref{'+label+'})':'Use a unique label such as eq:energy to reference this equation.';
}
function labelFiles() {
  return doc.project?.files??{[doc.name]:doc.source};
}
function validateLabel(field,label,value) {
  if (label && !/^[A-Za-z0-9:._-]+$/.test(label))
    throw Error('Use letters, digits, colons, periods, underscores or hyphens in the label.');
  if ((field.display || field.mode) && /\\label\b/.test(value))
    throw Error('Enter the label in the Label field.');
  const old=field.display?.label??'';
  if (old===label) return;
  const {counts,uses,unsafe}=labelRefs.index(labelFiles());
  if (label && counts.has(label))
    throw Error('This label is already in use. Choose another label.');
  if (old && (uses.has(old) || unsafe.has(old)))
    throw Error('This equation is referenced in the text. Update those references before removing or renaming its label.');
}
function prepareFormula(field,value) {
  // Both preview and Apply can await the same verified render.
  const mode=field.mode;
  const {numbered,label,key}=formulaSettings(field);
  if (field.job?.value===value && field.job.key===key) return field.job;
  validateLabel(field,label,value);
  let {start,end,original,display}=field;
  const open=numbered?'\\begin{equation}':'\\[';
  const close=numbered?'\\end{equation}':'\\]';
  const tag=label?'\\label{'+label+'}':'';
  const newline=(original.match(/\r\n?|\n/)||doc.source.match(/\r\n?|\n/))?.[0]??'\n';
  let body=(mode?value.trim():value).replaceAll('\n',newline);
  let prefix='',suffix='';
  if (mode==='inline') {
    if (/[\r\n]/.test(body)) throw Error('Use one line for inline math.');
    prefix='\\(';
    suffix='\\)';
  } else if (mode==='display') {
    // Put the display on separate lines without creating blank paragraphs.
    const before=doc.source.slice(doc.source.lastIndexOf('\n',start-1)+1,start);
    prefix=(before.trim()?newline:'')+open+newline;
    suffix=newline+close+(/^[ \t]*(?:\r?\n|$)/.test(doc.source.slice(end))?'':newline);
    body+=tag;
  } else if (display) {
    // Preserve existing delimiter spelling and whitespace for label-only edits.
    const {left,right,before,after}=display;
    if (numbered!==display.numbered) {
      start-=left[0].length;
      end+=right[0].length;
      prefix=open+left[2];
      suffix=right[1]+close;
    }
    if (label===display.label) body=before+body+after;
    else if (before) body=tag+before.replace(/^\\label\s*\{[^{}]+\}/,'')+body;
    else body+=after.replace(/\\label\s*\{[^{}]+\}$/,'')+tag;
  }
  const inserted=prefix+body+suffix;
  const next=doc.source.slice(0,start)+inserted+doc.source.slice(end);
  const job={key,value,next,body,bodyStart:start+prefix.length,after:start+inserted.length,
             promise:typeset(next,field.revision+1)};
  field.job=job;
  return job;
}
function activeFormula(field) {
  return field===formulaEdit && formulaDialog.open && field.file===doc.name &&
    revision===field.revision && rendered===revision && !draft();
}
async function previewFormula(field) {
  if (!activeFormula(field) || field.busy || formulaInput.readOnly) return;
  const value=formulaInput.value, key=formulaSettings(field).key;
  const current=()=>value===formulaInput.value && key===formulaSettings(field).key;
  if (!value.trim()) return previewStatus(field.mode?'Enter a formula':'Enter a formula · Last preview shown');
  // Avoid sending unfinished groups to TeX during a pause mid-command.
  // Apply always runs the real compiler, even for nonstandard syntax.
  const braces=value.replace(/\\.|%[^\n]*/g,'').match(/[{}]/g)??[];
  if (braces.reduce((depth,ch)=>depth+(ch==='{'?1:-1),0)!==0)
    return previewStatus('Last preview · Waiting for matching braces');
  field.busy=true;
  try {
    const job=prepareFormula(field,value);
    const layout=await job.promise;
    if (!activeFormula(field) || !current()) return;
    const start=job.bodyStart+job.body.length-job.body.trimStart().length;
    const end=job.bodyStart+job.body.trimEnd().length;
    previewStatus(showFormulaPreview(layout,start,end)?'Live':'Last preview · Formula could not be located');
  } catch {
    if (activeFormula(field) && current()) {
      previewStatus('Last preview · Check the LaTeX');
      field.job=null;
    }
  } finally {
    field.busy=false;
    // If the debounce elapsed during a render, take only the newest draft.
    if (activeFormula(field) && !field.timer && !current()) previewFormula(field);
  }
}
formulaInput.oninput=()=>{
  const field=formulaEdit;
  clearTimeout(field.timer);
  $('formulaError').hidden=true;
  if (field.mode) $('formulaApply').disabled=!formulaInput.value.trim();
  previewStatus('Updating…');
  field.timer=setTimeout(()=>{
    field.timer=null;
    previewFormula(field);
  },150);
};

function bodyCaret({afterSelection=false}={}) {
  if (draft() || revision!==rendered) return notice('Apply source edits and wait for a live page first.');
  if (selection && afterSelection && !selection.safe)
    return notice('This selection crosses unmapped text. Click in a body paragraph to add a comment.');
  if (!doc.cursor || (selection && !afterSelection)) return notice('Click in body text to place the insertion point.');
  // A backward selection has its caret at the first letter. A comment
  // belongs after the selected text regardless of the drag direction.
  const at=selection?.b??doc.cursor.offset;
  if (usesProjectEngine()) {
    // Project hits identify the enclosing text, even on a mixed LaTeX line.
    const stop=selection?byOffset.get(at):currentStop();
    if (!stop?.g.body) return notice('Place the cursor in a body paragraph first.');
    return at;
  }
  const line=doc.source.slice(doc.source.lastIndexOf('\n',at-1)+1).split(/\r?\n/,1)[0];
  const prose=line.replace(/^\s*\\noindent\b/,'').replace(/\\\([^$%]*?\\\)|(?<!\\)\$[^$%]+\$/g,'')
                  .replace(/\(\\ref\{[A-Za-z0-9:._-]+\}\)|\\(?:eq)?ref\{[A-Za-z0-9:._-]+\}/g,'');
  if (!/^[A-Za-z0-9 .,!?:;/@+*=()-]+$/.test(prose)) return notice('Place the cursor in a body paragraph first.');
  return at;
}
$('insertFormula').onclick=()=>{
  const at=bodyCaret();
  if (at!=null) startFormula(at,at,'inline');
};
// Follow only the preamble inputs already present in this project. A package
// list may live in a shared setup file. Only add the setup in the root.
function ensurePackage(files,root,packageName,setup=['\\usepackage{'+packageName+'}']) {
  const source=files[root], code=citationCode(source);
  const begins=[...code.matchAll(/\\begin\s*\{document\}/g)];
  if (begins.length!==1) throw Error('Could not find a unique document preamble. Check the main LaTeX file.');
  const at=begins[0].index;
  const visited=new Set([root]), pending=[code.slice(0,at)];
  for (const preamble of pending) {
    const linked=[];
    for (const m of preamble.matchAll(/\\(usepackage|RequirePackage|LoadClass|documentclass)\s*(?:\[[^\]]*\]\s*)?\{([^{}]+)\}/g)) {
      if (['usepackage','RequirePackage'].includes(m[1]) &&
          m[2].split(',').some(pkg=>pkg.trim()===packageName)) return 0;
      if (typeof localPackageFiles==='function') linked.push(...localPackageFiles(m[1],m[2]));
    }
    for (const m of preamble.matchAll(/\\input\s*\{(?:\.\/)?([^{}]+)\}/g)) {
      linked.push(/\.(tex|sty|cls)$/.test(m[1])?m[1]:m[1]+'.tex');
    }
    for (const name of linked) {
      if (!visited.has(name) && Object.hasOwn(files,name)) {
        visited.add(name);
        pending.push(citationCode(files[name]));
      }
    }
  }
  const nl=source.match(/\r\n?|\n/)?.[0]??'\n';
  const line=setup.join(nl)+nl;
  files[root]=source.slice(0,at)+line+source.slice(at);
  return line.length;
}

// Anchor a LaTeX float at a file-local insertion point without changing
// the spaces or line endings in the surrounding sentence.
function floatInsertion(source,at,kind,content,caption,label) {
  const nl=source.match(/\r\n?|\n/)?.[0]??'\n';
  const left=source.slice(0,at), right=source.slice(at);
  const spaced=/\s$/.test(left);
  const before=/(?:^|[\r\n])[ \t]*$/.test(left)?'':(spaced?'':'%')+nl;
  const after=/^(?:[\r\n]|$)/.test(right)?'':(spaced || /^[ \t]/.test(right)?'':'%')+nl;
  let block=before+'\\begin{'+kind+'}[htbp]'+nl+'\\centering'+nl;
  let captionStart,captionEnd;
  function addCaption() {
    block+='\\caption{';
    captionStart=at+block.length;
    block+=caption.replaceAll('\n',nl);
    captionEnd=at+block.length;
    block+='}'+nl;
    if (label) block+='\\label{'+label+'}'+nl;
  }
  if (caption && kind==='table') {
    addCaption();
    block+='\\smallskip'+nl;
  }
  const bodyStart=at+block.length;
  block+=content.replaceAll('\n',nl)+nl;
  const bodyEnd=at+block.length;
  if (caption && kind==='figure') addCaption();
  block+='\\end{'+kind+'}'+after;
  return {next:left+block+right,bodyStart,bodyEnd,captionStart,captionEnd,after:at+block.length};
}
function floatCursor({next,after,layout},file) {
  const following=after+next.slice(after).match(/^[ \t]*/)[0].length;
  return layout.data.pages.some(p=>p.hits.some(b=>b[5]===file && b[0]===following))?{offset:after}:null;
}
let referenceTarget;
$('insertRef').onclick=()=>{
  const at=bodyCaret();
  if (at==null) return;
  const labels=new Map();
  const {counts}=labelRefs.index(labelFiles());
  const floats=new Map();
  for (const page of pageLayout.data.pages) {
    for (const [start,,,,,end,file] of page.equations) {
      const source=doc.project?doc.project.files[file]:doc.source;
      if (!source) continue;
      const info=displayInfo(start,end,source);
      if (info?.label && counts.get(info.label)===1) labels.set(info.label,'Equation');
    }
    // Only use labels directly attached to a mapped numbered caption.
    for (const [start,,,,,end,file,kind] of page.captions??[]) {
      if (kind!=='figure' && kind!=='table') continue;
      const source=doc.project?doc.project.files[file]:doc.source;
      if (!source) continue;
      if (!floats.has(file)) floats.set(file,captionFields.scan(source));
      const {label}=floats.get(file)(start,end,kind);
      if (label && counts.get(label)===1) labels.set(label,kind==='table'?'Table':'Figure');
    }
  }
  if (!labels.size) return notice('Give an equation, figure or table a label first.');
  referenceTarget={at,revision,file:doc.name,labels};
  $('refList').replaceChildren(...Array.from(labels,([label,kind])=>new Option(kind+' · '+label,label)));
  $('refDialog').showModal();
};
$('refDialog').onkeydown=e=>e.stopPropagation();
$('refCancel').onclick=()=>$('refDialog').close();
$('refDialog').onclose=focusPage;
$('refForm').onsubmit=e=>{
  e.preventDefault();
  $('refDialog').close();
  if (revision!==referenceTarget.revision || referenceTarget.file!==doc.name || draft()) return;
  const {at,labels}=referenceTarget;
  const left=doc.source.slice(0,at), right=doc.source.slice(at);
  const label=$('refList').value;
  if (!labels.has(label)) return;
  const kind=labels.get(label);
  const command=kind==='Equation'?'(\\ref{'+label+'})':kind+'~\\ref{'+label+'}';
  const ref=(/[A-Za-z0-9]$/.test(left)?' ':'')+command+
            (/^[A-Za-z0-9]/.test(right)?' ':'');
  const offset=at+ref.length;
  change(left+ref+right,positions.has(at)?{offset,awaitingLayout:true}:null);
};
$('numberEquation').onchange=$('equationLabel').oninput=()=>{
  updateNumberControls();
  formulaInput.oninput();
};
$('formulaMode').onchange=e=>{
  formulaEdit.mode=e.target.value;
  updateNumberControls();
  formulaInput.oninput();
  formulaInput.focus();
};
function openFormula(target) {
  if (target.dataset.file) {
    activateFile(target.dataset.file);
    if (doc.name!==target.dataset.file) return;
  }
  const start=Number(target.dataset.source), end=Number(target.dataset.end);
  if (!Number.isInteger(start) || !Number.isInteger(end) || start<0 || start>=end ||
      end>doc.source.length) return notice('No verified equation range. Use LaTeX source.');
  startFormula(start,end,null);
}
function startFormula(start,end,mode) {
  const display=mode?null:displayInfo(start,end);
  const original=display?.body??doc.source.slice(start,end);
  formulaEdit={revision,file:doc.name,start,end,original,mode,display};
  $('numberEquation').checked=!!display?.numbered;
  $('equationLabel').value=display?.label??'';
  $('numberEquation').disabled=$('equationLabel').disabled=false;
  updateNumberControls();
  $('formulaMode').hidden=!mode;
  $('formulaTitle').textContent=mode?'Insert equation':'Edit equation';
  for (const radio of $('formulaMode').querySelectorAll('input')) {
    radio.checked=radio.value===mode;
    radio.disabled=false;
  }
  formulaInput.placeholder=mode?'Enter a formula without delimiters':'';
  $('formulaPreview').replaceChildren();
  previewStatus(mode?'':showFormulaPreview(pageLayout,start,end)?'Live':'Preview unavailable');
  formulaInput.value=original;
  formulaInput.rows=Math.min(10,Math.max(3,formulaInput.value.split('\n').length+1));
  formulaInput.readOnly=false;
  $('formulaApply').disabled=!!mode;
  $('formulaApply').textContent=mode?'Insert':'Apply';
  $('formulaError').hidden=true;
  formulaDialog.showModal();
  formulaInput.focus();
  formulaInput.setSelectionRange(0,0);
}
$('formulaCancel').onclick=()=>formulaDialog.close();
formulaDialog.onclose=()=>{
  clearTimeout(formulaEdit?.timer);
  formulaEdit=null;
  $('hint').textContent=pageHint();
  focusPage();
};
formulaDialog.onkeydown=e=>{
  e.stopPropagation();
  if ((e.metaKey || e.ctrlKey) && e.key==='Enter') {
    e.preventDefault();
    $('formulaApply').click();
  }
};
$('formulaForm').onsubmit=async e=>{
  e.preventDefault();
  const field=formulaEdit, value=formulaInput.value, apply=$('formulaApply');
  if (!field || apply.disabled) return;
  const {original}=field;
  clearTimeout(field.timer);
  const settings=formulaSettings(field);
  const unchanged=!field.display || (field.display.numbered===settings.numbered && field.display.label===settings.label);
  if (unchanged && value===original.replace(/\r\n?/g,'\n')) return formulaDialog.close();
  $('formulaError').hidden=true;
  try {
    if (!value.trim()) throw Error('Enter a formula or cancel this edit.');
    if (!activeFormula(field)) throw Error('The document changed. Reopen the equation.');
    const {next,promise,after,bodyStart,body}=prepareFormula(field,value);
    for (const radio of $('formulaMode').querySelectorAll('input')) radio.disabled=true;
    $('numberEquation').disabled=$('equationLabel').disabled=true;
    apply.disabled=formulaInput.readOnly=true;
    apply.textContent='Typesetting…';
    // Keep the current source and undo stack intact until TeX accepts the edit.
    const prepared=await promise;
    if (field!==formulaEdit || !formulaDialog.open) return;
    if (!activeFormula(field)) throw Error('The document changed. Reopen the equation.');
    // Offsets are local to each source file. A sibling can have an equation
    // or a prose hit at the exact same offset as the proposed insertion.
    const mappedFile=usesProjectEngine(next)?field.file:undefined;
    if (field.mode && !prepared.data.pages.some(p=>p.equations.some(
        b=>b[6]===mappedFile && b[0]===bodyStart && b[5]===bodyStart+body.length))) {
      throw Error('Could not locate the new equation. Enter only the formula, without delimiters.');
    }
    // TeX may collapse a space immediately following the insertion.
    const following=after+next.slice(after).match(/^ */)[0].length;
    const cursor=field.mode && prepared.data.pages.some(p=>p.hits.some(([i,,,,,file])=>file===mappedFile && i===following))
      ? {offset:after} : null;
    formulaDialog.close();
    focusPage();
    change(next,cursor,doc.name,prepared);
  } catch (err) {
    if (field!==formulaEdit || !formulaDialog.open) return;
    field.job=null;
    previewStatus('Last preview · Check the LaTeX');
    $('formulaError').textContent=err.message;
    $('formulaError').hidden=false;
    $('numberEquation').disabled=$('equationLabel').disabled=false;
    apply.disabled=formulaInput.readOnly=false;
    for (const radio of $('formulaMode').querySelectorAll('input')) radio.disabled=false;
    apply.textContent=field.mode?'Insert':'Apply';
    formulaInput.focus();
  }
};
// The textarea normalizes CRLF and wraps long source lines independently of
// TeX. Measure the same text at its actual editing width, without changing
// the value, undo stack or focus. Paint a matching range in either focus
// state, including when WebKit suppresses the native selection.
const sourceMirror=$('sourceMirror');
let sourceMatch=null;
function clearSourceMatch() {
  if (!sourceMatch) return;
  // Escape or a click on the page must not leave a hidden replacement
  // range waiting for the next time the user tabs into the textarea.
  const {start,end}=sourceMatch;
  if (document.activeElement!==input && start!==end && input.selectionStart===start && input.selectionEnd===end) {
    const at=input.selectionDirection==='backward'?start:end;
    input.setSelectionRange(at,at);
  }
  sourceMatch=null;
  sourceMirror.replaceChildren();
  $('sourceEditor').classList.remove('blocked');
}
function revealSourceMatch() {
  if ($('sourcePanel').hidden || (!doc.cursor && !selection) || draft()) return;
  scrollLink.restore();
  const pos=o=>doc.source.slice(0,o).replace(/\r\n?/g,'\n').length;
  const start=pos(selection?.a??doc.cursor.offset), end=selection?pos(selection.b):start;
  const backward=selection && selection.from===selection.b;
  input.setSelectionRange(start,end,backward?'backward':'forward');
  mirrorSourceRange(start,end,true);
}
function mirrorSourceRange(start,end,center=false) {
  sourceMatch={start,end,backward:!!selection && selection.from===selection.b};
  $('sourceEditor').classList.toggle('blocked',selection?.safe===false);
  // An empty trailing line takes up space in a textarea, even at EOF.
  const mark=document.createElement('span'), text=input.value+(input.value.endsWith('\n')?'\u200b':'');
  if (start===end) {
    mark.className='sourceCaret';
    sourceMirror.replaceChildren(text,mark);
  } else {
    mark.className='sourceRange';
    mark.textContent=text.slice(start,end);
    sourceMirror.replaceChildren(text.slice(0,start),mark,text.slice(end));
  }
  layoutSourceMatch(center);
}
function layoutSourceMatch(center) {
  const mark=sourceMirror.firstElementChild;
  if (!mark) return;
  sourceMatch.width=input.clientWidth;
  sourceMatch.height=input.clientHeight;
  const bounds=sourceMirror.getBoundingClientRect();
  if (mark.classList.contains('sourceCaret')) {
    // Measure an intact text node. An inline caret can change where the
    // browser wraps a word, especially at the start of a continuation line.
    const range=document.createRange(), node=sourceMirror.firstChild;
    const at=sourceMatch.start;
    range.setStart(node,at);
    range.setEnd(node,at<node.length && node.data[at]!=='\n'?at+1:at);
    const rect=range.getBoundingClientRect();
    mark.style.left=rect.left-bounds.left+'px';
    mark.style.top=rect.top-bounds.top+sourceMirror.scrollTop+'px';
    mark.style.height=rect.height+'px';
  }
  if (center) {
    const box=mark.getBoundingClientRect();
    const top=box.top-bounds.top+sourceMirror.scrollTop;
    // For ranges taller than the editor, keep the moving end visible.
    let mid=top+box.height/2;
    if (box.height>input.clientHeight) mid=input.selectionDirection==='backward'?top:top+box.height;
    input.scrollTop=mid-input.clientHeight/2;
  }
  sourceMirror.scrollTop=input.scrollTop;
  scrollLink.remember();
}
// The panel lays out synchronously when opened. A delayed size notification
// for that same layout must not scroll back over a newer click or drag.
new ResizeObserver(()=>{
  if (!input.readOnly && sourceMatch && (input.clientWidth!==sourceMatch.width || input.clientHeight!==sourceMatch.height))
    layoutSourceMatch(true);
}).observe(input);
input.onscroll=()=>{sourceMirror.scrollTop=input.scrollTop;};

// Both maps and the textarea use UTF-16. Restore the extra code unit in
// each CRLF preceding an endpoint, including in files with mixed endings.
function fileRange(a,b) {
  if (doc.source.length!==input.textLength) {
    for (let i=doc.source.indexOf('\r\n');i>=0 && i<b;i=doc.source.indexOf('\r\n',i+2)) {
      if (i<a) a++;
      b++;
    }
  }
  return [a,b];
}
function sourceBoxes(a,b) {
  const boxes=[];
  // Build short runs from the selected glyphs only. A rectangle spanning
  // both endpoints can otherwise include a second column or a TeX expansion.
  let run;
  for (let i=a;i<b;i++) {
    const g=positions.get(i);
    if (!g) {
      if (!' \r\n'.includes(doc.source[i])) run=null;
      continue;
    }
    const line=byOffset.get(i).line;
    if (run && run.line===line && g.x>=run.x && g.x-run.right<g.bottom-g.y) {
      run.right=Math.max(run.right,g.right);
      run.y=Math.min(run.y,g.y);
      run.bottom=Math.max(run.bottom,g.bottom);
    } else {
      run={...g,line,offset:i};
      boxes.push(run);
    }
    i=g.end-1;
  }
  // Some regions have a verified range only for the entire object. Prefer
  // exact letters when a cell also provides character-level mapping.
  pageLayout.data.pages.forEach((p,i)=>{
    for (const kind of ['equations','references','citations','captions','cells','figures','comments']) {
      for (const [start,x,y,right,bottom,end,file] of p[kind]??[]) {
        if ((file??doc.name)!==doc.name || start>=b || end<=a || start===end) continue;
        if (kind==='cells') {
          let k=Math.max(a,start);
          while (k<Math.min(b,end) && !positions.has(k)) k++;
          if (k<Math.min(b,end)) continue;
        }
        boxes.push({p,page:pages.children[i],x,y,right,bottom,offset:start});
      }
    }
  });
  // A float may appear before or after the surrounding prose on the page.
  return boxes.sort((left,right)=>left.offset-right.offset);
}
function syncAfterRender() {
  if ($('sourcePanel').hidden || draft()) return;
  const {selectionStart:start,selectionEnd:end}=input;
  if (start!==end || document.activeElement===input) followSourceSelection();
  else if (document.activeElement===$('applySource')) {
    if (byOffset.has(fileRange(start,end)[0])) followSourceSelection();
  } else if (doc.cursor) revealSourceMatch();
}
function followSourceSelection() {
  if ($('sourcePanel').hidden || drag || rendered!==revision) return;
  const {selectionStart:start,selectionEnd:end,selectionDirection}=input;
  if (draft()) {
    $('hint').textContent='Apply source edits to match the cursor and selection to the page.';
    return;
  }
  // Ignore the selectionchange dispatched by revealSourceMatch. Never
  // write back to the textarea or move its viewport during a source drag.
  // Mac mouse selections can report "none" in both directions. The fixed
  // endpoint still tells us which end of a long selection to reveal.
  const backward=start!==end && (selectionDirection==='backward' ||
    (selectionDirection==='none' && sourceMatch?.end===end &&
     (sourceMatch.start!==start || sourceMatch.backward)));
  if (sourceMatch?.start===start && sourceMatch.end===end && sourceMatch.backward===backward) return;
  clearSelection();
  const [a,b]=fileRange(start,end);
  const safe=editableRange(a,b);
  preferredX=null;
  doc.cursor=safe?anchor(backward?a:b):null;
  paint();
  if (a===b) {
    if (doc.cursor) {
      mirrorSourceRange(start,end);
      revealPageMatch();
    } else $('hint').textContent='No matching insertion point on the page.';
    return;
  }
  const boxes=sourceBoxes(a,b);
  if (boxes.length) {
    selection={from:backward?b:a,a,b,safe};
    const marks=boxes.map(g=>markSelection(g,g.x,g.y,g.right-g.x,g.bottom-g.y));
    selection.activeMark=backward?marks[0]:marks.at(-1);
    revealPageMatch();
    $('hint').textContent=safe?'Selected in LaTeX source.':'Showing the visible parts. Edit this range in LaTeX source.';
  } else {
    $('hint').textContent='No matching text on the page for this selection.';
  }
  mirrorSourceRange(start,end);
}
// WebKit can notify the document or the control. Ignore notifications
// caused by assigning a range from the page or browsing another file.
function sourceSelectionChanged() {
  if (document.activeElement===input && !input.readOnly) followSourceSelection();
}
input.addEventListener('select',sourceSelectionChanged);
input.addEventListener('selectionchange',sourceSelectionChanged);
document.addEventListener('selectionchange',sourceSelectionChanged);
let sourcePointer=null, sourceFrame=0;
input.addEventListener('pointerdown',e=>{
  if (e.isPrimary && e.button===0 && e.offsetX<input.clientWidth && !input.readOnly)
    sourcePointer=e.pointerId;
});
function finishSourceSelection() {
  // Wait for the native control to finish updating, even if the final
  // range equals an earlier one now scrolled out of view.
  cancelAnimationFrame(sourceFrame);
  sourceFrame=requestAnimationFrame(()=>{
    if (document.activeElement!==input || input.readOnly || drag || sourcePointer!==null ||
        $('sourcePanel').hidden || draft() || revision!==rendered) return;
    followSourceSelection();
    if (sourceMatch && (selection || doc.cursor)) revealPageMatch();
  });
}
for (const event of ['pointerup','pointercancel']) {
  window.addEventListener(event,e=>{
    if (sourcePointer!==e.pointerId) return;
    sourcePointer=null;
    if (event==='pointerup') finishSourceSelection();
  },true);
}
window.addEventListener('blur',()=>{sourcePointer=null;});
input.addEventListener('click',finishSourceSelection);
input.addEventListener('keyup',e=>{
  if (arrows.has(e.key) || ['Home','End','PageUp','PageDown'].includes(e.key)) finishSourceSelection();
});
function panel(open) {
  if (!open && draft() && !confirm('Discard unapplied source edits?')) return;
  if (!open && $('findScope')?.value==='source') window.documentFind?.dismiss();
  scrollLink.restore();
  $('sourcePanel').hidden=!open;
  $('sourceToggle').setAttribute('aria-pressed',open);
  if (input.value!==doc.source.replace(/\r\n?/g,'\n')) input.value=doc.source;
  controls();
  if (open) {
    input.focus({preventScroll:true});
    revealSourceMatch();
  } else {
    clearSourceMatch();
    scrollLink.reset();
    canvas.focus({preventScroll:true});
    if (!selection) $('hint').textContent=pageHint();
  }
  resize();
  if (!open && !selection) paint();
}
input.oninput=()=>{
  window.documentFind?.dismiss();
  if (sourceMatch) clearSelection();
  if (draft()) pages.querySelector('.caret')?.remove();
  controls();
};
$('sourceToggle').onclick=()=>panel($('sourcePanel').hidden);
$('cancel').onclick=()=>panel(false);
$('applySource').onclick=()=>{
  if (draft()) {
    const source=doc.source.includes('\r\n') ? input.value.replace(/\n/g,'\r\n') : input.value;
    change(source);
  } else if (revision!==rendered && !inFlight) render();
};
function download(blob,name,projectRoot) {
  name=name.split('/').pop();
  if (window.pageTeXDesktop) return window.pageTeXDesktop.save(blob,name,projectRoot);
  const a=document.createElement('a');
  a.href=URL.createObjectURL(blob);
  a.download=name;
  a.click();
  setTimeout(()=>URL.revokeObjectURL(a.href),10000);
  return true;
}
$('saveTex').onclick=async()=>{
  // A Mac save panel may be cancelled. Mark only the snapshot that made
  // it to disk as saved, even when the document changed during the export.
  const {project,source,name}=doc;
  try {
    if (project) {
      const res=await post('/archive',source,revision);
      if (res.headers.get('Content-Type')!=='application/zip') throw Error((await res.json()).error);
      if (!await download(await res.blob(),project.root.replace(/\.tex$/i,'.zip'),project.root)) return;
    } else if (!await download(new Blob([source],{type:'text/plain;charset=utf-8'}),name)) return;
    saved=project?.files??source;
    controls();
  } catch (err) {notice(err.message);}
};
$('savePdf').onclick=async()=>{
  const r=revision,name=doc.project?.root??doc.name;
  exporting=true;
  $('savePdf').textContent='Exporting…';
  controls();
  try {
    const res=await post('/pdf',doc.source,r);
    if (res.headers.get('Content-Type')!=='application/pdf') throw Error((await res.json()).error);
    await download(await res.blob(),name.replace(/\.tex$/i,'')+'.pdf');
  } catch(e) { notice(e.message); }
  finally { exporting=false; $('savePdf').textContent='Export PDF'; controls(); }
};
$('reset').onclick=()=>{
  if (!draft() && sample) change(sample,null,'sample.tex',undefined,null);
};
function activateFile(name) {
  scrollLink.restore();
  if (!doc.project || doc.name===name) return;
  if (draft() || !Object.hasOwn(doc.project.files,name) || !/\.(tex|bib)$/.test(name)) return;
  clearSelection();
  pendingKeys.length=0;
  preferredX=null;
  doc={...doc,name,source:doc.project.files[name],cursor:null};
  indexLines();
  paint();
  input.value=doc.source;
  scrollLink.remember();
  controls();
}
$('projectFile').onchange=e=>activateFile(e.target.value);

// Browser folder inputs include the picked folder's own name. Keep the rest
// of the path verbatim, even for two chapters with the same basename.
function projectName(file) {
  if (file.projectPath) return file.projectPath; // Verified desktop reopen.
  if (!file.webkitRelativePath) return file.name;
  const [folder,...parts]=file.webkitRelativePath.split('/');
  if (!folder || parts.at(-1)!==file.name) throw Error('Incomplete project path for '+file.name);
  return parts.join('/');
}
function validateProjectPaths(paths) {
  const seen=new Map();
  for (const path of paths) {
    const parts=path.split('/');
    let key='';
    for (const [i,part] of parts.entries()) {
      const folded=part.normalize('NFD').toUpperCase().toLowerCase();
      if (!part || /[\\:\p{Cc}\p{Cf}\p{Cs}]|[ .]$/u.test(part) ||
          ['.git','git~1','.gitmodules'].includes(folded))
        throw Error('Unsupported project path: '+path);
      key+='/'+folded;
      const directory=i<parts.length-1;
      if (seen.has(key) && (!directory || seen.get(key)!==part))
        throw Error('Conflicting file or folder name: '+path);
      seen.set(key,directory?part:null);
    }
  }
}
function dependencies(source,available,graphics,images) {
  const names=new Set();
  const code=source.replace(/(?<!\\)%[^\r\n]*/g,'');
  // TeX resolves literal file references from the project directory, even
  // inside included chapters. Never fall back to a basename search.
  for (const paths of code.matchAll(/\\graphicspath\s*\{((?:\s*\{[^{}\\]+\}\s*)+)\}/g)) {
    for (const entry of paths[1].matchAll(/\{([^{}]+)\/\}/g)) {
      const dir=entry[1].replace(/^\.\//,'');
      if (dir!=='.') {
        validateProjectPaths([dir]);
        graphics.add(dir+'/');
      }
    }
  }
  for (const m of code.matchAll(/\\input\b\s+(?:"([^"]+)"|([^\s{}%\\]+))/g)) {
    const name=(m[1]||m[2]).replace(/^\.\//,'');
    if (!name.includes('#')) names.add(/\.(tex|sty|cls)$/.test(name)?name:name+'.tex');
  }
  for (const m of code.matchAll(/\\(input|include|includegraphics)\s*\*?\s*(?:\[[^\]]*\]\s*)?\{([^{}]+)\}/g)) {
    const name=m[2].replace(/^\.\//,'');
    if (name.includes('\\')) continue;
    if (m[1]==='includegraphics') {
      images.add(name);
    } else {
      names.add(/\.(tex|sty|cls)$/.test(name)?name:name+'.tex');
    }
  }
  const extensions={bibliography:'.bib',bibliographystyle:'.bst',documentclass:'.cls',LoadClass:'.cls',
                    usepackage:'.sty',RequirePackage:'.sty'};
  for (const m of code.matchAll(/\\(bibliography|bibliographystyle|documentclass|LoadClass|usepackage|RequirePackage)\s*(?:\[[^\]]*\]\s*)?\{([^{}]+)\}/g)) {
    const ext=extensions[m[1]];
    for (const raw of m[2].split(',')) {
      const base=raw.trim().replace(/^\.\//,'');
      if (!base || base.includes('\\')) continue;
      const name=base.endsWith(ext)?base:base+ext;
      // TeX Live supplies standard styles. An explicit directory or an
      // existing project file denotes a local dependency.
      if (ext==='.bib' || raw.includes('/') || available.has(name)) names.add(name);
    }
  }
  return names;
}
let pendingMain=null, openingFile=false;
const projectLimit=11000000;
function encodeAsset(bytes) {
  let binary='';
  for (let i=0;i<bytes.length;i+=8192) binary+=String.fromCharCode(...bytes.subarray(i,i+8192));
  return btoa(binary);
}
async function readProject(main,selected,{reopening=false,archive=false,folder=false}={}) {
  const available=new Map(selected.map(f=>[projectName(f),f]));
  if (available.size!==selected.length) throw Error('Choose the project folder to distinguish files with the same name.');
  let root=projectName(main);
  if (folder) {
    // The first selection authorizes the main file. The second supplies
    // paths. Do not silently select another file named main.tex.
    const candidates=selected.filter(f=>f.name===main.name && f.size===main.size && f.lastModified===main.lastModified);
    if (candidates.length!==1) throw Error('Choose the project folder containing the selected '+main.name+' or reopen the main file.');
    root=projectName(candidates[0]);
  }
  available.set(root,main);
  // Preserve every file in a saved project, even a linked bibliography or
  // image which the current source no longer references.
  const files=Object.create(null), missing=[], queue=new Set(archive?available.keys():[root]);
  const hashes=!reopening && window.pageTeXDesktop?.remember ? Object.create(null) : null;
  const graphics=new Set(), images=new Set();
  function* inputs() {
    // Iterating this Set also visits dependencies added by each source.
    // A later style or preamble may supply a graphicspath for an earlier
    // chapter, so resolve image names only after all source inputs.
    yield* queue;
    for (const name of images) {
      const options=/\.(pdf|png|jpe?g)$/.test(name)?[name]:['pdf','png','jpg','jpeg'].map(ext=>name+'.'+ext);
      const matches=['',...graphics].flatMap(dir=>options.map(candidate=>dir+candidate)).filter(n=>available.has(n));
      if (matches.length>1) throw Error('More than one image matches '+name+'. Specify the full path and extension in LaTeX source.');
      const path=matches[0]??name;
      if (!queue.has(path)) { queue.add(path); yield path; }
    }
  }
  let size=0;
  for (const name of inputs()) {
    validateProjectPaths([name]);
    const file=available.get(name);
    if (!file) { missing.push(name); continue; }
    if ((size+=file.size)>projectLimit) throw Error('Adding '+name+' exceeds the local import limit of 11 MB.');
    const bytes=await file.arrayBuffer();
    if (hashes) hashes[name]=encodeAsset(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)));
    if (/\.(tex|bib|bst|sty|cls)$/.test(name)) {
      files[name]=new TextDecoder('utf-8',{fatal:true,ignoreBOM:true}).decode(bytes);
      if (!archive && /\.(tex|sty|cls)$/.test(name))
        for (const dep of dependencies(files[name],available,graphics,images)) queue.add(dep);
    } else if (/\.(pdf|png|jpe?g)$/.test(name)) {
      files[name]=encodeAsset(new Uint8Array(bytes));
    } else throw Error('Unsupported project file: '+name);
  }
  validateProjectPaths(queue);
  if (reopening && (revision || draft() || openingFile)) return;
  if (missing.length) {
    if (reopening) throw Error('Missing project files for '+main.name+'.');
    pendingMain=main;
    $('missingFiles').textContent=main.name+' needs '+missing.join(', ')+'.';
    $('folderDialog').showModal();
    return;
  }
  if (draft()) return notice('Apply or close your source draft first.');
  pendingMain=null;
  const project=archive || queue.size>1 || root.includes('/')?{root,files}:null;
  const source=files[root];
  if (hashes) await window.pageTeXDesktop.remember(root,hashes);
  saved=project?.files??source;
  if (reopening) {
    // There is no previous document to undo back to on a fresh launch.
    doc={source,name:root,project,cursor:null};
    revision++;
    input.value=source;
    status('busy','Typesetting…');
    render();
  } else {
    change(source,null,root,undefined,project);
  }
  controls();
}
$('folderCancel').onclick=()=>$('folderDialog').close();
$('chooseFolder').onclick=()=>{
  $('folderDialog').close();
  $('folderInput').click();
};
$('folderInput').onchange=async e=>{
  const files=[...e.target.files];
  e.target.value='';
  if (!pendingMain || !files.length) return;
  openingFile=true;
  try {await readProject(pendingMain,files,{folder:true});} catch(err) {notice(err.message,true);}
  finally {openingFile=false;}
};
$('openTex').onclick=()=>{
  if (draft()) return notice('Apply or close your source draft first.');
  $('openUnsaved').hidden=saved===(doc.project?.files??doc.source);
  $('trustDialog').showModal();
};
$('openCancel').onclick=()=>$('trustDialog').close();
$('chooseFiles').onclick=()=>{
  // Open the picker directly from a user gesture, even in a web view that
  // suppresses window.confirm or expires the original click during a prompt.
  $('trustDialog').close();
  $('openFile').click();
};
$('openFile').onchange=async e=>{
  const files=[...e.target.files];
  e.target.value='';
  if (!files.length) return;
  if (files.length===1 && /\.bib$/i.test(files[0].name)) return referenceLibrary.openFile(files[0]);
  openingFile=true;
  try {
    let main=files[0];
    if (files.length>1) {
      const roots=[];
      for (const f of files) {
        if (f.name.endsWith('.tex') && /(?:^|\n)\s*\\documentclass\b/.test(await f.slice(0,65536).text())) roots.push(f);
      }
      if (roots.length!==1) throw Error('Select the main .tex file first, then choose its project folder.');
      main=roots[0];
    }
    if (!main.name.endsWith('.tex')) throw Error('Open the main .tex file. Use Cite to link a .bib file.');
    await readProject(main,files);
  } catch(err) {notice(err.message,true);}
};
$('highlight').onclick=()=>{
  const on=pages.classList.toggle('show');
  $('highlight').setAttribute('aria-pressed',on);
  $('hint').textContent=on?'Click any green word and type.':pageHint();
};
const zoomPicker=$('zoom'), standardWidth=820;
let canvasWidth,canvasHeight;
function fitPercent() {
  return Math.round(canvas.clientWidth*100/standardWidth);
}
function resize() {
  canvasWidth=canvas.clientWidth;
  canvasHeight=canvas.clientHeight;
  if (!canvasWidth) return;
  const fit=zoomPicker.value==='width';
  const width=fit?canvasWidth:Math.round(standardWidth*Number(zoomPicker.value)/100);
  zoomPicker.title=fit?'Page Width ('+fitPercent()+'%)':'Zoom';
  // Anchor the same point on the visible sheet. The gaps between sheets
  // do not scale, and an old insertion point may be many pages away.
  const center=canvas.scrollTop+canvasHeight/2;
  const sheet=canvas.scrollTop>0 && width!==pages.offsetWidth &&
    Array.from(pages.children).find(page=>page.offsetTop+page.offsetHeight>=center);
  const fraction=sheet && (center-sheet.offsetTop)/sheet.offsetHeight;
  const caret=pages.querySelector('.caret')?.getBoundingClientRect();
  const view=canvas.getBoundingClientRect();
  const visible=caret && caret.bottom>=view.top && caret.top<=view.bottom;
  pages.style.width=width+'px';
  if (sheet) canvas.scrollTop=sheet.offsetTop+fraction*sheet.offsetHeight-canvas.clientHeight/2;
  if (fit) canvas.scrollLeft=0;
  if (selection || visible) revealPageMatch();
  else if (!$('sourcePanel').hidden) scrollLink.remember();
}
function revealPageMatch() {
  if (!input.readOnly) revealPagePosition();
  if (!$('sourcePanel').hidden) scrollLink.remember();
}
function revealPagePosition() {
  if (drag) return;
  if (!selection) {
    const caret=doc.cursor && pages.querySelector('.caret');
    if (!caret) return;
    const box=caret.getBoundingClientRect(), view=canvas.getBoundingClientRect();
    if (box.top<view.top || box.bottom>view.top+canvas.clientHeight || box.left<view.left || box.right>view.right)
      caret.scrollIntoView({block:'center',inline:'nearest'});
    return;
  }
  const marks=pages.querySelectorAll('.selection');
  if (!marks.length) return;
  const first=marks[0], last=marks[marks.length-1];
  const active=selection.activeMark??(selection.from===selection.a?last:first);
  active.scrollIntoView({block:'nearest',inline:'nearest'});
  let top=Infinity,bottom=-Infinity;
  for (const mark of marks) {
    const rect=mark.getBoundingClientRect();
    top=Math.min(top,rect.top);
    bottom=Math.max(bottom,rect.bottom);
    if (bottom-top>canvas.clientHeight) return;
  }
  canvas.scrollTop+=(top+bottom-canvas.clientHeight)/2-canvas.getBoundingClientRect().top;
}
function setZoom(value) {
  window.referencePreview?.dismiss();
  // A step from Page Width can land between the standard percentages.
  zoomPicker.querySelector('[data-step]')?.remove();
  const presets=Array.from(zoomPicker.options);
  if (!presets.some(option=>option.value===value)) {
    const option=new Option(value+'%',value);
    option.dataset.step='';
    zoomPicker.add(option,presets.find(item=>Number(item.value)>Number(value))??null);
  }
  zoomPicker.value=value;
  resize();
  if ($('sourcePanel').hidden) focusPage();
}
function zoomBy(delta) {
  const fit=fitPercent(), percent=zoomPicker.value==='width'?fit:Number(zoomPicker.value);
  // Even a very wide display can start above 200%. Never reverse a step.
  const limit=Math.max(200,fit*2);
  if (delta>0 && percent>=limit || delta<0 && percent<=10) return;
  const next=delta>0?Math.min(percent+delta,limit):Math.max(10,percent+delta);
  setZoom(String(next));
}
$('minus').onclick=()=>zoomBy(-10);
$('plus').onclick=()=>zoomBy(10);
zoomPicker.onchange=()=>setZoom(zoomPicker.value);
new ResizeObserver(()=>{
  if (canvas.clientWidth!==canvasWidth || canvas.clientHeight!==canvasHeight) resize();
}).observe(canvas);
for (const id of ['highlight','undo','redo','reset']) {
  $(id).addEventListener('click',()=>{
    if ($('sourcePanel').hidden) canvas.focus({preventScroll:true});
  });
}
document.addEventListener('keydown',e=>{
  if (!e.metaKey && !e.ctrlKey) return;
  if (e.target===$('findQuery') || e.target===$('replaceQuery')) return;
  if (e.key.toLowerCase()==='s') {e.preventDefault();$('saveTex').click();}
  if (e.target===input && e.key==='Enter') {e.preventDefault();$('applySource').click();}
  if (e.target!==input && e.key.toLowerCase()==='z') {e.preventDefault();(e.shiftKey?redo:undo)();}
});
window.addEventListener('beforeunload',e=>{
  if (saved!==(doc.project?.files??doc.source) || draft() || formulaDialog.open ||
      $('captionDialog').open || $('figureDialog').open || $('tableDialog').open || $('commentDialog').open ||
      $('libraryDialog').open && $('libraryDialog').dataset.dirty==='true') {e.preventDefault();e.returnValue='';}
});
// The Mac bridge is installed at document end. Wait for it before choosing
// the initial document, and keep the example available for Reset sample.
window.addEventListener('load',async()=>{
  if (window.localProject) {
    try { await window.localProject.reopen(); }
    catch (err) { status('error','Could not open project'); notice(err.message,true); }
    return;
  }
  const example=fetch('/sample.tex',{signal:AbortSignal.timeout(10000)})
    .then(r=>r.ok?r.text():null).catch(()=>null);
  let warning='';
  try {
    const last=await window.pageTeXDesktop?.reopen?.();
    if (last && !revision && !draft() && !openingFile)
      await readProject(last.main,last.files,{reopening:true,archive:last.archive});
  } catch (err) {
    warning=(err.message || 'Couldn’t reopen the last document.')+' Choose Open to select your LaTeX file again.';
  }
  const s=await example;
  if (s?.trim()) sample=s;
  if (revision || draft()) return controls();
  if (!sample) {
    status('error','Sample unavailable');
    return notice(warning || 'Couldn’t load the sample. Choose Open to select a LaTeX file.',true);
  }
  saved=doc.source=sample;
  input.value=sample;
  if (warning && !openingFile) notice(warning,true);
  render();
});

// Named styles are ordinary LaTeX environments. Only manage definitions
// that round-trip exactly, so manual customizations remain untouched.
const alignCommands={justify:'',left:'\\raggedright',right:'\\raggedleft',center:'\\centering'};
const styleFields=['Name','Font','Size','Align','Before','After'];
const defaults=['','rm','11','justify','0','0'];
// An existing environment's name is part of the author's source. Never
// rename it on load or when the author changes the style's attributes.
const styleId=(name,prefix='InSituTeX')=>prefix+name.replaceAll(' ','');
function definition(id,[name,font,size,align,before,after]) {
  return '\\newenvironment{'+id+'}{\\par\\vspace{'+before+'pt}\\'+font+
    'family\\fontsize{'+size+'pt}{'+Math.round(Number(size)*12)/10+'pt}\\selectfont'+alignCommands[align]+
    '}{\\par\\vspace{'+after+'pt}}% '+name;
}
function readStyle(line) {
  const m=line.match(/^\\newenvironment\{(InSituTeX|PageTeX)\w+\}\{\\par\\vspace\{([\d.]+)pt\}\\(rm|sf|tt)family\\fontsize\{([\d.]+)pt\}\{[\d.]+pt\}\\selectfont(\\[a-z]+)?\}\{\\par\\vspace\{([\d.]+)pt\}\}% ([A-Za-z][A-Za-z0-9 ]{0,35})$/);
  if (!m) return;
  const [,prefix,before,font,size,command,after,name]=m;
  const align=Object.keys(alignCommands).find(k=>alignCommands[k]===(command||''));
  const values=[name,font,size,align,before,after], id=styleId(name,prefix);
  if (align && definition(id,values)===line) return {id,values};
}
function styleLines(source) {
  const rows=source.split(/\r\n?|\n/), offsets=[0];
  for (const m of source.matchAll(/\r\n?|\n/g)) offsets.push(m.index+m[0].length);
  return {rows,offsets,nl:source.match(/\r\n?|\n/)?.[0]??'\n'};
}
function styleProse(line) {
  // Recognize complete lines of prose with simple inline content. Only
  // inspect a copy. The original lines and all their markup stay intact.
  if (!line?.trim() || /\\(?:begin|end|input|include|par)\b/.test(line)) return false;
  const text=line.replace(/^\s*\\noindent\b/,'')
    .replace(/\\[%&#_{}$]/g,'x')
    .replace(/\\\([^$%]*?\\\)|\$[^$%]+\$/g,'x')
    .replace(/\\(?:(?:cite[tp]?|(?:eq|page|auto)?ref|[cC]ref)\*?(?:\[[^\[\]%]*\]){0,2}|citenum)\s*\{[^{}%]+\}/g,'x')
    .replace(/\\(?:emph|text(?:bf|it|tt|rm|sf|normal))\{[^\\{}%$]*\}/g,'x');
  return !/[\\{}$%#&^_]/.test(text);
}
function styleTargets({rows,offsets},begin,end,styles) {
  // Only wrap whole top-level paragraphs. A display, list or an unknown
  // command is never taken to be the end of a paragraph.
  const blocks=[];
  let depth=0;
  const boundary=(i,step)=>{
    // A comment alone does not separate paragraphs.
    while (i>begin && i<end && /^\s*%/.test(rows[i])) i+=step;
    if (i===begin || i===end || !rows[i].trim()) return true;
    if (step<0 && /^\\(?:InSituTeX|PageTeX)EndHeading$/.test(rows[i])) return true;
    if (step>0 && /^\\(?:InSituTeX|PageTeX)UseHeading\{/.test(rows[i])) return true;
    if (/^\s*\\(?:(?:sub)*section\*?|chapter\*?|input|include)\{[^{}%]*\}(?:\s*\\label\{[^{}%]+\})?\s*(?:%.*)?$/.test(rows[i])) return true;
    return step<0 ?
      /^\s*\\(?:maketitle|bigtitle\{[^{}%]*\}|end\{(?:proof|theorem|lemma|prop|cor)\})\s*(?:%.*)?$/.test(rows[i]) :
      /^\s*\\begin\{(?:proof|theorem|lemma|prop|cor)\}/.test(rows[i]);
  };
  const prose=i=>i<end && styleProse(rows[i]);
  for (let i=begin+1;i<end;i++) {
    const id=rows[i].match(/^\\begin\{((?:InSituTeX|PageTeX)\w+)\}$/)?.[1];
    const styled=id && styles.has(id);
    const first=styled?i+1:i;
    if (!depth && prose(first) && boundary(i-1,-1)) {
      let last=first;
      while (prose(last+1)) last++;
      const tail=styled?last+1:last;
      if ((!styled || rows[tail]==='\\end{'+id+'}') && boundary(tail+1,1)) {
        blocks.push({id,head:i,tail,start:offsets[first],stop:offsets[last]+rows[last].length});
        i=tail;
        continue;
      }
    }
    for (const token of rows[i].match(/\\(?:begin|end)\{[^{}]*\}|\\.|%.*|[{}]/g)||[]) {
      if (token==='}' || token.startsWith('\\end')) depth--;
      if (token==='{' || token.startsWith('\\begin')) depth++;
      if (depth<0) return [];
    }
  }
  const a=selection?.a??doc.cursor?.offset, b=selection?.b??a;
  const at=n=>blocks.findIndex(p=>p.start<=n && n<=p.stop);
  const targets=at(a)<0 || at(b)<0 ? [] : blocks.slice(at(a),at(b)+1);
  for (let i=1;i<targets.length;i++) {
    if (rows.slice(targets[i-1].tail+1,targets[i].head).some(line=>line.trim())) {
      targets.length=0;
      break;
    }
  }
  return targets;
}
function styleContext() {
  const root=doc.project?.root??doc.name;
  const main=styleLines(doc.project?.files[root]??doc.source);
  const begin=main.rows.findIndex(s=>/^\s*\\begin\{document\}\s*(?:%.*)?$/.test(s));
  const end=main.rows.findIndex(s=>/^\s*\\end\{document\}\s*(?:%.*)?$/.test(s));
  if (begin<0 || end<=begin || main.rows.some((s,i)=>i!==begin && /^\s*\\begin\{document\}/.test(s))) return;
  const styles=new Map();
  for (let i=0;i<begin;i++) {
    const style=readStyle(main.rows[i]);
    if (style) styles.set(style.id,{values:style.values,i});
  }
  const active=root===doc.name?main:styleLines(doc.source);
  let heading,targets=[];
  if (doc.cursor && doc.name.endsWith('.tex')) {
    const bounds=[active,active===main?begin:-1,active===main?end:active.rows.length,styles];
    heading=headingTarget(...bounds);
    targets=heading?[heading]:styleTargets(...bounds);
  }
  return {styles,targets,heading,main,active,root,begin,revision,file:doc.name};
}
const styleDialog=$('styleDialog'), styleList=$('styleList');
let context;
function styleOptions() {
  const {styles,targets,heading}=context;
  const savedStyle=styles.get(styleList.value);
  const title=heading?.type!=='Heading';
  const name=title?'Title':heading.kind==='section'?'Section heading':'Subsection heading';
  const size=title?'22':heading.kind==='section'?'16':'14';
  const values=savedStyle?.values??(heading?['','rm',size,title?'center':'left','0','0']:defaults);
  $('styleTitle').textContent=heading?name+' style':'Paragraph styles';
  styleFields.forEach((key,i)=>$('style'+key).value=values[i]);
  $('styleName').readOnly=!!savedStyle;
  $('styleSave').textContent=savedStyle?'Update all':'Save';
  $('styleApply').textContent=savedStyle?'Apply':'Save & apply';
  $('styleApply').disabled=!targets.length;
  $('styleRemove').hidden=!targets.some(p=>p.id);
  $('styleError').hidden=true;
  const where=doc.project?' in '+doc.name:'';
  const scope=heading?'Applies to this '+name.toLowerCase()+where+'. ':
    targets.length?'Applies to '+targets.length+' paragraph'+(targets.length===1?'':'s')+where+'. ':
    'Choose a title, section or subsection heading, or complete body paragraphs. ';
  $('styleHelp').textContent=scope+(savedStyle?
    'Changing these settings updates every use of this style.':'Styles are saved in '+context.root+'.');
}
styleList.onchange=styleOptions;
$('styles').onclick=()=>{
  if (draft() || revision!==rendered) return notice('Apply source edits and wait for a live page first.');
  context=styleContext();
  if (!context) return notice('Styles require document boundaries on separate lines.');
  styleList.replaceChildren(new Option('＋ New style',''));
  for (const [id,v] of context.styles) styleList.add(new Option(v.values[0],id));
  styleList.value=context.targets[0]?.id||'';
  styleOptions();
  styleDialog.showModal();
  if (!styleList.value) $('styleName').focus();
};
$('styleClose').onclick=()=>styleDialog.close();
styleDialog.onclose=()=>{
  context=null;
  styleBusy(false);
  focusPage();
};
styleDialog.addEventListener('keydown',e=>e.stopPropagation());
function styleBusy(busy) {
  for (const el of $('styleForm').elements) {
    if (el!==$('styleClose')) el.disabled=busy;
  }
  if (busy) $('styleHelp').textContent='Typesetting…';
}
function styleChanges(action) {
  const {main,active,root,file,styles,targets,begin}=context;
  const values=styleFields.map(k=>{
    const field=$('style'+k);
    return field.type==='number'?String(field.valueAsNumber):field.value.trim();
  });
  const existing=styles.get(styleList.value);
  const id=existing?styleList.value:styleId(values[0]);
  const files={...(doc.project?.files??{[root]:doc.source})};
  const patches=[];
  if (action!=='clear') {
    const used=new RegExp(id+'(?![A-Za-z0-9])');
    if (!existing && (styles.has(styleId(values[0],'PageTeX')) ||
        /^InSituTeX(?:Use(?:Title|BigTitle|Heading)|EndHeading)$/.test(id) ||
        Object.entries(files).some(([name,s])=>name.endsWith('.tex') && used.test(s))))
      throw Error('That name is already used. Choose it above or enter another name.');
    const start=main.offsets[existing?.i??begin];
    const end=existing?start+main.rows[existing.i].length:start;
    patches.push({name:root,start,end,text:definition(id,values)+(existing?'':main.nl)});
  }
  if (action!=='save' && context.heading) {
    headingPatches(context,files,id,action==='clear',patches);
  } else if (action!=='save') {
    for (const p of targets) {
      if (action==='clear' ? !p.id : p.id===id) continue;
      // Own the line breaks inside the wrapper, so clearing a style also
      // restores files without a final newline. Never rewrite the body.
      patches.push({name:file,start:active.offsets[p.head],end:p.start,
                    text:action==='clear'?'':'\\begin{'+id+'}'+active.nl});
      patches.push({name:file,start:p.stop,end:active.offsets[p.tail]+active.rows[p.tail].length,
                    text:action==='clear'?'':active.nl+'\\end{'+id+'}',closing:true});
    }
  }
  const at=doc.cursor?.offset;
  let offset=at, changed=false;
  for (const {name,start,end,text,closing} of patches.sort((a,b)=>b.start-a.start)) {
    const source=files[name];
    if (source.slice(start,end)===text) continue;
    files[name]=source.slice(0,start)+text+source.slice(end);
    changed=true;
    if (name===file && (start<at || (start===at && !closing))) offset+=text.length-(end-start);
  }
  if (!changed) return;
  const cursor=offset==null?null:{offset,start:offset,end:offset,awaitingLayout:true};
  return {source:files[file],cursor,project:doc.project?{...doc.project,files}:null};
}
async function commitStyle(action) {
  const field=context;
  const current=()=>field===context && styleDialog.open && revision===field.revision &&
    doc.name===field.file && !draft();
  if (!current() || field.busy) return;
  const help=$('styleHelp').textContent;
  $('styleError').hidden=true;
  try {
    const next=styleChanges(action);
    if (!next) return styleDialog.close();
    // A definition and its first use may be in different files. Compile
    // both together before publishing one revision and one undo entry.
    let layout;
    if (next.project || field.heading || /\\(?:InSituTeX|PageTeX)Use/.test(doc.source)) {
      field.busy=true;
      styleBusy(true);
      layout=await typeset(next.source,revision+1,next.project);
      if (!current()) return;
      if (field.heading) {
        // Style patches never touch the heading text. Require a verified
        // target in the shifted argument so the user can style it again.
        const shift=next.cursor.offset-doc.cursor.offset;
        const {start,stop}=field.heading;
        if (!layout.data.pages.some(p=>p.hits.some(([offset,,,,,file])=>
            (file??doc.name)===field.file && offset>=start+shift && offset<stop+shift)))
          throw Error('The heading could not be located after typesetting. Try another style or use LaTeX source.');
      }
    }
    styleDialog.close();
    change(next.source,next.cursor,field.file,layout,next.project);
  } catch (err) {
    if (!current()) return;
    field.busy=false;
    styleBusy(false);
    $('styleApply').disabled=!field.targets.length;
    $('styleHelp').textContent=help;
    $('styleError').textContent=err.message;
    $('styleError').hidden=false;
  }
}
$('styleRemove').onclick=()=>commitStyle('clear');
$('styleForm').onsubmit=e=>{
  e.preventDefault();
  commitStyle(e.submitter===$('styleApply')?'apply':'save');
};
