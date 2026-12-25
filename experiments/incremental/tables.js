'use strict';

const tableDialog=$('tableDialog'), tableApply=$('tableApply');
let tableEdit;

function tableSize(id) {
  const input=$(id), n=input.valueAsNumber;
  if (!input.validity.valid || !Number.isInteger(n))
    throw Error('Enter a whole number from '+input.min+' to '+input.max+' for '+
                (id==='tableRows'?'rows.':'columns.'));
  return n;
}

function blankGrid(rows,columns) {
  // Each paragraph column wraps within its share of the current line.
  // Reserve both cell margins and every vertical rule. All settings are
  // local to the table environment and need no extra LaTeX packages.
  const width='\\dimexpr(\\linewidth-'+2*columns+'\\tabcolsep-'+(columns+1)+
    '\\arrayrulewidth)/'+columns+'\\relax';
  const lines=['\\renewcommand{\\arraystretch}{1.3}'];
  if (columns>8) lines.push('\\setlength{\\tabcolsep}{2pt}');
  lines.push('\\begin{tabular}{|*{'+columns+'}{p{'+width+'}|}}','\\hline');
  const row=' & '.repeat(columns-1)+' \\\\ \\hline';
  for (let i=0;i<rows;i++) lines.push(row);
  lines.push('\\end{tabular}');
  return lines.join('\n');
}

function tableBoxes(page,field,proposal) {
  const {rows,columns,bodyStart,bodyEnd,captionStart,captionEnd}=proposal;
  const cells=page.cells.filter(b=>b[6]===field.file && b[0]>=bodyStart && b[0]<bodyEnd);
  if (cells.length!==rows*columns) return [];
  const indices=new Set();
  const table=cells[0][7];
  for (const [start,x,y,right,bottom,end,,id,row,column] of cells) {
    if (start!==end || id!==table || row<1 || row>rows || column<1 || column>columns) return [];
    indices.add((row-1)*columns+column);
    // An ordinary empty-cell marker alone is only 8 x 10 points. Check
    // that the verified grid supplies a usable target for every cell.
    if (right-x<=8 || bottom-y<=10 || x<0 || y<0 || right>page.width || bottom>page.height)
      throw Error('The table does not fit on this page. Try fewer rows or columns.');
  }
  if (indices.size!==cells.length) return [];
  if (captionStart===undefined) return cells;
  const caption=page.captions.filter(b=>b[0]===captionStart && b[5]===captionEnd &&
    b[6]===field.file && b[7]==='table');
  return caption.length?[...caption,...cells]:[];
}

function activeTable(field) {
  return field && field===tableEdit && tableDialog.open && field.file===doc.name &&
    field.revision===revision && revision===rendered && !draft();
}
function tableError(message='') {
  $('tableError').hidden=!message;
  $('tableError').textContent=message;
  if (message) {
    $('tableStatus').textContent='Check table';
    $('tablePreview').replaceChildren();
  }
}

async function previewTable(field,proposal) {
  if (field.busy) {
    field.queued=proposal;
    return;
  }
  field.busy=true;
  const current=()=>activeTable(field) && field.version===proposal.version;
  try {
    const layout=await typeset(proposal.next,field.revision+1);
    if (!current()) return;
    if (layout.data.oversizedFloats>(pageLayout.data.oversizedFloats??0))
      throw Error('This table is taller than the available page. Try fewer rows or a shorter caption.');
    if (!showPageCrops(layout,$('tablePreview'),p=>tableBoxes(p,field,proposal),3))
      throw Error('Could not verify every cell and the caption together. Check the caption or try a smaller table.');
    field.prepared={...proposal,layout};
    $('tableStatus').textContent='Typeset preview';
    tableApply.disabled=false;
  } catch(err) {
    if (current()) tableError(err.message);
  } finally {
    field.busy=false;
    const queued=field.queued;
    field.queued=null;
    if (queued && activeTable(field)) previewTable(field,queued);
  }
}

function scheduleTable() {
  const field=tableEdit;
  if (!activeTable(field)) return;
  clearTimeout(field.timer);
  const version=++field.version;
  field.prepared=field.queued=null;
  tableApply.disabled=true;
  tableError();
  try {
    const rows=tableSize('tableRows'), columns=tableSize('tableColumns');
    const caption=$('tableCaption').value.trim(), label=$('tableLabel').value.trim();
    validateLabel(field,label,caption);
    if (label && !caption) throw Error('Add a caption so LaTeX can number and label the table.');
    const edit=floatInsertion(doc.source,field.at,'table',blankGrid(rows,columns),caption,label);
    $('tableStatus').textContent='Typesetting preview…';
    field.timer=setTimeout(()=>previewTable(field,{...edit,rows,columns,version}),350);
  } catch(err) {
    tableError(err.message);
  }
}
$('insertTable').onclick=()=>{
  const at=bodyCaret();
  if (at==null) return;
  tableEdit={file:doc.name,at,revision,version:0,mode:'table'};
  $('tableForm').reset();
  tableDialog.showModal();
  $('tableRows').select();
  scheduleTable();
};
$('tableForm').oninput=scheduleTable;
tableDialog.onkeydown=e=>{
  e.stopPropagation();
  if ((e.metaKey || e.ctrlKey) && e.key==='Enter') {
    e.preventDefault();
    tableApply.click();
  }
};
$('tableCancel').onclick=()=>tableDialog.close();
tableDialog.onclose=()=>{
  clearTimeout(tableEdit?.timer);
  tableEdit=null;
  $('tablePreview').replaceChildren();
  $('hint').textContent=pageHint();
  focusPage();
};
$('tableForm').onsubmit=e=>{
  e.preventDefault();
  const field=tableEdit;
  if (!activeTable(field) || !field.prepared) return;
  const {next,layout,bodyStart,bodyEnd}=field.prepared;
  const cursor=floatCursor(field.prepared,field.file);
  tableDialog.close();
  change(next,cursor,field.file,layout);
  const first=Array.from(pages.querySelectorAll('.cell')).find(el=>el.dataset.file===field.file &&
    +el.dataset.source>=bodyStart && +el.dataset.source<bodyEnd);
  first?.scrollIntoView({block:'nearest'});
};
