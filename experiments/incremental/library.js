'use strict';

const referenceLibrary=(()=>{
  const dialog=$('libraryDialog'), search=$('librarySearch'), list=$('libraryList');
  const picker=$('libraryFile'), sort=$('librarySort'), fields=$('libraryFields');
  const types={article:'Journal article',book:'Book',booklet:'Booklet',inbook:'Book chapter',
    incollection:'Book section',inproceedings:'Conference paper',conference:'Conference paper (conference)',
    proceedings:'Conference proceedings',manual:'Manual',mastersthesis:'Master’s thesis',
    phdthesis:'Doctoral thesis',techreport:'Technical report',unpublished:'Unpublished work',misc:'Other'};
  const groups={
    article:'journal year volume number pages month',
    book:'editor publisher year address edition volume series isbn',
    inbook:'editor publisher year chapter pages address edition volume series isbn',
    incollection:'booktitle editor publisher year pages address volume series isbn',
    inproceedings:'booktitle editor year pages organization publisher address',
    proceedings:'editor year organization publisher address',
    techreport:'institution year number type address',
    phdthesis:'school year address type',manual:'organization year edition address',
    misc:'year howpublished publisher'
  };
  groups.conference=groups.inproceedings;
  groups.mastersthesis=groups.phdthesis;
  const labels={author:'Authors',editor:'Editors',booktitle:'Book or proceedings title',doi:'DOI',
    url:'URL',isbn:'ISBN',issn:'ISSN',howpublished:'Published in',annote:'Annotation',note:'Notes'};
  let model;
  const sources=()=>Object.entries(doc.project?.files??{}).filter(([n])=>n.endsWith('.bib'));
  const error=(message='')=>{
    $('libraryError').textContent=message;
    $('libraryError').hidden=!message;
  };

  // Treat "and" inside a protected organization name as literal text.
  // Only join the names again if the user actually changed this field.
  function names(text) {
    let depth=0, start=0;
    const parts=[];
    for (const m of text.matchAll(/[{}]|\s+and\s+/gi)) {
      if (m[0]==='{') depth++;
      else if (m[0]==='}') depth--;
      else if (!depth) {
        parts.push(text.slice(start,m.index));
        start=m.index+m[0].length;
      }
    }
    parts.push(text.slice(start));
    return parts.map(s=>s.replace(/\s+/g,' ').trim()).join('\n');
  }

  function actions(message) {
    const {busy,standalone,records,changed,current,parent}=model;
    const dirty=changed.size>0, available=!!records.length;
    dialog.dataset.dirty=String(dirty);
    dialog.dataset.mode=standalone?'standalone':'project';
    $('libraryApply').hidden=standalone || !available;
    $('libraryApply').disabled=busy || !dirty;
    $('libraryOpen').hidden=!!parent;
    $('libraryOpen').disabled=busy;
    $('librarySave').hidden=!available;
    $('librarySave').disabled=busy || !current || (!standalone && dirty);
    $('librarySave').title=current?'Save a separate copy of '+current.name:'Choose an entry first';
    $('libraryReset').disabled=busy || !changed.has(current);
    $('libraryClose').disabled=busy;
    $('libraryBody').inert=busy;
    $('libraryStatus').textContent=message??(!available?'':
      standalone?(dirty?'Save a copy to keep your changes.':'Separate database · The manuscript stays unchanged.'):
      dirty?changed.size+' edited '+(changed.size===1?'entry':'entries')+' · Apply to update the project.':
      'Save ZIP includes the edited databases. Save .bib As saves the selected database separately.');
  }

  function editor(record) {
    fields.replaceChildren();
    $('libraryKey').textContent=record.entry.key;
    const type=record.type;
    const options=Object.entries(types);
    if (!Object.hasOwn(types,record.entry.type.toLowerCase()))
      options.push([record.entry.type.toLowerCase(),record.entry.type]);
    $('libraryType').replaceChildren(...options.map(([value,title])=>new Option(title,value)));
    $('libraryType').value=type;
    $('libraryType').disabled=!!record.problem;
    $('libraryType').onchange=()=>{
      record.type=$('libraryType').value;
      edited(record);
      editor(record);
    };
    $('libraryOrigin').textContent=record.name+' · Citation key preserved';
    $('libraryProblem').hidden=!record.problem;
    $('libraryProblem').textContent=record.problem??'';
    const existing=new Map(record.entry.fields.map(f=>[f.name.toLowerCase(),f]));
    const common=['author','title',...(Object.hasOwn(groups,type)?groups[type]:groups.misc).split(' '),'doi','url'];
    // Keep all original fields accessible, including journal-specific ones.
    const extra=[...new Set([...existing.keys(),...record.edits.keys(),'keywords','abstract','note'])].filter(k=>!common.includes(k));
    function add(target,name) {
      const f=existing.get(name), people=name==='author'||name==='editor';
      const raw=f?.value??'';
      const initial=people && !f?.locked?names(raw):raw.replace(/\r\n?/g,'\n');
      const multiline=people || ['title','abstract','note','annote'].includes(name) || initial.includes('\n');
      const label=document.createElement('label');
      label.textContent=name==='number' && type==='article'?'Issue':
        labels[name]??name[0].toUpperCase()+name.slice(1);
      const el=document.createElement(multiline?'textarea':'input');
      el.name=name;
      el.autocomplete='off';
      if (multiline) el.rows=name==='abstract'?4:Math.max(2,Math.min(5,initial.split('\n').length));
      else if (['volume','year','number','pages','chapter','month'].includes(name)) label.dataset.size='short';
      else if (['address','publisher','isbn','issn','edition','organization'].includes(name)) label.dataset.size='medium';
      el.readOnly=!!record.problem || !!f?.locked;
      el.value=record.edits.get(name)??initial;
      label.append(el);
      const hint=f?.locked?'BibTeX expression · Edit in source':people?'One name per line. Keep group names in braces.':'';
      if (hint) {
        const note=document.createElement('small');
        note.textContent=hint;
        label.append(note);
      }
      el.oninput=()=>{
        if (el.readOnly) return;
        if (el.value===initial) record.edits.delete(name);
        else record.edits.set(name,el.value);
        edited(record);
      };
      target.append(label);
    }
    for (const name of common) add(fields,name);
    const more=document.createElement('details'), heading=document.createElement('summary'), group=document.createElement('div');
    heading.textContent='More fields';
    group.className='libraryExtra';
    for (const name of extra) add(group,name);
    more.append(heading,group);
    fields.append(more);
    $('libraryDetail').scrollTop=0;
  }

  function edited(record) {
    error();
    if (record.edits.size || record.type!==record.entry.type.toLowerCase()) model.changed.add(record);
    else model.changed.delete(record);
    list.querySelector('[aria-pressed=true]')?.toggleAttribute('data-changed',model.changed.has(record));
    actions();
  }

  function select(record,button) {
    model.current=record;
    list.querySelector('[aria-pressed=true]')?.setAttribute('aria-pressed','false');
    button?.setAttribute('aria-pressed','true');
    $('libraryRecord').hidden=!record;
    $('libraryNone').hidden=!!record;
    if (record) editor(record);
    else fields.replaceChildren();
    error();
    actions();
  }

  function populate(preferred) {
    const query=search.value.trim().toLowerCase().split(/\s+/);
    const matches=model.records.filter(r=>(!picker.value || r.name===picker.value) && query.every(q=>r.search.includes(q)));
    const column=sort.value;
    if (column!=='original') matches.sort((a,b)=>column==='year'?
      (Number.parseInt(b.year)||0)-(Number.parseInt(a.year)||0):a[column].localeCompare(b[column]));
    const active=matches.includes(preferred)?preferred:matches[0];
    $('libraryCount').textContent=matches.length+' of '+model.records.length+
      (model.records.length===1?' reference':' references');
    list.replaceChildren();
    // Build long lists in pages. Searching still considers the whole library.
    let offset=0, selected;
    function more() {
      $('libraryMore')?.remove();
      const chunk=document.createDocumentFragment();
      for (const r of matches.slice(offset,offset+150)) {
        const button=document.createElement('button'), title=document.createElement('strong');
        const byline=document.createElement('span'), year=document.createElement('small');
        button.className='libraryRow';
        button.dataset.key=r.entry.key;
        button.toggleAttribute('data-changed',model.changed.has(r));
        button.setAttribute('aria-pressed','false');
        title.textContent=r.title;
        byline.textContent=r.author||r.journal||r.name;
        year.textContent=[r.year,r.entry.key].filter(Boolean).join(' · ');
        button.title=[r.title,r.author,r.name].filter(Boolean).join('\n');
        button.append(title,byline,year);
        button.onclick=()=>select(r,button);
        if (r===active) selected=button;
        chunk.append(button);
        offset++;
      }
      if (offset<matches.length) {
        const button=document.createElement('button');
        button.id='libraryMore';
        button.textContent='Show more references';
        button.onclick=more;
        chunk.append(button);
      }
      list.append(chunk);
    }
    // Pin a requested citation instead of creating thousands of rows.
    const index=matches.indexOf(active);
    if (index>=150) matches.unshift(...matches.splice(index,1));
    more();
    select(active,selected);
    list.scrollTop=0;
    if (selected) selected.scrollIntoView({block:'nearest'});
  }

  function index(databases,standalone,parent,preferred) {
    const records=[], seen=new Map();
    for (const [name,text] of databases) {
      for (const entry of bibFields.parse(text)) {
        const summary=bibSummary(entry), key=entry.key.toLowerCase();
        const record={name,entry,type:entry.type.toLowerCase(),...summary,problem:entry.problem,edits:new Map(),
          search:[name,key,entry.type,...Object.values(summary)].join(' ').toLowerCase()};
        if (seen.has(key)) seen.get(key).problem=record.problem='Duplicate citation key. Resolve it in the BibTeX source.';
        seen.set(key,record);
        records.push(record);
      }
    }
    if (standalone && !records.length) throw Error('No BibTeX entries found in this file.');
    model={records,databases,standalone,parent,project:doc.project,name:doc.name,revision,changed:new Set()};
    $('libraryBody').hidden=!records.length;
    $('libraryEmpty').hidden=!!records.length;
    $('libraryEmptyInfo').textContent=databases.length?'No entries found. Check the database in LaTeX source.':
      Object.entries(doc.project?.files??{[doc.name]:doc.source}).some(([n,s])=>n.endsWith('.tex') && /\\begin\s*\{thebibliography\}/.test(citationCode(s)))?
      'This manuscript uses a manual reference list. Edit those items in LaTeX source, or open a separate database here.':
      'There is no linked database. Open a separate file to edit its references.';
    search.value='';
    sort.value='original';
    picker.replaceChildren(...databases.map(([name])=>new Option(name,name)));
    if (databases.length>1) picker.prepend(new Option('All databases','',true,true));
    picker.disabled=databases.length<2;
    const preferredRow=records.find(r=>r.name===preferred?.name && r.entry.key===preferred.entry.key)??
      records.find(r=>parent?.selected.has(r.entry.key))??records.find(r=>r.name===doc.name);
    populate(preferredRow);
  }

  function open(parent=null) {
    if (draft() || inFlight || revision!==rendered) return notice('Apply source edits and wait for typesetting first.');
    if (dialog.open) return;
    dialog.showModal();
    index(sources(),false,parent);
    (model.records.length?search:$('libraryChoose')).focus();
  }
  function canLeave() {
    return !model?.busy && (!model?.changed.size || confirm('Discard unapplied reference changes?'));
  }
  async function openFile(file) {
    if (!file || !canLeave()) return;
    try {
      if (!/\.bib$/i.test(file.name) || file.size>projectLimit) throw Error('Choose a .bib file up to 11 MB.');
      const text=new TextDecoder('utf-8',{fatal:true,ignoreBOM:true}).decode(await file.arrayBuffer());
      if (!dialog.open) open();
      if (dialog.open) {index([[file.name,text]],true); search.focus();}
    } catch (err) { if (dialog.open) error(err.message); else notice(err.message); }
  }

  function updatedFiles() {
    const result={};
    for (const [name,text] of model.databases) {
      const edits=[];
      for (const r of model.changed) if (r.name===name) {
        const changes=Object.create(null);
        for (const [field,value] of r.edits) {
          changes[field]=field==='author' || field==='editor'?
            value.split('\n').map(v=>v.trim()).filter(Boolean).join(' and '):value;
        }
        const type=r.type===r.entry.type.toLowerCase()?r.entry.type:r.type;
        edits.push({entry:r.entry,changes,type});
      }
      if (edits.length) result[name]=bibFields.patchMany(text,edits);
    }
    return result;
  }

  async function apply() {
    const state=model;
    if (state.busy || !state.changed.size || state.standalone) return;
    const current=()=>model===state && dialog.open && !draft() && state.project===doc.project &&
      state.name===doc.name && state.revision===revision;
    error();
    try {
      if (!current()) throw Error('The project has changed. Reopen the library.');
      const edited=updatedFiles();
      const files={...doc.project.files,...edited}, project={...doc.project,files};
      const source=files[state.name];
      state.busy=true;
      actions('Updating the bibliography and checking the manuscript…');
      const layout=await typeset(source,revision+1,project);
      if (!current()) throw Error('The project has changed. Reopen the library.');
      change(source,doc.cursor,doc.name,layout,project);
      if (state.parent) refreshCitationLibrary(state.parent);
      index(sources(),false,state.parent,state.current);
      actions(layout.data.warnings?.length?'Updated with citation warnings. Check the manuscript.':
        'Project updated. Save ZIP to keep all files or save this database separately.');
    } catch (err) {
      state.busy=false;
      actions();
      error(err.message);
    }
  }

  async function save() {
    const state=model, name=state.current?.name;
    if (!name || state.busy || (!state.standalone && state.changed.size)) return;
    error();
    try {
      const text=updatedFiles()[name]??new Map(state.databases).get(name);
      state.busy=true;
      actions('Saving '+name+'…');
      const savedCopy=await download(new Blob([text],{type:'application/x-bibtex;charset=utf-8'}),name);
      state.busy=false;
      if (savedCopy && state.standalone) index([[name,text]],true,null,state.current);
      actions(savedCopy?'Saved a copy of '+name+'.':undefined);
    } catch (err) {
      state.busy=false;
      actions();
      error(err.message);
    }
  }

  $('library').onclick=()=>open();
  $('libraryChoose').onclick=$('libraryOpen').onclick=()=>$('libraryInput').click();
  $('libraryInput').onchange=e=>{
    const file=e.target.files[0];
    e.target.value='';
    openFile(file);
  };
  search.oninput=()=>populate(model.current);
  picker.onchange=sort.onchange=()=>populate(model.current);
  $('libraryReset').onclick=()=>{
    model.current.edits.clear();
    model.current.type=model.current.entry.type.toLowerCase();
    model.changed.delete(model.current);
    select(model.current,list.querySelector('[aria-pressed=true]'));
    list.querySelector('[aria-pressed=true]').removeAttribute('data-changed');
  };
  $('libraryApply').onclick=apply;
  $('librarySave').onclick=save;
  $('libraryClose').onclick=()=>{if(canLeave())dialog.close();};
  dialog.oncancel=e=>{if(!canLeave())e.preventDefault();};
  dialog.onkeydown=e=>{
    e.stopPropagation();
    if ((e.ctrlKey||e.metaKey) && e.key.toLowerCase()==='s') {
      e.preventDefault();
      (model.standalone?$('librarySave'):$('libraryApply')).click();
    }
  };
  dialog.onclose=()=>{
    const parent=model.parent;
    model=null;
    list.replaceChildren();
    fields.replaceChildren();
    if (parent) $('citeSearch').focus();
    else focusPage();
  };
  return {open,openFile};
})();
