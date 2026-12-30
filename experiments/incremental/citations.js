'use strict';

// Search uses the same record boundaries as the form. Display cleanup
// never changes the literal values written back to the database.
function bibSummary(entry) {
  const field=name=>(entry.fields.find(f=>f.name.toLowerCase()===name)?.value??'')
    .replace(/[{}]/g,'').replace(/\s+/g,' ').trim();
  return {title:field('title')||entry.key,author:field('author')||field('editor'),
          year:field('year'),doi:field('doi'),journal:field('journal')||field('booktitle')};
}
function libraryEntries(name,source) {
  return bibFields.parse(source).map(entry=>{
    const {title,author,year}=bibSummary(entry),key=entry.key;
    return {key,title,detail:[author,year,key,name].filter(Boolean).join(' · ')};
  });
}

function citationCode(source) {
  return source.replace(/(?<!\\)%[^\r\n]*/g,m=>' '.repeat(m.length));
}
function citationParts(original) {
  const parts=/^(\\cite(?:num\s*|[tp]?\*?\s*(?:\[[^\[\]%]*\]\s*){0,2})\{\s*)([A-Za-z0-9_:.+/-]+(?:\s*,\s*[A-Za-z0-9_:.+/-]+)*)(\s*\})$/.exec(original);
  if (parts) return {prefix:parts[1],keys:parts[2].split(/\s*,\s*/),
                     separators:parts[2].match(/\s*,\s*/g)??[],suffix:parts[3]};
}
const citeDialog=$('citeDialog');
let citation;
function citeError(message='') {
  $('citeError').textContent=message;
  $('citeError').hidden=!message;
}
function countCitations() {
  const n=citation.selected.size, remove=!!citation.edit && !n;
  $('citeCount').textContent=n ? Array.from(citation.selected).join(', ') :
    remove?'Remove this citation from the text?':'Choose one or more references';
  $('citeApply').textContent=remove?'Remove citation':citation.edit?'Apply changes':'Insert citation';
  $('citeApply').classList.toggle('remove',remove);
  $('citeApply').disabled=(!n && !remove) || citation.busy;
}
function* pickerEntries({entries,selected}) {
  // Always offer current keys first, including those outside the 100 search
  // results or missing from a database. Never silently drop unresolved keys.
  for (const key of selected)
    yield entries.get(key)??{key,title:key,detail:'Not found in the reference list'};
  for (const entry of entries.values()) if (!selected.has(entry.key)) yield entry;
}
function listCitations() {
  const list=$('citeList'), query=$('citeSearch').value.trim().toLowerCase();
  const rows=document.createDocumentFragment();
  let count=0;
  for (const {key,title,detail} of pickerEntries(citation)) {
    if (!(title+' '+detail).toLowerCase().includes(query)) continue;
    // Prevent arbitrary TeX from the database from becoming a source edit.
    if (!/^[A-Za-z0-9_:.+/-]+$/.test(key)) continue;
    if (!citation.selected.has(key) && ++count>100) break;
    const row=document.createElement('label'), box=document.createElement('input');
    box.type='checkbox';
    box.value=key;
    box.checked=citation.selected.has(key);
    box.onchange=()=>{
      if (box.checked) citation.selected.add(key); else citation.selected.delete(key);
      countCitations();
      scheduleCitation();
    };
    const text=document.createElement('span'), note=document.createElement('small');
    text.textContent=title;
    note.textContent=detail;
    text.append(note);
    row.append(box,text);
    rows.append(row);
  }
  if (!rows.childElementCount || count>100) {
    const message=document.createElement('p');
    message.textContent=count?'Showing the first 100 matches. Refine your search for more.':'No matching references.';
    rows.append(message);
  }
  list.replaceChildren(rows);
  list.scrollTop=0;
  list.hidden=$('citeSearch').hidden=!citation.entries.size && !$('bibLink').hidden;
  countCitations();
}

$('cite').onclick=()=>openCitation();
function openCitation(target=null) {
  if (draft() || revision!==rendered) return notice('Apply source edits and wait for a live page first.');
  let edit=null;
  if (target) {
    const {file,source,end}=target.dataset;
    activateFile(file);
    if (file!==doc.name || !(+source>=0 && +end>+source && +end<=doc.source.length))
      return notice('No verified citation range. Use LaTeX source.');
    const original=doc.source.slice(+source,+end);
    const parts=citationParts(original);
    if (!parts) return notice('Edit this citation in LaTeX source.');
    edit={start:+source,end:+end,...parts};
  } else if (!doc.cursor || selection || !doc.name.endsWith('.tex'))
    return notice('Click in the typeset text to place the citation.');
  const files=doc.project?.files??{[doc.name]:doc.source};
  const code=Object.entries(files).filter(([n])=>n.endsWith('.tex'))
    .map(([,s])=>citationCode(s)).join('\n');
  if (/\\(?:addbibresource|printbibliography)\b/.test(code))
    return notice('This picker supports classic BibTeX. Edit biblatex citations in source.');
  const entries=[];
  for (const [name,data] of Object.entries(files))
    if (name.endsWith('.bib')) entries.push(...libraryEntries(name,data));
  for (const m of code.matchAll(/\\bibitem\s*(?:\[[^\]]*\]\s*)?\{([^{}]+)\}/g)) {
    const details=code.slice(m.index+m[0].length).split(/\\bibitem|\\end\{thebibliography\}/,1)[0];
    entries.push({key:m[1],title:details.trim().replace(/\s+/g,' ').slice(0,150),detail:m[1]});
  }
  const linked=!!edit || /\\(?:bibliography\s*\{|begin\s*\{thebibliography\})/.test(code);
  const natbib=/\\usepackage\s*(?:\[[^\]]*\]\s*)?\{[^}]*\bnatbib\b/.test(code);
  const byKey=new Map(entries.map(entry=>[entry.key,entry]));
  citation={revision,name:doc.name,at:edit?.start??doc.cursor.offset,edit,entries:byKey,selected:new Set(edit?.keys)};
  $('citeLibrary').hidden=!Object.keys(files).some(n=>n.endsWith('.bib'));
  $('citeTitle').textContent=edit?'Edit citation':'Insert citation';
  $('bibFile').value=$('citeSearch').value='';
  $('bibLink').hidden=linked;
  $('bibStyleLabel').hidden=linked || /\\bibliographystyle\s*\{/.test(code);
  $('bibStyle').replaceChildren(...(natbib?['plainnat','unsrtnat','abbrvnat']:['plain','unsrt','alpha','abbrv'])
    .map(s=>new Option(s,s)));
  $('citeModeLabel').hidden=!!edit || !natbib;
  $('citeMode').value='cite';
  citationStatus('');
  citeError();
  listCitations();
  citeDialog.showModal();
  (linked?$('citeSearch'):$('bibFile')).focus();
}
$('citeSearch').oninput=listCitations;
$('citeLibrary').onclick=()=>{
  const field=citation;
  if (field.busy) return;
  clearTimeout(field.timer);
  field.timer=field.job=null;
  citationStatus('');
  referenceLibrary.open(field);
};
function refreshCitationLibrary(field) {
  if (citation!==field) return;
  field.revision=revision;
  field.job=null;
  for (const [name,data] of Object.entries(doc.project.files))
    if (name.endsWith('.bib'))
      for (const entry of libraryEntries(name,data)) field.entries.set(entry.key,entry);
  listCitations();
}
$('citeMode').onchange=scheduleCitation;
$('bibFile').onchange=async e=>{
  const file=e.target.files[0],field=citation;
  field.library=null;
  field.entries.clear();
  field.selected.clear();
  citeError();
  listCitations();
  if (!file) return;
  try {
    if (!/^[A-Za-z0-9_][A-Za-z0-9_.-]{0,150}\.bib$/.test(file.name))
      throw Error('Use a simple .bib filename without spaces.');
    if (doc.project && Object.hasOwn(doc.project.files,file.name))
      throw Error('The project already contains this database. Link it in LaTeX source.');
    if (file.size>11000000) throw Error('Choose a .bib file smaller than 11 MB.');
    const source=new TextDecoder('utf-8',{fatal:true,ignoreBOM:true}).decode(await file.arrayBuffer());
    if (citation!==field || e.target.files[0]!==file) return;
    for (const entry of libraryEntries(file.name,source)) field.entries.set(entry.key,entry);
    if (!field.entries.size) throw Error('No BibTeX entries found in this file.');
    field.library={name:file.name,source};
    listCitations();
    $('citeSearch').focus();
  } catch(err) {citeError(err.message);}
};

function citationEdit(field) {
  const {at,selected,library,edit}=field;
  let left=doc.source.slice(0,at);
  const right=doc.source.slice(edit?.end??at);
  if (edit) {
    let command='';
    if (selected.size) {
      // Keep the original command, star, notes and surrounding whitespace.
      // Also preserve the separators of surviving keys, including CRLF.
      const added=new Set(selected);
      let body='';
      edit.keys.forEach((key,i)=>{
        if (!selected.has(key)) return;
        body+=(body?edit.separators[i-1]:'')+key;
        added.delete(key);
      });
      for (const key of added) body+=(body?(edit.separators[0]??','):'')+key;
      command=edit.prefix+body+edit.suffix;
    } else {
      // Remove just the joining space before punctuation or another space.
      if (/(?:^|[^\\])~$/.test(left) || (/[^\s\\] $/.test(left) && /^(?:[\s.,;:!?)]|$)/.test(right)))
        left=left.slice(0,-1);
    }
    return {project:doc.project,source:left+command+right,after:left.length+command.length};
  }
  const command='\\'+$('citeMode').value+'{'+[...selected].join(',')+'}';
  const inserted=(/[A-Za-z0-9})]$/.test(left)?' ':'')+command+(/^[A-Za-z0-9]/.test(right)?' ':'');
  const next=left+inserted+right;
  let project=doc.project;
  if (library) {
    const root=project?.root??doc.name;
    const files={...project?.files,[doc.name]:next,[library.name]:library.source};
    const ends=[...citationCode(files[root]).matchAll(/\\end\s*\{document\}/g)];
    if (ends.length!==1) throw Error('Add the bibliography commands in LaTeX source first.');
    const pos=ends[0].index,nl=files[root].includes('\r\n')?'\r\n':'\n';
    const style=$('bibStyleLabel').hidden?'':'\\bibliographystyle{'+$('bibStyle').value+'}'+nl;
    files[root]=files[root].slice(0,pos)+nl+style+'\\bibliography{'+library.name.slice(0,-4)+'}'+nl+
                files[root].slice(pos);
    project={...project,root,files};
  }
  return {project,source:library?project.files[doc.name]:next,after:at+inserted.length};
}

function citationStatus(message) {
  $('citeStatus').hidden=!message;
  $('citeStatus').textContent=message;
}
function activeCitation(field) {
  return citation===field && citeDialog.open && !$('libraryDialog').open && field.revision===revision &&
    field.name===doc.name && !draft();
}

// Only keep one render in flight and one latest choice. Apply waits on the
// exact same verified pages when the picker has already started the work.
function prepareCitation(field,{source,project}) {
  if (field.job?.source===source && field.job.project===project) return field.job.promise;
  const job={source,project};
  job.promise=typeset(source,field.revision+1,project);
  field.job=job;
  return job.promise;
}
async function warmCitation(field) {
  if (!activeCitation(field) || field.busy || field.warming) return;
  const proposal=citationEdit(field);
  if (proposal.source===doc.source || (!field.selected.size && !field.edit)) return;
  field.warming=true;
  const current=()=>activeCitation(field) && !field.busy && citationEdit(field).source===proposal.source;
  try {
    citationStatus('Updating references…');
    const layout=await prepareCitation(field,proposal);
    if (current()) citationStatus(layout.data.warnings?.length?'Check citation warnings':'Ready to apply');
  } catch {
    field.job=null;
    if (current()) citationStatus('Apply to check the citation');
  } finally {
    field.warming=false;
    if (activeCitation(field) && !field.busy && !field.timer && !current()) warmCitation(field);
  }
}
function scheduleCitation() {
  const field=citation;
  clearTimeout(field.timer);
  citationStatus('');
  citeError();
  // Linking a new database also changes the project and bibliography style.
  // Do that initial full build only on explicit submission.
  if (!$('bibLink').hidden || field.busy) return;
  field.timer=setTimeout(()=>{
    field.timer=null;
    warmCitation(field);
  },140);
}

citeDialog.onkeydown=e=>e.stopPropagation();
$('citeCancel').onclick=()=>citeDialog.close();
function enableCitationForm() {
  $('citeApply').textContent='Insert citation';
  for (const el of $('citeForm').elements) el.disabled=false;
}
citeDialog.onclose=()=>{
  clearTimeout(citation?.timer);
  citation=null;
  enableCitationForm();
  focusPage();
};
$('citeForm').onsubmit=async e=>{
  e.preventDefault();
  const field=citation;
  if ((!field.selected.size && !field.edit) || field.busy || !activeCitation(field)) return;
  clearTimeout(field.timer);
  field.busy=true;
  citeError();
  citationStatus('');
  $('citeApply').textContent='Typesetting…';
  for (const el of e.target.elements) if (el!==$('citeCancel')) el.disabled=true;
  try {
    const {project,source,after}=citationEdit(field);
    if (source===doc.source && project===doc.project) return citeDialog.close();
    const prepared=await prepareCitation(field,{source,project});
    if (!activeCitation(field)) return;
    const unresolved=prepared.data.warnings?.find(w=>w.includes("didn't find a database entry") && [...field.selected].some(k=>w.includes('"'+k+'"')));
    if (unresolved) throw Error(unresolved);
    const following=after+source.slice(after).match(/^ */)[0].length;
    const mapped=prepared.data.pages.some(p=>p.hits.some(([i,,,,,file])=>i===following && (!file || file===doc.name)));
    citeDialog.close();
    change(source,mapped?{offset:after}:null,doc.name,prepared,project);
  } catch(err) {
    field.job=null;
    if (field===citation) citeError(err.message);
  } finally {
    field.busy=false;
    if (field===citation) {
      enableCitationForm();
      countCitations();
    }
  }
};
