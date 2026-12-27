// Run the actual managed bridge without WebKit. Hold a save at the point
// where a native worker has received a snapshot but has not replied yet.
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {join} = require('node:path');
const test = require('node:test');
const {runInNewContext} = require('node:vm');

const script=readFileSync(join(__dirname,'managed.js'),'utf8');
const root='main.tex', chapter='chapters/a.tex', appendix='appendix/a.tex', image='figures/a.png';
const original=String.raw`\input{chapters/a}`, expanded=original+String.raw`\input{appendix/a}`;
const extra={[appendix]:'Appendix\r\n',[image]:''}; // Worker sends only the name of a stored image.

async function editor(savedProject) {
  const store=savedProject??{version:1,active:root,draft:null,
    files:{[root]:original,[chapter]:'Chapter',[appendix]:extra[appendix],[image]:'original bytes'}};
  const writes=[], errors=[], label={dataset:{},setAttribute(){}};
  const previews=[];
  let gate, timer, now=0;
  const bridge={async postMessage({managed}) {
    const m=structuredClone(managed);
    if (m.op==='open') return {version:store.version,root,active:store.active,draft:store.draft,
      files:{[root]:store.files[root],[chapter]:store.files[chapter]}};
    if (m.op==='save') {
      writes.push(m);
      if (gate) await gate;
    }
    if (m.op==='render' && m.pairedSave) {
      previews.push(m);
      return JSON.stringify({revision:m.revision,
        pairedSave:{version:m.version+1,manifest:JSON.stringify(m.changes)}});
    }
    if (store.version!==m.version) return {error:'Stale version'};
    for (const name of m.additions)
      if (Object.hasOwn(store.files,name)) return {error:'Already present: '+name};
    if (m.op==='render') return {revision:m.revision};
    assert.equal(m.op,'save');
    for (const [name,value] of Object.entries(m.changes)) {
      if (value===null) delete store.files[name];
      else store.files[name]=value;
    }
    store.active=m.active;
    store.draft=m.draft;
    return {version:++store.version,manifest:JSON.stringify(m.changes)};
  }};
  const listeners={}, renders=[];
  const ui={
    window:{webkit:{messageHandlers:{pageTeX:bridge}},pageTeXDesktop:{update(){}}},
    performance:{now:()=>now},
    document:{body:{dataset:{state:'ready'}},createElement:()=>label,querySelector:s=>s==='dialog[open]'?null:{},
              addEventListener:(key,fn)=>{listeners[key]=fn;}},
    $:()=>({before(){}}),status(){},panel(){},render(_,opt){ui.rendered=ui.revision; renders.push(opt);},
    notice:message=>errors.push(message),
    preferredX:null,selection:null,drag:null,sourcePointer:null,inFlight:false,exporting:false,typingTimer:null,
    clearSelection(){ui.selection=null;},clearFeedback(){},fileRange:(a,b)=>[a,b],
    scrollLink:{restore(){},readingPosition(){return {name:ui.doc.name,offset:ui.doc.cursor?.offset};}},
    revision:0,doc:{},saved:null,input:{},undoStack:[],redoStack:[],pendingKeys:[],
    draft:()=>ui.input.value!==ui.doc.source,
    setTimeout(fn){timer=fn; return fn;},clearTimeout(){timer=null;}
  };
  runInNewContext(script,ui);
  const project=ui.window.localProject;
  await project.reopen();

  // Mirror live.js's immutable document history. Multiple undo actions
  // can run while the previous render is still in flight.
  function edit(next,stack=ui.undoStack) {
    stack.push(ui.doc);
    ui.doc=next;
    ui.input.value=next.source;
    ui.revision++;
    ui.rendered=ui.revision;
    project.observe();
  }
  function change(name,source,added={}) {
    const files={...ui.doc.project.files,[name]:source,...added};
    ui.redoStack.length=0;
    edit({name,source,project:{root,files}});
  }
  return {ui,project,store,writes,errors,label,change,listeners,renders,previews,
    advance:ms=>{now+=ms;},
    undo:()=>edit(ui.undoStack.pop(),ui.redoStack),redo:()=>edit(ui.redoStack.pop()),
    autosave(){assert.ok(timer,'Expected a scheduled local save'); timer();},
    delay(){
      let release;
      gate=new Promise(resolve=>{ release=resolve; });
      return ()=>{gate=null; release();};
    }};
}

test('a caption rename previews without saving, then writes and undoes both files together',async()=>{
  const fields=require('../experiments/incremental/caption-fields.js');
  const refs=require('../experiments/incremental/label-refs.js');
  const main='See Table~\\ref{t}.\r\n'+original;
  const table=String.raw`\begin{table}\caption[Short]{Data}\label{t}\end{table}`;
  const initial={[root]:main,[chapter]:table};
  const {ui,project,store,change,writes,undo,redo}=await editor({
    version:1,active:chapter,files:{...initial,[image]:'original bytes'},draft:null});
  const start=table.indexOf('Data'),info=fields.scan(table)(start,start+4,'table');
  const proposal=fields.propose({info,file:chapter,kind:'table',index:refs.index(initial)},
    'New data','tab:data',true,ui.doc.project.files);
  const expected={[root]:main.replace('{t}','{tab:data}'),
    [chapter]:table.replace('Data','New data').replace('{t}','{tab:data}')};
  await project.post('/render',proposal.next,ui.revision+1,null,{root,files:proposal.updated},chapter);
  assert.equal(writes.length,0);
  change(chapter,proposal.next,proposal.updated);
  await project.flush();
  assert.deepEqual(writes.map(w=>w.changes),[expected]);
  undo();
  await project.flush();
  assert.deepEqual(store.files,{...initial,[image]:'original bytes'});
  redo();
  await project.flush();
  assert.deepEqual(writes.map(w=>w.changes),[expected,initial,expected]);
});

test('undo and redo across discovery of a hidden chapter preserve the complete tree',async()=>{
  const {project,store,change,undo,redo,writes}=await editor();
  const baseline={...store.files};
  change(root,expanded);
  await project.flush();
  project.include(extra);
  change(appendix,'Revised appendix\r\n');
  await project.flush();
  assert.equal(store.files[appendix],'Revised appendix\r\n');
  undo();
  undo();
  await project.flush();
  assert.deepEqual(store.files,baseline);
  redo();
  await project.flush();
  assert.deepEqual(store.files,{...baseline,[root]:expanded});
  redo();
  await project.flush();
  assert.deepEqual(store.files,{...baseline,[root]:expanded,[appendix]:'Revised appendix\r\n'});
  assert.ok(writes.every(m=>!m.additions.length && !Object.hasOwn(m.changes,image)));
});

test('a delayed autosave drains later applied edits and a newer unapplied draft in order',async()=>{
  const {ui,project,store,writes,change,delay,autosave,label}=await editor();
  const release=delay();
  change(chapter,'First');
  autosave();
  assert.equal(writes.length,1);
  change(chapter,'Second');
  ui.input.value='Draft three';
  project.observe();
  const flush=project.flush();
  assert.equal(writes.length,1);
  assert.equal(project.dirty(),true);
  release();
  await flush;
  assert.deepEqual(writes.map(m=>[m.version,m.changes[chapter],m.draft]),
    [[1,'First',null],[2,'Second','Draft three']]);
  assert.equal(store.active,chapter);
  assert.equal(store.files[chapter],'Second');
  assert.equal(store.draft,'Draft three');
  assert.equal(label.textContent,'Draft saved locally');
  assert.equal(project.dirty(),false);
  const reopened=await editor(store);
  assert.equal(reopened.ui.doc.name,chapter);
  assert.equal(reopened.ui.doc.source,'Second');
  assert.equal(reopened.ui.input.value,'Draft three');
  assert.equal(reopened.project.dirty(),false);
  assert.equal(reopened.writes.length,0);
});

test('a speculative page waits for the exact save, even if the preview wins the race',async()=>{
  const {ui,project,store,change,delay,writes,previews}=await editor();
  change(chapter,'First');
  const release=delay();
  const pending=project.post('/render',ui.doc.source,ui.revision,[],ui.doc.project,chapter);
  assert.equal(writes.length,1);
  assert.equal(previews.length,1);
  assert.deepEqual(writes[0].changes,previews[0].changes);
  let published=false;
  pending.then(()=>{published=true;});
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(published,false);
  assert.equal(store.files[chapter],'Chapter');
  release();
  assert.equal((await (await pending).json()).revision,ui.revision);
  assert.equal(store.files[chapter],'First');
});

test('a rejected or mismatched receipt cannot publish speculative geometry',async()=>{
  for (const mode of ['error','manifest','version']) {
    const {ui,project,change,previews}=await editor();
    const bridge=ui.window.webkit.messageHandlers.pageTeX;
    const send=bridge.postMessage;
    bridge.postMessage=async request=>{
      if (request.managed.op!=='save') return send(request);
      if (mode==='error') return {error:'Disk full'};
      return {...await send(request),[mode]:mode==='version'?4:'different'};
    };
    change(chapter,'Revised');
    await assert.rejects(project.post('/render',ui.doc.source,ui.revision,[],ui.doc.project,chapter),
                         mode==='error'?/Disk full/:/project differs/);
    assert.equal(previews.length,1);
  }
});

test('a newer applied keystroke suppresses the speculative reply',async()=>{
  const {ui,project,change,delay,store,previews}=await editor();
  change(chapter,'First');
  const release=delay();
  const pending=project.post('/render',ui.doc.source,ui.revision,[],ui.doc.project,chapter);
  change(chapter,'First and second');
  release();
  await assert.rejects(pending,/Superseded page/);
  assert.equal(previews.length,1);
  assert.equal(store.files[chapter],'First and second');
});

test('typing during a save skips the superseded page and keeps the final input',async()=>{
  const {ui,project,store,change,delay}=await editor();
  change(chapter,'First');
  const release=delay();
  const pending=project.post('/render',ui.doc.source,ui.revision,null,ui.doc.project,chapter);
  change(chapter,'First and second');
  release();
  await assert.rejects(pending,/Superseded page/);
  assert.equal(store.files[chapter],ui.doc.source);
  const latest=await project.post('/render',ui.doc.source,ui.revision,null,ui.doc.project,chapter);
  assert.equal((await latest.json()).revision,ui.revision);
});

test('render discovery during a draft save never sends image placeholders or duplicate additions',async()=>{
  const {ui,project,store,change,writes,delay}=await editor();
  change(root,expanded);
  await project.flush();
  const release=delay();
  ui.input.value='Draft while typesetting';
  project.observe();
  const pending=project.flush();
  project.include(extra);
  release();
  await pending;
  assert.equal(store.draft,ui.input.value);
  assert.equal(store.files[image],'original bytes');
  assert.ok(writes.every(m=>!m.additions.length && !Object.hasOwn(m.changes,image)));
  change(appendix,'Revised');
  await project.flush();
  assert.equal(store.files[appendix],'Revised');
  assert.equal(store.draft,null);
});

test('undo removes a newly inserted image, and redo restores it without touching the imported image',async()=>{
  const {project,store,change,undo,redo}=await editor();
  const baseline={...store.files};
  const added={'figures/b.png':'YWJj'};
  change(chapter,'New figure',added);
  await project.flush();
  undo();
  await project.flush();
  assert.deepEqual(store.files,baseline);
  redo();
  await project.flush();
  assert.deepEqual(store.files,{...baseline,...added,[chapter]:'New figure'});
});

test('an image matching an invisible asset is flagged as an addition before preview',async()=>{
  const {ui,project,store,writes}=await editor();
  const proposed={root,files:{...ui.doc.project.files,[image]:'YWJj'}};
  await assert.rejects(project.post('/render','Proposed figure',ui.revision+1,null,proposed,root),
    /Already present: figures\/a\.png/);
  assert.equal(writes.length,0);
  assert.equal(store.files[image],'original bytes');
  assert.equal(project.dirty(),false);
});

test('close refuses queued page typing while ordinary render saves can proceed',async()=>{
  const {ui,project,store,change}=await editor();
  change(chapter,'Line');
  ui.pendingKeys.push(['Enter',false],['B',false]);
  await project.flush();
  assert.equal(store.files[chapter],'Line');
  assert.equal(project.dirty(),true);
  await assert.rejects(project.finish(),/queued typing/);
  assert.equal(ui.pendingKeys.length,2);
  ui.pendingKeys.length=0;
  change(chapter,'Line\n\nB');
  await project.finish();
  assert.equal(store.files[chapter],'Line\n\nB');
  assert.equal(project.dirty(),false);
});

test('a stale save refuses to close or replace an unapplied draft',async()=>{
  const {ui,project,store,errors}=await editor();
  store.version++;
  store.draft='Other window';
  ui.input.value='My draft';
  project.observe();
  await assert.rejects(project.finish(),/Stale version/);
  assert.ok(errors.includes('Stale version'));
  assert.equal(store.draft,'Other window');
  assert.equal(ui.input.value,'My draft');
  assert.equal(project.dirty(),true);
});

test('manual exchange defers during composition, drag, dialog, queued keys, drafts and stale rendering',async()=>{
  const {ui,project,listeners}=await editor();
  listeners.compositionstart();
  assert.equal(await project.captureSync(),null);
  listeners.compositionend();
  for (const key of ['drag','sourcePointer','exporting','inFlight']) {
    const original=ui[key]; ui[key]=true;
    assert.equal(await project.captureSync(true),null);
    ui[key]=original;
  }
  ui.pendingKeys.push(['x']);
  assert.equal(await project.captureSync(true),null);
  ui.pendingKeys.length=0;
  ui.input.value='Unapplied';
  assert.equal(await project.captureSync(),null);
  ui.input.value=ui.doc.source;
  ui.document.querySelector=()=>({});
  assert.equal(await project.captureSync(true),null);
  assert.equal(ui.document.body.inert,false);
});

test('send receipt preserves history and a reviewed merge advances revision and UTF-16 range once',async()=>{
  const {ui,project,change,renders,store}=await editor();
  const source='First sentence. Second sentence.';
  change(chapter,source);
  await project.captureSync(true);
  project.didSync(++store.version,null);
  assert.equal(ui.undoStack.length,1);
  assert.equal(renders.length,1);
  const at=source.indexOf('Second');
  ui.input.selectionStart=at;
  ui.input.selectionEnd=at+6;
  let sourceRange;
  ui.input.setSelectionRange=(a,b)=>{sourceRange=[a,b];};
  ui.selection={a:at,b:at+6,from:at,safe:true};
  ui.doc.cursor={offset:at+6};
  const captured=await project.captureSync(true);
  assert.equal(ui.document.body.inert,true);
  const prefix='🧪\r\n';
  store.files[chapter]=prefix+source;
  project.didSync(++store.version,{...store,root,generation:2});
  assert.equal(ui.document.body.inert,false);
  assert.equal(ui.revision,captured.revision+1);
  assert.equal(ui.undoStack.length+ui.redoStack.length,0);
  assert.equal(ui.doc.cursor.offset,at+6+prefix.length);
  assert.equal(renders.length,2);
  assert.equal(renders[1].range.a,at+prefix.length);
  assert.equal(renders[1].point.offset,at+6+prefix.length);
  assert.deepEqual(sourceRange,[at+3,at+9]);
  assert.equal(project.dirty(),false);
});

test('stale exchange cannot replace a newer source revision or publish a missing active file',async()=>{
  const {project,ui,change,store}=await editor();
  await project.captureSync(true);
  change(chapter,'Latest');
  assert.throws(()=>project.didSync(12,null),/changed/);
  assert.equal(ui.doc.source,'Latest');
  project.releaseSync();
  await project.captureSync(true);
  assert.throws(()=>project.didSync(13,{...store,root,version:13,files:{}}),/Reopen/);
  project.releaseSync();
  assert.equal(ui.doc.source,'Latest');
  assert.equal(ui.document.body.inert,false);
});

test('automatic sync waits for two quiet seconds after typing, paste, source input and composition',async()=>{
  const {ui,project,listeners,change,advance,writes}=await editor();
  assert.ok(await project.captureSync(false,true));
  for (const event of ['keydown','beforeinput','input','cut','paste','selectionchange','pointerdown','pointerup']) {
    listeners[event]();
    advance(1999);
    assert.equal(await project.captureSync(false,true),null,event);
    assert.equal(await project.captureSync(true,true),null,event);
    assert.equal(ui.document.body.inert,false);
    advance(1);
    assert.ok(await project.captureSync(false,true),event);
  }
  listeners.compositionstart();
  advance(4000);
  assert.equal(await project.captureSync(false,true),null);
  listeners.compositionend();
  assert.equal(await project.captureSync(true,true),null);
  advance(2000);
  assert.ok(await project.captureSync(false,true));
  change(chapter,'Native menu edit');
  assert.equal(await project.captureSync(true,true),null);
  assert.equal(writes.length,0);
  assert.ok(await project.captureSync(false,false),'manual sync may flush during the quiet period');
  assert.equal(writes.length,1);
  advance(1999);
  assert.equal(await project.captureSync(true,true),null);
  advance(1);
  assert.ok(await project.captureSync(true,true));
  assert.equal(ui.document.body.inert,true);
  project.releaseSync();
  assert.equal(ui.document.body.inert,false);
});

test('automatic sync skips active selections, drafts, gestures and stale page geometry',async()=>{
  const {ui,project}=await editor();
  async function blocked() {
    assert.equal(await project.captureSync(false,true),null);
    assert.equal(await project.captureSync(true,true),null);
    assert.equal(ui.document.body.inert,false);
  }
  for (const [field,value] of Object.entries({
    selection:{a:1,b:4,safe:true},drag:{id:1},sourcePointer:0,inFlight:true,exporting:true,rendered:0
  })) {
    const old=ui[field];
    ui[field]=value;
    await blocked();
    ui[field]=old;
  }
  ui.document.activeElement=ui.input;
  ui.input.selectionStart=0;
  ui.input.selectionEnd=1;
  await blocked();
  ui.input.selectionEnd=0;
  ui.input.value='Unapplied';
  await blocked();
  ui.input.value=ui.doc.source;
  ui.pendingKeys.push(['x']);
  await blocked();
  ui.pendingKeys.length=0;
  for (const state of ['busy','error']) {
    ui.document.body.dataset.state=state;
    await blocked();
  }
  ui.document.body.dataset.state='ready';
  assert.ok(await project.captureSync(false,true));
  ui.document.querySelector=()=>({});
  await blocked();
});

test('typing during a slow automatic capture or apply drains local saves and leaves the page editable',async()=>{
  for (const lock of [false,true]) {
    const {ui,store,project,delay,change,advance,writes}=await editor();
    change(chapter,'First edit');
    advance(2000);
    const release=delay();
    const captured=project.captureSync(lock,true);
    assert.equal(writes.length,1);
    assert.equal(ui.document.body.inert,false);
    change(chapter,'Typed before save receipt');
    advance(5000);
    release();
    assert.equal(await captured,null);
    assert.equal(ui.document.body.inert,false);
    assert.equal(store.files[chapter],'Typed before save receipt');
    assert.equal(writes.length,2);
    assert.equal(project.dirty(),false);
    const next=await project.captureSync(lock,true);
    assert.equal(next.version,store.version);
    assert.equal(next.revision,ui.revision);
    project.releaseSync();
  }
});

test('folder review freezes unsaved edits and drafts for recovery without flushing over external files',async()=>{
  const {ui,project,store,change,writes,autosave}=await editor();
  const newImage='figures/new.png';
  change(chapter,'Typing in the editor',{[newImage]:'data:image/png;base64,AA=='});
  ui.input.value='Unapplied draft';
  const copy=project.captureFolder();
  assert.equal(copy.recovery,true);
  assert.equal(copy.version,store.version);
  assert.equal(copy.active,chapter);
  assert.equal(copy.draft,ui.input.value);
  assert.equal(copy.changes[chapter],'Typing in the editor');
  assert.equal(copy.changes[newImage],'data:image/png;base64,AA==');
  assert.deepEqual([...copy.additions],[newImage]);
  assert.equal(project.captureFolder(),null);
  assert.equal(await project.captureSync(true),null);
  assert.equal(writes.length,0);
  assert.equal(ui.document.body.inert,true);
  project.releaseSync();
  assert.equal(ui.document.body.inert,false);
  assert.equal(ui.input.value,copy.draft);
  assert.equal(project.dirty(),true);
  autosave();
  await project.flush();
  assert.equal(store.draft,copy.draft);
  assert.equal(project.captureFolder().recovery,true,'a saved draft still needs a backup');
  project.releaseSync();
});

test('folder reload waits for outstanding edits and captures the final stored version',async()=>{
  const {ui,store,project,delay,change,listeners}=await editor();
  change(chapter,'Finishing the local save');
  const release=delay(), save=project.flush();
  assert.equal(project.captureFolder(),null);
  release();
  await save;
  for (const [key,value] of Object.entries({inFlight:true,drag:{id:3},sourcePointer:5,exporting:true,pendingKeys:['x']})) {
    const before=ui[key];
    ui[key]=value;
    assert.equal(project.captureFolder(),null);
    ui[key]=before;
  }
  listeners.compositionstart();
  assert.equal(project.captureFolder(),null);
  listeners.compositionend();
  const clean=project.captureFolder();
  assert.equal(clean.version,store.version);
  assert.equal(clean.recovery,false);
  assert.equal(Object.keys(clean.changes).length,0);
  project.releaseSync();
  assert.equal(ui.document.body.inert,false);
});
