'use strict';

// Printed text is a navigation index only. Matching a word here grants no
// editing rights, including when it occurs only in generated material.
const findText=(()=>{
  const literal=value=>value.replace(/[.*+?^$()|[\]{}\\]/g,'\\$&');
  const printed=value=>value.replace(/[ﬀ-ﬆ]/g,c=>c.normalize('NFKC'))
    .replace(/[‘’]/g,"'").replace(/[“”]/g,'"').replace(/\s+/g,' ');
  function pattern(value,source,exact) {
    const text=value.trim();
    if (!text) return null;
    const parts=(source?text:printed(text)).split(/\s+/).map(literal);
    return new RegExp(parts.join(source?'\\s+':' '),exact?'gu':'giu');
  }

  // Keep a position for each UTF-16 unit, including expanded ligatures.
  // A space inserted at a line wrap has no ink. At a printed hyphen
  // support both the joined word and an explicitly hyphenated query.
  function index(rows,hyphens) {
    let text='';
    const ink=[];
    for (const [line,y,bottom,edges] of rows) {
      if (text.endsWith('-') && /^\p{L}/u.test(line)) {
        if (!hyphens) { text=text.slice(0,-1); ink.pop(); }
      } else if (text && !text.endsWith(' ')) {
        text+=' ';
        ink.push(null);
      }
      let i=0;
      for (const c of line) {
        const x=edges[i++],right=edges[i++];
        const part=printed(c);
        if (part===' ' && text.endsWith(' ')) continue;
        text+=part;
        const glyph={x,right,y,bottom};
        for (let j=0;j<part.length;j++) ink.push(glyph);
      }
    }
    return {text,ink};
  }

  function boxes(ink,start,end) {
    const result=[];
    let run;
    for (let i=start;i<end;i++) {
      const g=ink[i];
      if (!g || g.right<=g.x) continue;
      if (run && run.y===g.y && g.x>=run.x && g.x-run.right<g.bottom-g.y)
        run.right=Math.max(run.right,g.right);
      else result.push(run={...g});
    }
    return result;
  }
  // Offsets always refer to the original full file. Build each edited
  // string once, so inserted matches are never scanned by Replace All.
  function splice(files,ranges,replacement) {
    const groups=new Map(),updated={...files};
    let changed=0,growth=0;
    for (const range of ranges) {
      if (!groups.has(range.name)) groups.set(range.name,[]);
      groups.get(range.name).push(range);
    }
    for (const [name,group] of groups) {
      const source=files[name],parts=[];
      let start=0;
      for (const {a,b} of group.sort((l,r)=>l.a-r.a)) {
        if (a<start || b<=a || b>source.length) throw Error('Overlapping or outdated matches. Search again.');
        growth+=replacement.length-(b-a);
        if (growth>=16_000_000) throw Error('Replacement too large. Try a smaller change.');
        if (source.slice(a,b)!==replacement) changed++;
        parts.push(source.slice(start,a),replacement);
        start=b;
      }
      parts.push(source.slice(start));
      updated[name]=parts.join('');
    }
    return {updated,changed};
  }
  return {pattern,index,boxes,printed,splice};
})();

window.documentFind=(()=>{
  const bar=$('findBar'),query=$('findQuery'),scope=$('findScope'),toggle=$('findToggle');
  const next=$('findNext'),prev=$('findPrevious'),sensitive=$('findCase');
  const replacePanel=$('replacePanel'),replacement=$('replaceQuery'),replaceToggle=$('replaceToggle');
  const one=$('replaceOne'),all=$('replaceAll'),message=$('replaceStatus');
  let results=[],current=-1,indexes,keepHyphens,fromSource=false,owned,last;
  let pending,committing=false,foundRevision,targets,edgeMaps;
  const canFind=()=>!document.body.inert && !document.querySelector('dialog[open]');
  const inSource=()=>scope.value==='source';
  function count() {
    $('findCount').textContent=results.length ? (current+1)+' of '+results.length :
      query.value.trim()?'No matches':'';
    next.disabled=prev.disabled=!results.length || !!pending;
    updateReplace();
  }
  function clearMarks() {
    pages.querySelectorAll('.findMatches,.findCurrent').forEach(el=>el.remove());
    $('findLocation').textContent='';
    results=[];
    current=-1;
    targets=null;
  }
  function dismiss() {
    if (bar.hidden || committing) return;
    if (pending) setBusy(null);
    bar.hidden=true;
    expand(false);
    toggle.setAttribute('aria-expanded','false');
    clearMarks();
    indexes=owned=edgeMaps=null;
  }
  function close() {
    const source=(inSource() || (fromSource && !results.length)) && !$('sourcePanel').hidden;
    last=results.length && !draft()?{current,revision,scope:scope.value}:null;
    dismiss();
    (source?input:canvas).focus({preventScroll:true});
  }

  // Older single-file engine builds expose only verified literal glyphs.
  function mappedRows(p) {
    const rows=[];
    let row,last;
    for (const [at,x,y,right,bottom,name,body,end=at+1] of p.hits) {
      const source=doc.project?.files[name]??doc.source;
      if (!row || row[1]!==y || x<row[3].at(-2)) rows.push(row=['',y,bottom,[]]);
      else if (last!==at) {
        row[0]+=/^\s+$/.test(source.slice(last,at))?' ':'\0';
        row[3].push(x,x);
      }
      const part=pageText.toPage(source.slice(at,end));
      row[0]+=part;
      for (const c of part) row[3].push(x,right);
      last=end;
    }
    return rows;
  }

  function searchPages(re) {
    const hyphens=query.value.includes('-');
    if (!indexes || keepHyphens!==hyphens) {
      keepHyphens=hyphens;
      indexes=pageLayout.data.pages.map(p=>findText.index(p.search??mappedRows(p),hyphens));
    }
    indexes.forEach(({text,ink},i)=>{
      const page=pages.children[i],p=pageLayout.data.pages[i];
      let path='';
      for (const hit of text.matchAll(re)) {
        const boxes=findText.boxes(ink,hit.index,hit.index+hit[0].length);
        if (!boxes.length) continue;
        results.push({page,p,i,boxes,text:hit[0]});
        for (const g of boxes)
          path+='M'+g.x+' '+g.y+'H'+g.right+'V'+g.bottom+'H'+g.x+'Z';
      }
      // A common letter can occur thousands of times. Use one noninteractive
      // shape per page, independent of the page's editable glyph elements.
      if (!path) return;
      const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');
      svg.classList.add('findMatches');
      svg.setAttribute('aria-hidden','true');
      svg.setAttribute('viewBox','0 0 '+p.width+' '+p.height);
      svg.setAttribute('preserveAspectRatio','none');
      const shape=document.createElementNS(svg.namespaceURI,'path');
      shape.setAttribute('d',path);
      svg.append(shape);
      page.append(svg);
    });
  }

  // Link a printed result to a normal selection only when both edges are
  // unique, the entire literal span is verified and the visible text agrees.
  function pageRange({page,i,boxes,text}) {
    const first=boxes[0],last=boxes.at(-1);
    const sameLine=(g,b)=>Math.abs((g.y+g.bottom-b.y-b.bottom)/2)<(g.bottom-g.y)*.35;
    // Look up both edges without rescanning a whole page for every hit.
    const row=indexes[i];
    if (!row.starts) {
      row.starts=new Map();
      row.ends=new Map();
      function add(map,x,entry) {
        const key=Math.floor(x);
        if (!map.has(key)) map.set(key,[]);
        map.get(key).push(entry);
      }
      for (const entry of page.entries) {
        add(row.starts,entry[1].x,entry);
        add(row.ends,entry[1].right,entry);
      }
    }
    function edge(map,box,key) {
      const x=box[key];
      let found;
      for (let i=Math.floor(x-.2);i<=Math.floor(x+.2);i++) {
        for (const entry of map.get(i)??[]) {
          const g=entry[1];
          if (Math.abs(g[key]-x)>=.2 || !sameLine(g,box)) continue;
          if (found) return;
          found=entry;
        }
      }
      return found;
    }
    const left=edge(row.starts,first,'x'),right=edge(row.ends,last,'right');
    if (!left || !right || left[2]!==right[2]) return;
    const [a,,name]=left,b=right[1].end;
    if (a>=b) return;
    const source=doc.project?.files[name]??doc.source;
    if (findText.printed(pageText.toPage(source.slice(a,b)))!==text) return;
    if (!edgeMaps.has(name))
      edgeMaps.set(name,doc.name===name?byOffset:lineIndex(filePositions.get(name)).byOffset);
    if (editableRange(a,b,source,filePositions.get(name),edgeMaps.get(name))) return {name,a,b};
  }
  function showPage(hit) {
    doc.cursor=null;
    paint();
    const range=target(hit);
    if (range) {
      activateFile(range.name);
      if (doc.name===range.name) setRange(range.a,range.b);
    }
    const marks=hit.boxes.map(g=>{
      const mark=document.createElement('span');
      mark.className='findCurrent';
      place(mark,hit.p,g.x,g.y,g.right-g.x,g.bottom-g.y);
      hit.page.append(mark);
      return mark;
    });
    marks[0].scrollIntoView({block:'center',inline:'nearest'});
    scrollLink.remember();
    $('findLocation').textContent='Page '+(hit.i+1);
  }
  function searchSources(re) {
    // Draft offsets belong to the textarea alone. Never change the active
    // file or consult an older render while the user has unapplied edits.
    const files=draft()?{[doc.name]:input.value}:doc.project?.files??{[doc.name]:doc.source};
    for (const [name,source] of Object.entries(files)) {
      if (!/\.(tex|bib)$/i.test(name)) continue;
      for (const hit of source.matchAll(re))
        results.push({name,a:hit.index,b:hit.index+hit[0].length});
    }
  }
  function showSource({name,a,b}) {
    if ($('sourcePanel').hidden) {
      panel(true);
      query.focus({preventScroll:true});
    }
    if (!draft()) {
      activateFile(name);
      // The textarea collapses CRLF, but edits address original file bytes.
      const pos=o=>doc.source.slice(0,o).replace(/\r\n?/g,'\n').length;
      a=pos(a);
      b=pos(b);
    }
    input.setSelectionRange(a,b);
    if (!draft() && rendered===revision) followSourceSelection();
    mirrorSourceRange(a,b,true);
    $('findLocation').textContent=(draft()?'Draft · ':'')+name;
  }
  function show(i) {
    if (!results.length) return;
    current=(i+results.length)%results.length;
    pages.querySelectorAll('.findCurrent').forEach(el=>el.remove());
    clearSelection();
    if (inSource()) showSource(results[current]);
    else showPage(results[current]);
    owned=sourceMatch || selection;
    count();
  }
  function refresh(at=0,following) {
    if (owned && (owned===sourceMatch || owned===selection)) clearSelection();
    owned=null;
    clearMarks();
    foundRevision=revision;
    edgeMaps??=new Map();
    const re=findText.pattern(query.value,inSource(),sensitive.getAttribute('aria-pressed')==='true');
    if (re) {
      if (inSource()) searchSources(re);
      else if (pageLayout && rendered===revision) searchPages(re);
    }
    if (following) {
      const index=results.findIndex(hit=>{
        const range=target(hit);
        return range?.name===following.name && range.a===following.a;
      });
      if (index>=0) at=index;
    }
    if (results.length) show(at);
    else count();
  }
  function target(hit) {
    if (!hit.page) return hit;
    if (!Object.hasOwn(hit,'range')) hit.range=pageRange(hit)??null;
    return hit.range;
  }
  function expand(visible) {
    replacePanel.hidden=!visible;
    replaceToggle.setAttribute('aria-expanded',visible);
    if (visible) updateReplace();
  }
  function report(text,problem=false) {
    message.textContent=text;
    message.title=text;
    message.classList.toggle('problem',problem);
  }
  function updateReplace() {
    if (replacePanel.hidden) return;
    targets??=results.map(target).filter(Boolean);
    const disabled=!!pending || foundRevision!==revision || inFlight || !!pendingKeys.length;
    one.disabled=disabled || current<0 || !target(results[current]);
    all.disabled=disabled || !targets.length;
    const protectedCount=results.length-targets.length;
    if (pending) return report('Checking the updated layout…');
    if (!results.length) return report('');
    if (disabled) return report('Wait for typesetting to finish.');
    if (protectedCount) {
      const reason=one.disabled?'This match is read-only. ':'';
      return report(reason+targets.length+' editable · '+protectedCount+' protected');
    }
    if (inSource()) {
      const n=new Set(targets.map(t=>t.name)).size;
      return report(draft()?'Current draft only':'Edits source directly in '+n+(n===1?' file':' files'));
    }
    report(replacement.value?'':'Leave empty to delete the match');
  }
  function setBusy(token) {
    pending=token;
    bar.setAttribute('aria-busy',!!token);
    for (const control of [query,replacement,sensitive,replaceToggle]) control.disabled=!!token;
    scope.disabled=!!token || draft() || rendered!==revision;
    count();
  }
  function followingMatch(range,text) {
    for (let n=1;n<results.length;n++) {
      const other=target(results[(current+n)%results.length]);
      if (!other) continue;
      const shift=other.name===range.name && other.a>=range.b?text.length-(range.b-range.a):0;
      return {name:other.name,a:other.a+shift};
    }
  }
  function replaceDraft(value,ranges) {
    // Preserve the native textarea undo stack where supported. This
    // remains an unapplied draft, never a project-wide transaction.
    clearSelection();
    input.focus({preventScroll:true});
    const a=ranges[0].a,b=ranges.at(-1).b;
    const part=value.slice(a,b+value.length-input.value.length);
    input.setSelectionRange(a,b);
    if (!document.execCommand('insertText',false,part)) {
      input.setRangeText(part,a,b,'end');
      input.dispatchEvent(new Event('input',{bubbles:true}));
    }
  }
  async function performReplace(every) {
    if (!canFind() || bar.hidden || replacePanel.hidden || pending || inFlight ||
        pendingKeys.length || foundRevision!==revision || current<0) return;
    const raw=inSource(),isDraft=draft();
    if (!raw && (isDraft || rendered!==revision)) return;
    const ranges=every?targets:[target(results[current])];
    if (!ranges.length || !ranges[0]) return;
    const files=isDraft?{[doc.name]:input.value}:doc.project?.files??{[doc.name]:doc.source};
    const token={};
    try {
      const text=raw?replacement.value:pageText.toSource(replacement.value);
      if (!raw && ranges.some(({name,a,b})=>joinsCommand(files[name],a,b,text)))
        throw Error('This would join a LaTeX command to the next word. Edit it in Source.');
      const {updated,changed}=findText.splice(files,ranges,text);
      if (!changed) {
        if (!every) show(current+1);
        return report('Text unchanged.');
      }
      const following=every?null:followingMatch(ranges[0],text);
      const at=every?0:current,skipped=every?results.length-ranges.length:0;
      const original=doc,r=revision;
      let layout,project;
      if (!isDraft) {
        // Check the whole proposed snapshot before adding one undo entry.
        // Cancel, editing elsewhere or a project refresh invalidates it.
        setBusy(token);
        project=doc.project && {...doc.project,files:updated};
        layout=await typeset(updated[doc.name],r+1,project);
        if (pending!==token || revision!==r || original!==doc || draft() || !canFind()) return;
      }
      committing=true;
      try {
        if (isDraft) replaceDraft(updated[doc.name],ranges);
        else change(updated[doc.name],null,doc.name,layout,project);
      } finally { committing=false; }
      indexes=edgeMaps=owned=null;
      if (pending===token) setBusy(null);
      if (isDraft && !draft()) {
        dismiss();
        return notice('The draft matches the saved source again.');
      }
      refresh(at,following);
      // Keep Enter available for the next single replacement, and route
      // Undo to the document rather than the replacement text field.
      const focus=isDraft?replacement:!every && !one.disabled?one:$('findClose');
      focus.focus({preventScroll:true});
      report('Replaced '+changed+(skipped?' · Skipped '+skipped+' protected':'')+
        (isDraft?' in the draft':''));
    } catch (error) {
      if (bar.hidden || revision!==foundRevision || (pending && pending!==token)) return;
      if (pending===token) setBusy(null);
      report('No changes made.',true);
      notice(error.message,true);
    } finally {
      if (pending===token) setBusy(null);
    }
  }
  function open(direction=0) {
    if (!canFind() || pending) return;
    closeMenu();
    if (bar.hidden) {
      const resume=direction && last?.revision===revision && !draft() && rendered===revision;
      fromSource=document.activeElement===input || draft() || rendered!==revision;
      const selected=fromSource ? input.value.slice(input.selectionStart,input.selectionEnd) :
        selection?.safe ? pageText.toPage(doc.source.slice(selection.a,selection.b)) : '';
      if (!resume && selected.trim() && selected.length<=256) query.value=selected.trim().replace(/\s+/g,' ');
      scope.value=resume?last.scope:fromSource?'source':'pages';
      scope.disabled=draft() || rendered!==revision;
      bar.hidden=false;
      toggle.setAttribute('aria-expanded','true');
      query.focus({preventScroll:true});
      refresh(resume?last.current+direction:direction<0?-1:0);
    }
    query.focus({preventScroll:true});
    query.select();
  }
  function step(direction) {
    if (!canFind() || pending) return;
    if (bar.hidden) return open(direction);
    if (results.length) show(current+direction);
    query.focus({preventScroll:true});
  }
  toggle.onmousedown=e=>e.preventDefault(); // Preserve the originating pane.
  toggle.onclick=()=>bar.hidden?open():close();
  $('findMenu').onclick=()=>open();
  function openReplace() {
    if (!canFind() || pending) return;
    open();
    expand(true);
  }
  $('replaceMenu').onclick=openReplace;
  replaceToggle.onclick=()=>{
    expand(replacePanel.hidden);
    (replacePanel.hidden?query:replacement).focus();
  };
  replacement.oninput=updateReplace;
  one.onclick=()=>performReplace(false);
  all.onclick=()=>performReplace(true);
  $('findClose').onclick=close;
  next.onclick=()=>step(1);
  prev.onclick=()=>step(-1);
  sensitive.onclick=()=>{
    sensitive.setAttribute('aria-pressed',sensitive.getAttribute('aria-pressed')!=='true');
    refresh();
    query.focus();
  };
  scope.onchange=()=>{
    refresh();
    query.focus();
  };
  query.oninput=()=>refresh();
  document.addEventListener('keydown',e=>{
    if (e.isComposing || !canFind()) return;
    const key=e.key.toLowerCase(),mod=e.metaKey || e.ctrlKey;
    if (e.altKey) {
      if (mod && (key==='f' || e.code==='KeyF')) {
        e.preventDefault();
        openReplace();
      }
      return;
    }
    if (mod && (key==='f' || key==='g')) {
      e.preventDefault();
      if (key==='f') open(); else step(e.shiftKey?-1:1);
    } else if (!bar.hidden && key==='escape') {
      e.preventDefault();
      close();
    } else if (e.target===query && key==='enter') {
      e.preventDefault();
      step(e.shiftKey?-1:1);
    } else if (e.target===replacement && key==='enter') {
      e.preventDefault();
      one.click();
    }
  });
  return {open,openReplace,step,dismiss};
})();
