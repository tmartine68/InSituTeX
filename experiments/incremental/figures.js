'use strict';

const figureDialog=$('figureDialog'), figureFile=$('figureFile'), figureApply=$('figureApply');
const figureCaption=$('figureCaption'), figureLabel=$('figureLabel');
let figureEdit;

function activeFigure(field) {
  return field && field===figureEdit && figureDialog.open && field.revision===revision &&
    rendered===revision && field.file===doc.name && !draft();
}
function figureError(message='') {
  $('figureError').hidden=!message;
  $('figureError').textContent=message;
}
function startFigure(field) {
  figureEdit=field;
  field.version=0;
  figureApply.disabled=true;
  figureError();
  figureFile.value=figureCaption.value=figureLabel.value='';
  $('figureTitle').textContent=field.insert?'Insert figure':'Replace figure image';
  $('figureName').textContent=field.asset??'Preview';
  $('figureStatus').textContent=field.insert?'':'Current image';
  $('figureFields').hidden=!field.insert;
  $('figureHelp').textContent=field.insert?
    'LaTeX places the figure near your cursor where it fits. Save ZIP keeps the image with your document.':
    'Only this image will change. The project keeps the original file, caption and layout settings.';
  figureApply.textContent=field.insert?'Insert figure':'Replace image';
  figureDialog.showModal();
}
$('insertFigure').onclick=()=>{
  const at=bodyCaret();
  if (at==null) return;
  startFigure({file:doc.name,start:at,insert:true,revision,mode:'figure'});
};
function openFigure(target) {
  const {file,source,end:limit,kind:asset}=target.dataset;
  const start=Number(source), end=Number(limit);
  activateFile(file);
  if (!doc.project || file!==doc.name || !Object.hasOwn(doc.project.files,asset) ||
      start<1 || end<=start || doc.source[start-1]!=='{' || doc.source[end]!=='}' ||
      !showObjectPreview(pageLayout,start,end,'figures',$('figurePreview')))
    return notice('This image could not be located. Check the filename in LaTeX source.');
  startFigure({file,start,end,asset,revision});
}

// Use a plain TeX-safe basename. A new extension must not shadow another
// occurrence that uses an extensionless path, even on a case-insensitive Mac.
function graphicName(filename,encoded,files) {
  const dot=filename.lastIndexOf('.');
  const ext=filename.slice(dot).toLowerCase();
  const base=filename.slice(0,dot).replace(/[^A-Za-z0-9_-]+/g,'-')
    .replace(/^-+|-+$/g,'').slice(0,128) || 'figure';
  if (files[base+ext]===encoded) return base+ext;
  const used=new Set(Object.keys(files).map(n=>n.slice(0,n.lastIndexOf('.')).toLowerCase()));
  let stem=base;
  for (let i=2;used.has(stem.toLowerCase());i++) stem=base+'-'+i;
  return stem+ext;
}
function projectSize(files) {
  let total=0;
  for (const [name,value] of Object.entries(files)) {
    total+=/\.(tex|bib|bst)$/.test(name) ? new TextEncoder().encode(value).length :
      value.length*3/4-(value.endsWith('==')?2:value.endsWith('=')?1:0);
  }
  return total;
}
async function readGraphic(file) {
  if (file.size>projectLimit) throw Error('Choose an image smaller than 11 MB.');
  const bytes=new Uint8Array(await file.arrayBuffer());
  const signature=String.fromCharCode(...bytes.subarray(0,8));
  if (!(/\.pdf$/i.test(file.name) && signature.startsWith('%PDF-') ||
        /\.png$/i.test(file.name) && signature==='\x89PNG\r\n\x1a\n' ||
        /\.jpe?g$/i.test(file.name) && signature.startsWith('\xff\xd8\xff')))
    throw Error('Choose a valid PDF, PNG or JPEG file with a matching extension.');
  return encodeAsset(bytes);
}
// Follow only the preamble inputs already present in this project. A package
// list may live in a shared setup file. Add at most one line in the root.
function ensureGraphicx(files,root) {
  const source=files[root], code=citationCode(source);
  const begins=[...code.matchAll(/\\begin\s*\{document\}/g)];
  if (begins.length!==1) throw Error('Could not find a unique document preamble. Check the main LaTeX file.');
  const at=begins[0].index;
  const visited=new Set([root]), pending=[code.slice(0,at)];
  for (const preamble of pending) {
    for (const m of preamble.matchAll(/\\(?:usepackage|RequirePackage)\s*(?:\[[^\]]*\]\s*)?\{([^{}]+)\}/g))
      if (m[1].split(',').some(pkg=>pkg.trim()==='graphicx')) return 0;
    for (const m of preamble.matchAll(/\\input\s*\{(?:\.\/)?([^{}]+)\}/g)) {
      const name=m[1].endsWith('.tex')?m[1]:m[1]+'.tex';
      if (!visited.has(name) && Object.hasOwn(files,name)) {
        visited.add(name);
        pending.push(citationCode(files[name]));
      }
    }
  }
  const nl=source.match(/\r\n?|\n/)?.[0]??'\n';
  const line='\\usepackage{graphicx}'+nl;
  files[root]=source.slice(0,at)+line+source.slice(at);
  return line.length;
}
function insertGraphic(field,project,name,caption,label) {
  const {root,files}=project, {file}=field;
  const shift=ensureGraphicx(files,root);
  const at=field.start+(file===root?shift:0);
  const prefix='\\includegraphics[width=\\linewidth,height=.6\\textheight,keepaspectratio]{';
  const {next,bodyStart,captionStart,captionEnd,after}=
    floatInsertion(files[file],at,'figure',prefix+name+'}',caption,label);
  const start=bodyStart+prefix.length;
  files[file]=next;
  return {start,end:start+name.length,captionStart,captionEnd,after};
}
function figureChange(field,image,encoded,caption,label) {
  const {file}=field;
  const files={...doc.project?.files,[file]:doc.source};
  const project={root:doc.project?.root??file,files};
  const name=graphicName(image.name,encoded,files);
  if (name===field.asset) throw Error('This is the current image. Choose another file.');
  files[name]=encoded;
  let ranges;
  if (field.insert) {
    ranges=insertGraphic(field,project,name,caption,label);
  } else {
    const {start,end}=field;
    const path=(doc.source.startsWith('./',start)?'./':'')+name;
    files[file]=doc.source.slice(0,start)+path+doc.source.slice(end);
    ranges={start,end:start+path.length};
  }
  if (projectSize(files)>projectLimit)
    throw Error('This would put the project over 11 MB. Choose a smaller image.');
  return {next:files[file],project,name,image,...ranges};
}

async function previewFigure(field,version,image,caption,label) {
  const current=()=>activeFigure(field) && field.version===version && figureFile.files[0]===image;
  if (!current()) return;
  // A new asset can take a full project compile. Keep just the latest
  // caption and label while that image is being typeset.
  if (field.rendering===image) {
    field.queued=()=>previewFigure(field,version,image,caption,label);
    return;
  }
  field.rendering=image;
  try {
    if (field.insert) {
      validateLabel(field,label,caption);
      if (label && !caption) throw Error('Add a caption so LaTeX can number and label the figure.');
    }
    if (image!==field.image) {
      field.image=image;
      field.encoded=readGraphic(image);
    }
    const encoded=await field.encoded;
    if (!current()) return;
    const proposal=figureChange(field,image,encoded,caption,label);
    const {next,project,name,start,end,captionStart,captionEnd}=proposal;
    // Only commit the exact snapshot whose image and complete caption
    // were verified together on a typeset page in the correct source file.
    const layout=await typeset(next,field.revision+1,project);
    if (!current()) return;
    const visible=showPageCrops(layout,$('figurePreview'),page=>{
      const graphic=page.figures?.find(b=>b[0]===start && b[5]===end && b[6]===field.file && b[7]===name);
      if (!graphic) return [];
      if (!caption) return [graphic];
      const lines=page.captions.filter(b=>b[0]===captionStart && b[5]===captionEnd &&
        b[6]===field.file && b[7]==='figure');
      return lines.length?[graphic,...lines]:[];
    },caption?2:0);
    if (!visible) throw Error('Could not verify the figure on the page. Check the caption and the image.');
    $('figureName').textContent=name;
    $('figureStatus').textContent=field.insert?'Typeset preview':'Replacement preview';
    field.prepared={...proposal,layout};
    figureApply.disabled=false;
  } catch(err) {
    if (!current()) return;
    $('figureStatus').textContent=field.insert?'Check figure':'Current image';
    figureError(err.message);
  } finally {
    if (field.rendering===image) {
      field.rendering=null;
      const queued=field.queued;
      field.queued=null;
      queued?.();
    }
  }
}
function scheduleFigure(delay) {
  const field=figureEdit, image=figureFile.files[0];
  if (!activeFigure(field)) return;
  clearTimeout(field.timer);
  const version=++field.version;
  field.queued=null;
  field.prepared=null;
  figureApply.disabled=true;
  figureError();
  if (!image || field.image!==image) {
    $('figureName').textContent=field.asset??'Preview';
    $('figureStatus').textContent=field.insert?'':'Current image';
    if (field.insert) $('figurePreview').replaceChildren();
    else showObjectPreview(pageLayout,field.start,field.end,'figures',$('figurePreview'));
  }
  if (!image) return;
  $('figureStatus').textContent='Typesetting preview…';
  field.timer=setTimeout(()=>previewFigure(field,version,image,
    figureCaption.value.trim(),figureLabel.value.trim()),delay);
}
figureFile.onchange=()=>scheduleFigure(0);
figureCaption.oninput=figureLabel.oninput=()=>scheduleFigure(350);
figureDialog.onkeydown=e=>{
  e.stopPropagation();
  if ((e.metaKey || e.ctrlKey) && e.key==='Enter') {
    e.preventDefault();
    figureApply.click();
  }
};
$('figureCancel').onclick=()=>figureDialog.close();
figureDialog.onclose=()=>{
  clearTimeout(figureEdit?.timer);
  figureEdit=null;
  figureFile.value='';
  $('figurePreview').replaceChildren();
  $('hint').textContent=pageHint();
  focusPage();
};
$('figureForm').onsubmit=e=>{
  e.preventDefault();
  const field=figureEdit;
  if (!activeFigure(field) || !field.prepared || field.prepared.image!==figureFile.files[0]) return;
  const {next,project,layout,start}=field.prepared;
  const cursor=field.insert?floatCursor(field.prepared,field.file):null;
  figureDialog.close();
  change(next,cursor,field.file,layout,project);
  const image=Array.from(pages.querySelectorAll('.figure')).find(el=>
    el.dataset.file===field.file && +el.dataset.source===start);
  image?.scrollIntoView({block:'nearest'});
};
