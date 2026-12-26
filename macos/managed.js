// Injected only into a development window pinned to one local project.
// Projection changes are explicit. Removing a file from the render subset
// never removes it from the complete manuscript.
(() => {
  const bridge=window.webkit.messageHandlers.pageTeX;
  const label=document.createElement('span');
  label.id='localSave';
  label.setAttribute('role','status');
  $('engineName').before(label);
  document.querySelector('.sourceHelp span').textContent=
    'Apply with ⌘ Enter. Unapplied text is saved separately as a local draft.';
  let version, generation, pending, persisted, writing, inProgress, timer, failure, savedManifest;
  let composing=false, boundary=null;
  // The native timer decides *when* to check. Only the editor knows about
  // keystrokes still in WebKit, including changes made during a slow save.
  let observedRevision, quietAfter=0;
  function editing() { quietAfter=performance.now()+2000; }
  for (const event of ['keydown','beforeinput','input','paste','cut','pointerdown','pointerup','selectionchange'])
    document.addEventListener(event,editing,true);
  document.addEventListener('compositionstart',()=>{ composing=true; },true);
  document.addEventListener('compositionend',()=>{ composing=false; editing(); },true);
  const created=new Set();
  const capture=()=>({files:doc.project.files,active:doc.name,draft:draft()?input.value:null});
  const changed=()=>persisted && (doc.project.files!==persisted.files ||
    doc.name!==persisted.active || (draft()?input.value:null)!==persisted.draft);
  async function request(message) {
    const reply=await bridge.postMessage({managed:message});
    const result=typeof reply==='string' ? JSON.parse(reply) : reply;
    if (result.error) throw Error(result.error);
    return result;
  }
  function delta(files) {
    const changes=Object.create(null);
    for (const [path,value] of Object.entries(files))
      if (value!==persisted.files[path]) changes[path]=value;
    return changes;
  }
  function added(changes) {
    return Object.keys(changes).filter(p=>!Object.hasOwn(persisted.files,p));
  }
  function savedLabel() {
    label.textContent=persisted.draft==null?'Saved locally':'Draft saved locally';
    label.dataset.version=version;
    window.pageTeXDesktop.update();
  }
  async function write() {
    while (changed()) {
      const next=capture(), changes=delta(next.files);
      const additions=added(changes);
      // Undoing an insertion can delete an asset created in this session.
      // No inferred deletion of imported or previously hidden files.
      for (const path of created)
        if (!Object.hasOwn(next.files,path)) changes[path]=null;
      inProgress=next;
      const result=await request({op:'save',version,changes,additions,
                                  active:next.active,draft:next.draft});
      for (const path of additions) created.add(path);
      for (const path of created) if (changes[path]===null) created.delete(path);
      persisted=next;
      savedManifest=result.manifest;
      version=result.version;
      generation=result.generation;
      pending=result.pending;
      failure=null;
    }
    savedLabel();
  }
  async function flush() {
    clearTimeout(timer);
    timer=null;
    while (changed() || writing) {
      if (!writing) writing=write().finally(()=>{
        writing=inProgress=null;
        window.pageTeXDesktop.update();
      });
      try { await writing; }
      catch (e) {
        failure=e;
        label.textContent='Local save failed';
        notice(e.message,true);
        throw e;
      }
    }
    if (!changed() && failure) { failure=null; savedLabel(); }
    return true;
  }
  async function finish() {
    if (!persisted) throw Error('The local project has not opened.');
    if (pendingKeys.length || composing) {
      const reason='Wait for queued typing to appear on the page before closing.';
      notice(reason,true);
      throw Error(reason);
    }
    return flush();
  }
  function observe() {
    if (!persisted || boundary?.folder) return;
    // Native menu commands, undo and replay of queued page typing can
    // advance the revision without another DOM input event.
    if (revision!==observedRevision) {
      observedRevision=revision;
      editing();
    }
    if (writing) return;
    if (!changed()) {
      if (timer) { clearTimeout(timer); timer=null; savedLabel(); }
      return;
    }
    if (!timer) {
      label.textContent='Saving locally…';
      timer=setTimeout(()=>flush().catch(()=>{}),180);
    }
  }
  async function reopen() {
    document.body.inert=true;
    $('openTex').disabled=$('reset').disabled=true;
    status('busy','Opening local project…');
    const state=await request({op:'open'});
    version=state.version;
    generation=state.generation;
    pending=state.pending;
    const {files,root,active}=state;
    doc={project:{files,root},name:active,source:files[active],cursor:null};
    saved=files;
    revision++;
    input.value=doc.source;
    if (state.draft!=null) {
      panel(true);
      input.value=state.draft;
    }
    persisted=capture();
    observedRevision=revision;
    document.body.inert=false;
    savedLabel();
    status('busy','Typesetting…');
    await render();
  }

  // JS and the verified glyph map use UTF-16 offsets, including both
  // bytes of a CRLF. Do not guess inside a replaced or repeated span.
  function translate(before,after) {
    if (before===after) return i=>i;
    if (before==null || after==null) return ()=>null;
    const n=Math.min(before.length,after.length);
    let a=0,b=0;
    while (a<n && before[a]===after[a]) a++;
    while (b<n && before.at(-1-b)===after.at(-1-b)) b++;
    return i=>{
      if (i<Math.min(a,before.length-b)) return i;
      if (i>Math.max(a,before.length-b)) return i+after.length-before.length;
      return null;
    };
  }
  function available(background) {
    if (background && (performance.now()<quietAfter || selection ||
        document.activeElement===input && input.selectionStart!==input.selectionEnd ||
        $('editMenu')?.hidden===false || inFlight || rendered!==revision ||
        document.body.dataset.state!=='ready')) return false;
    return persisted && !boundary && !composing && !drag && sourcePointer===null &&
      !pendingKeys.length && !exporting && !draft() && !document.body.inert &&
      !document.querySelector('dialog[open]');
  }
  async function captureSync(lock=false,background=false) {
    if (!available(background)) return null;
    const quietAtStart=quietAfter;
    await flush();
    // Even if a slow flush outlasted the quiet period, defer this attempt
    // when the user interacted with the document while it was saving.
    if (!available(background) || writing || changed() ||
        (background && quietAfter!==quietAtStart)) return null;
    if (lock) {
      if (inFlight || document.body.dataset.state==='busy') return null;
      scrollLink.restore();
      boundary={revision,focus:document.activeElement};
      document.body.inert=true;
    }
    return {version,generation,revision};
  }
  // An edit made on disk may have prevented the ordinary local save.
  // Do not flush over those files. Hold the view still while the native
  // dialog saves a recovery ZIP and reviews the exact external revision.
  function captureFolder() {
    if (!persisted || writing || boundary || composing || drag || sourcePointer!==null ||
        pendingKeys.length || exporting || inFlight || document.body.inert ||
        document.querySelector('dialog[open]')) return null;
    const next=capture(), changes=delta(next.files);
    for (const path of created)
      if (!Object.hasOwn(next.files,path)) changes[path]=null;
    boundary={folder:true,retry:!!timer,revision,focus:document.activeElement};
    clearTimeout(timer);
    timer=null;
    document.body.inert=true;
    return {version,changes,additions:added(changes),active:next.active,draft:next.draft,
            recovery:changed() || draft() || persisted.draft!=null};
  }
  function releaseSync() {
    if (!boundary) return;
    const {focus,retry}=boundary;
    boundary=null;
    document.body.inert=false;
    if (focus?.isConnected) focus.focus({preventScroll:true});
    if (retry) observe();
  }
  function didSync(nextVersion,state,waiting) {
    if (!boundary || boundary.revision!==revision || changed() || draft())
      throw Error('The editor changed during sync. Reopen your saved project.');
    if (!state) {
      version=nextVersion;
      pending=waiting;
      savedLabel();
      releaseSync();
      return true;
    }
    const {files,root,active}=state;
    if (nextVersion!==state.version || state.draft!=null || !Object.hasOwn(files,active))
      throw Error('Reopen to load the latest project.');
    const old=doc.project.files, source=files[active];
    const map=translate(doc.name===active?doc.source:null,source);
    const offset=doc.cursor && map(doc.cursor.offset);
    let range;
    if (selection?.safe) {
      const a=map(selection.a), b=map(selection.b);
      if (a!=null && b!=null && source.slice(a,b)===doc.source.slice(selection.a,selection.b))
        range={a,b,from:map(selection.from)};
    }
    const point=scrollLink.readingPosition();
    if (point?.name) point.offset=translate(old[point.name],files[point.name])(point.offset);
    const [start,end]=fileRange(input.selectionStart,input.selectionEnd);
    const direction=input.selectionDirection, lo=map(start), hi=map(end);
    const restoreSource=lo!=null && hi!=null && doc.source.slice(start,end)===source.slice(lo,hi);
    clearTimeout(typingTimer);
    clearSelection();
    clearFeedback();
    undoStack.length=redoStack.length=0;
    created.clear();
    preferredX=null;
    revision++;
    doc={project:{files,root},name:active,source,cursor:offset==null?null:{offset,awaitingLayout:true}};
    saved=files;
    input.value=source;
    if (restoreSource) {
      const pos=i=>source.slice(0,i).replace(/\r\n?/g,'\n').length;
      input.setSelectionRange(pos(lo),pos(hi),direction);
    }
    persisted=capture();
    version=nextVersion;
    generation=state.generation;
    pending=state.pending;
    notice('');
    status('busy','Typesetting synced changes…');
    savedLabel();
    releaseSync();
    render(undefined,{file:active,range,point,merged:true});
    return true;
  }
  function include(extra) {
    // Newly resolved inputs were already in storage. Add them to the
    // editor only after a successful render of the current revision.
    if (!extra || !Object.keys(extra).length) return;
    // Backfill previously hidden *imported* files at their original bytes
    // across history. Undoing their first reference is not a deletion.
    const enriched=new Map();
    function expand(files) {
      if (!enriched.has(files)) enriched.set(files,{...extra,...files});
      return enriched.get(files);
    }
    const enrich=s=>({...s,project:{...s.project,files:expand(s.project.files)}});
    for (const stack of [undoStack,redoStack])
      for (let i=0;i<stack.length;i++) stack[i]=enrich(stack[i]);
    doc=enrich(doc);
    persisted.files=expand(persisted.files);
    if (inProgress) inProgress.files=expand(inProgress.files);
    saved=expand(saved);
  }
  async function post(url,source,r,previous,project,active) {
    const op=url.slice(1);
    const current=op==='render' && r===revision;
    // Only overlap an applied edit of one existing TeX file. Proposed
    // dialog previews, drafts, structural changes and exports still wait.
    if (current && previous && !writing && !failure && !boundary && !draft() &&
        persisted.draft===null && project===doc.project && active===doc.name &&
        active.endsWith('.tex') && source===doc.source && source===project.files[active] &&
        source!==persisted.files[active] && Object.hasOwn(persisted.files,active)) {
      const visible=Object.keys(project.files);
      if (visible.length===Object.keys(persisted.files).length &&
          visible.every(path=>path===active || project.files[path]===persisted.files[path])) {
        const message={op,version,active,visible,previous,revision:r,changes:{[active]:source},
                       additions:[],pairedSave:true,shiftMaps:true};
        // A successful preview alone must never publish unsaved text. Drain
        // both requests, including a late error from a superseded revision.
        const [saved,page]=await Promise.allSettled([flush(),request(message)]);
        if (saved.status==='rejected') throw saved.reason;
        if (revision!==r) throw Error('Superseded page');
        if (page.status==='rejected') throw page.reason;
        const proof=page.value.pairedSave;
        if (!proof || !savedManifest || proof.manifest!==savedManifest ||
            proof.version!==version || version!==message.version+1 ||
            persisted.active!==active || persisted.files[active]!==source || persisted.draft!==null)
          throw Error('The saved project differs from this preview. Reopen the project.');
        return {json:async()=>page.value};
      }
    }
    await flush();
    // flush can save newer typing as well. Never reconstruct an obsolete
    // page from a reverse delta. Proposed dialog previews have their own r.
    if (current && revision!==r) throw Error('Superseded page');
    const message={op,version};
    if (op==='render') message.shiftMaps=true;
    if (op!=='archive') {
      const visible=Object.keys(project.files);
      const changes=delta({...project.files,[active]:source});
      Object.assign(message,{changes,additions:added(changes),active,visible,previous,revision:r});
    }
    const result=await request(message);
    if (op==='render') return {json:async()=>result};
    const type=op==='pdf'?'application/pdf':'application/zip';
    const bytes=Uint8Array.from(atob(result.bytes),c=>c.charCodeAt(0));
    return new Response(bytes,{headers:{'Content-Type':type}});
  }
  window.localProject={observe,flush,finish,reopen,post,include,captureSync,captureFolder,didSync,releaseSync,
                        loaded:()=>!!persisted,
                        generation:()=>generation,
                        pending:()=>pending,
                        dirty:()=>!!(writing || changed() || failure || pendingKeys.length)};
})();
