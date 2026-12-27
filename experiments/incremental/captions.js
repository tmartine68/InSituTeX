'use strict';

const captionDialog=$('captionDialog'), captionInput=$('captionInput');
const captionKey=$('captionKey'), updateRefs=$('captionUpdateRefs');
let captionEdit;

function captionError(message='') {
  $('captionError').textContent=message;
  $('captionError').hidden=!message;
}
function activeCaption(field) {
  return field===captionEdit && captionDialog.open && field.revision===revision &&
    rendered===revision && field.file===doc.name && !draft();
}
function previewCaption(layout,field) {
  const {start,end,kind}=field;
  return showObjectPreview(layout,start,end,kind==='cell'?'cells':'captions',$('captionPreview'),2);
}
function captionOptions() {
  const label=captionKey.value.trim(), update=updateRefs.checked;
  return {label,update,key:JSON.stringify([captionInput.value,label,update])};
}
function showCaptionKey(field) {
  const {info,index}=field;
  $('captionKeyControls').hidden=!info.editable;
  if (!info.editable) return;
  const old=info.label, label=captionKey.value.trim();
  const uses=index.uses.get(old)??[];
  const ambiguous=old && (index.counts.get(old)!==1 || index.unsafe.has(old));
  const rename=old && label && label!==old;
  $('captionRefChoice').hidden=!rename || !uses.length || !!ambiguous;
  if ($('captionRefChoice').hidden) updateRefs.checked=false;
  const count=uses.length, files=new Set(uses.map(use=>use.file)).size;
  $('captionRefText').textContent='Update '+count+' reference'+(count===1?'':'s')+
    (files>1?' in '+files+' files':'')+' to match';
  $('captionKeyHelp').textContent=ambiguous?
    'This label or its references are ambiguous. Use LaTeX source to change it.':
    old && !label && count?'Remove the references before clearing this label.':
    label?'Use Reference to insert '+(field.kind==='figure'?'Figure':'Table')+'~\\ref{'+label+'}.':
    'Add a unique label to use this '+field.kind+' with Reference.';
  captionKey.readOnly=!!ambiguous;
}
function openCaption(target) {
  const {file,source,end:limit,kind,table,row,column}=target.dataset;
  const start=Number(source), end=Number(limit);
  const cell=kind==='cell', title=cell?'table cell':kind+' caption';
  activateFile(file);
  if (!['figure','table','cell'].includes(kind) || file!==doc.name ||
      start<1 || end<start || end>doc.source.length ||
      (!cell && (doc.source[start-1]!=='{' || doc.source[end]!=='}')) ||
      !previewCaption(pageLayout,{start,end,kind}))
    return notice('This '+title+' could not be located. Edit it in LaTeX source.');

  const info=cell?{start,end,a:start,b:end,label:''}:captionFields.scan(doc.source)(start,end,kind);
  const text=doc.source.slice(info.a,info.b);
  captionInput.value=text;
  captionKey.value=info.label;
  captionKey.placeholder=kind==='table'?'tab:results':'fig:overview';
  updateRefs.checked=false;
  captionEdit={revision,file,kind,start,end,table:+table,row:+row,column:+column,info,
               index:info.editable?labelRefs.index(labelFiles()):null,original:captionInput.value,
               breaks:text.match(/\r\n?|\n/g)??[],newline:doc.source.match(/\r\n?|\n/)?.[0]??'\n'};
  showCaptionKey(captionEdit);
  $('captionTitle').textContent='Edit '+title;
  $('captionLabel').textContent=cell?'Cell contents · Row '+row+', column '+column:'Caption text';
  $('captionHelp').textContent=cell?
    'You can use LaTeX math and formatting. Type \\& for an ampersand.':
    info.starred?'This caption is unnumbered.':
    !info.editable?'Edit the caption here. Use LaTeX source for labels with unusual placement.':
    'LaTeX handles numbering. You can use math and formatting in the caption.';
  $('captionPreview').setAttribute('aria-label','Typeset '+title);
  captionError();
  $('captionStatus').textContent='Live';
  captionDialog.showModal();
  captionInput.focus();
  captionInput.setSelectionRange(0,0);
}

function prepareCaption(field,value,options) {
  if (field.job?.key===options.key) return field.job;
  const {breaks,newline}=field;
  const labels=s=>labelRefs.mask(s).match(/\\label\b(?:\s*\{[^{}]*\})?/g)??[];
  if (JSON.stringify(labels(value))!==JSON.stringify(labels(field.original)))
    throw Error(field.info.editable?'Enter the label in the Label field.':'Keep existing labels unchanged here.');
  let line=0;
  const body=value.replace(/\n/g,()=>breaks[line++]??newline);
  const {start,end:stop,next,updated}=captionFields.propose(field,body,options.label,options.update,labelFiles());
  const project=doc.project && updated?{...doc.project,files:updated}:doc.project;
  // A pasted delimiter can end a cell or caption early even when the rest
  // of the document still compiles. Verify the whole splice on the new map.
  const promise=typeset(next,field.revision+1,project).then(layout=>{
    if (field.kind==='cell') {
      const cell=layout.data.pages.flatMap(p=>p.cells??[]).find(b=>
        b[6]===field.file && b[7]===field.table && b[8]===field.row && b[9]===field.column);
      // Only padding can be outside the verified body. Clearing a cell
      // moves its zero-width anchor past any trailing spaces or comments.
      const matches=cell && (cell[0]===cell[5] ?
        !body.trim() && cell[0]>=stop && !next.slice(stop,cell[0]).replace(/%[^\r\n]*/g,'').trim() :
        cell[0]>=start && cell[5]<=stop && !next.slice(start,cell[0]).trim() && !next.slice(cell[5],stop).trim());
      if (!matches)
        throw Error('Enter just one table cell. Check the LaTeX and use \\& for an ampersand.');
      return {layout,start:cell[0],end:cell[5],kind:field.kind};
    }
    if (!layout.data.pages.some(page=>page.captions?.some(
        b=>b[0]===start && b[5]===stop && b[6]===field.file && b[7]===field.kind)))
      throw Error('Could not verify the edited caption. Check the braces and enter only the caption text.');
    return {layout,start,end:stop,kind:field.kind};
  });
  return field.job={key:options.key,next,project,promise};
}

async function refreshCaption(field) {
  if (!activeCaption(field) || field.busy || field.previewing) return;
  const value=captionInput.value, options=captionOptions();
  const current=()=>activeCaption(field) && !field.busy && options.key===captionOptions().key;
  field.previewing=true;
  try {
    if (value===field.original && options.label===field.info.label) {
      previewCaption(pageLayout,field);
    } else {
      const job=prepareCaption(field,value,options);
      const result=await job.promise;
      if (!current()) return;
      previewCaption(result.layout,result);
    }
    $('captionStatus').textContent='Live';
  } catch {
    if (current()) $('captionStatus').textContent='Last preview · Check LaTeX';
  } finally {
    field.previewing=false;
    if (activeCaption(field) && !field.busy && !field.timer && !current()) refreshCaption(field);
  }
}
captionInput.oninput=captionKey.oninput=updateRefs.onchange=()=>{
  const field=captionEdit;
  showCaptionKey(field);
  clearTimeout(field.timer);
  captionError();
  $('captionStatus').textContent='Updating…';
  field.timer=setTimeout(()=>{
    field.timer=null;
    refreshCaption(field);
  },250);
};
captionDialog.onkeydown=e=>{
  e.stopPropagation();
  if ((e.metaKey || e.ctrlKey) && e.key==='Enter') {
    e.preventDefault();
    $('captionApply').click();
  }
};
$('captionCancel').onclick=()=>captionDialog.close();
captionDialog.onclose=()=>{
  clearTimeout(captionEdit?.timer);
  captionEdit=null;
  $('captionPreview').replaceChildren();
  captionInput.readOnly=captionKey.disabled=updateRefs.disabled=$('captionApply').disabled=false;
  $('captionApply').textContent='Apply';
  $('hint').textContent=pageHint();
  focusPage();
};
$('captionForm').onsubmit=async e=>{
  e.preventDefault();
  const field=captionEdit, value=captionInput.value, options=captionOptions();
  if (!activeCaption(field) || field.busy) return;
  if (value===field.original && options.label===field.info.label) return captionDialog.close();
  clearTimeout(field.timer);
  field.busy=captionInput.readOnly=captionKey.disabled=updateRefs.disabled=$('captionApply').disabled=true;
  $('captionApply').textContent='Typesetting…';
  captionError();
  try {
    const job=prepareCaption(field,value,options);
    const {layout,start}=await job.promise;
    if (!activeCaption(field)) return;
    captionDialog.close();
    change(job.next,null,field.file,layout,job.project);
    // The edited float can land on a different page after TeX reflows it.
    const line=Array.from(pages.querySelectorAll(field.kind==='cell'?'.cell':'.caption')).find(el=>
      el.dataset.file===field.file && +el.dataset.source===start);
    line?.scrollIntoView({block:'nearest'});
  } catch(err) {
    if (!activeCaption(field)) return;
    field.job=null;
    field.busy=captionInput.readOnly=captionKey.disabled=updateRefs.disabled=$('captionApply').disabled=false;
    $('captionApply').textContent='Apply';
    $('captionStatus').textContent='Last preview';
    captionError(err.message);
    (options.label!==field.info.label?captionKey:captionInput).focus();
  }
};
