'use strict';

// A note can be painted in a different part of the page from its anchor.
// Use only a verified source range, never the text or nearest body glyph.
const commentDialog=$('commentDialog'), commentInput=$('commentInput');
const commentApply=$('commentApply'), commentDelete=$('commentDelete');
let commentEdit;

function activeComment(field) {
  return field && field===commentEdit && commentDialog.open && field.file===doc.name &&
    field.revision===revision && revision===rendered && !draft();
}
function commentError(message='') {
  $('commentError').textContent=message;
  $('commentError').hidden=!message;
}
function mappedComment(layout,{file,start,end,commandStart,commandEnd}) {
  return layout.data.pages.some(p=>p.comments?.some(b=>
    b[6]===file && b[0]===start && b[5]===end && b[7]===commandStart && b[8]===commandEnd));
}
function openComment(target) {
  const insert=!target;
  let start,end,commandStart,commandEnd;
  if (insert) {
    start=bodyCaret({afterSelection:true});
    if (start==null) return;
    end=commandStart=commandEnd=start;
  } else {
    const b=target.dataset;
    activateFile(b.file);
    start=+b.source;
    end=+b.end;
    commandStart=+b.commandStart;
    commandEnd=+b.commandEnd;
    if (b.file!==doc.name || !doc.source.startsWith('\\todo',commandStart) ||
        doc.source[start-1]!=='{' || doc.source[end]!=='}' || commandEnd!==end+1 ||
        !mappedComment(pageLayout,{file:b.file,start,end,commandStart,commandEnd}))
      return notice('Could not verify this comment. Check the LaTeX source.');
  }
  const body=doc.source.slice(start,end);
  commentInput.value=body;
  commentEdit={insert,start,end,commandStart,commandEnd,file:doc.name,revision,
    original:commentInput.value,breaks:body.match(/\r\n?|\n/g)??[],
    newline:doc.source.match(/\r\n?|\n/)?.[0]??'\n'};
  $('commentTitle').textContent=insert?(selection?'Comment on selection':'Add comment'):'Edit comment';
  $('commentHelp').textContent=(insert?'Choose inline for long comments or narrow margins. ':
    'You can use LaTeX formatting. ')+'Comments appear in the exported PDF.';
  $('commentPlacement').hidden=!insert;
  $('commentInline').checked=false;
  commentDelete.hidden=insert;
  commentApply.textContent=insert?'Add comment':'Save changes';
  commentApply.disabled=!body.trim();
  $('commentStatus').textContent=insert?'':'Current comment';
  commentError();
  if (!insert) showObjectPreview(pageLayout,start,end,'comments',$('commentPreview'),3);
  commentDialog.showModal();
  commentInput.focus();
  commentInput.setSelectionRange(commentInput.value.length,commentInput.value.length);
}

function prepareComment(field,remove=false) {
  const {file,insert,breaks,newline}=field;
  const value=commentInput.value, inline=$('commentInline').checked;
  if (!remove && field.job?.value===value && field.job.inline===inline) return field.job;
  let line=0;
  const body=value.replace(/\n/g,()=>breaks[line++]??newline);
  const files={...doc.project?.files,[file]:doc.source};
  const root=doc.project?.root??file;
  let {start,end,commandStart,commandEnd}=field;
  if (remove) {
    files[file]=doc.source.slice(0,commandStart)+doc.source.slice(commandEnd);
    commandEnd=commandStart;
  } else {
    if (!value.trim()) throw Error('Enter a comment first.');
    if (insert) {
      // The preamble and the active file change in one undoable transaction.
      const shift=ensurePackage(files,root,'todonotes');
      if (file===root) commandStart+=shift;
      const prefix=inline?'\\todo[inline]{':'\\todo{';
      start=commandStart+prefix.length;
      files[file]=files[file].slice(0,commandStart)+prefix+body+'}'+files[file].slice(commandStart);
    } else {
      // Keep the options (including author, colour, caption and placement)
      // and whitespace around the argument exactly as written.
      files[file]=doc.source.slice(0,start)+body+doc.source.slice(end);
    }
    end=start+body.length;
    commandEnd=end+1;
  }
  const next=files[file], project=doc.project && {...doc.project,files};
  const proposal={file,start,end,commandStart,commandEnd,next,project};
  const promise=typeset(next,field.revision+1,project).then(layout=>{
    // A closing brace in the input can leave a compilable *shorter* note.
    // Do not accept a preview unless its entire range is accounted for.
    if (!remove && !mappedComment(layout,proposal))
      throw Error('Could not verify the whole note. Check the braces and make sure todonotes is enabled.');
    return {...proposal,layout};
  });
  return field.job={value,inline,promise};
}

async function previewComment(field) {
  if (!activeComment(field) || field.saving || field.previewing || !commentInput.value.trim()) return;
  const value=commentInput.value, inline=$('commentInline').checked;
  const current=()=>activeComment(field) && !field.saving && value===commentInput.value &&
    inline===$('commentInline').checked;
  field.previewing=true;
  try {
    const {layout,start,end}=await prepareComment(field).promise;
    if (!current()) return;
    showObjectPreview(layout,start,end,'comments',$('commentPreview'),3);
    $('commentStatus').textContent='Typeset preview';
  } catch (err) {
    if (current()) {
      $('commentStatus').textContent='Check comment';
      commentError(err.message);
    }
  } finally {
    field.previewing=false;
    if (!current() && !field.timer) previewComment(field);
  }
}
$('commentForm').oninput=()=>{
  const field=commentEdit;
  clearTimeout(field.timer);
  commentError();
  commentApply.disabled=!commentInput.value.trim();
  $('commentStatus').textContent=commentApply.disabled?'':'Typesetting…';
  if (commentApply.disabled) return $('commentPreview').replaceChildren();
  field.timer=setTimeout(()=>{
    field.timer=null;
    previewComment(field);
  },350);
};
async function saveComment(remove) {
  const field=commentEdit;
  if (!activeComment(field) || field.saving || (field.insert && remove)) return;
  if (!remove && !field.insert && commentInput.value===field.original) return commentDialog.close();
  clearTimeout(field.timer);
  field.saving=commentInput.readOnly=commentDelete.disabled=commentApply.disabled=$('commentInline').disabled=true;
  $('commentStatus').textContent='Typesetting…';
  commentError();
  try {
    const {layout,next,project,start,commandStart,commandEnd}=await prepareComment(field,remove).promise;
    if (!activeComment(field)) return;
    // Prefer the next prose edge. At the end of a paragraph the preceding
    // edge may be the only valid place to resume typing.
    const mapped=at=>layout.data.pages.some(p=>p.hits.some(h=>
      (h[5]??field.file)===field.file && (h[0]===at || h[0]+1===at)));
    const offset=[commandEnd,commandStart].find(mapped);
    commentDialog.close();
    change(next,offset==null?null:{offset},field.file,layout,project);
    if (!remove) Array.from(pages.querySelectorAll('.comment')).find(el=>
      el.dataset.file===field.file && +el.dataset.source===start)?.scrollIntoView({block:'nearest'});
  } catch(err) {
    if (!activeComment(field)) return;
    field.job=null;
    field.saving=commentInput.readOnly=commentDelete.disabled=$('commentInline').disabled=false;
    commentApply.disabled=!commentInput.value.trim();
    $('commentStatus').textContent='No changes applied';
    commentError(err.message);
    commentInput.focus();
  }
}
$('commentForm').onsubmit=e=>{e.preventDefault(); saveComment(false);};
commentDelete.onclick=()=>saveComment(true);
$('commentCancel').onclick=()=>commentDialog.close();
commentDialog.onkeydown=e=>{
  e.stopPropagation();
  if ((e.metaKey || e.ctrlKey) && e.key==='Enter') {
    e.preventDefault();
    commentApply.click();
  }
};
commentDialog.onclose=()=>{
  clearTimeout(commentEdit?.timer);
  commentEdit=null;
  $('commentPreview').replaceChildren();
  commentInput.readOnly=commentDelete.disabled=$('commentInline').disabled=false;
  $('hint').textContent=pageHint();
  focusPage();
};
