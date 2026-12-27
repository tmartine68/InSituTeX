const test=require('node:test');
const assert=require('node:assert/strict');
const fields=require('./caption-fields.js');
const refs=require('./label-refs.js');
const file='results/grid.tex';

function caption(body,{left='',right='',post='',pre='',kind='table',star=''}={}) {
  const head=pre+'\\begin{'+kind+'*}\r\n\\caption'+star+'[Short {nested}]{';
  const source=head+left+body+right+'}'+post+'\r\n\\end{'+kind+'*}';
  const info=fields.scan(source)(head.length,head.length+left.length+body.length+right.length,kind);
  const files={[file]:source}, index=refs.index(files);
  const field={file,kind,info,index};
  return {source,info,body:source.slice(info.a,info.b),
    apply:(key,update=false,value=body)=>fields.propose(field,value,key,update,files)};
}

test('adding a label to an optional-short caption preserves source trivia and comments',()=>{
  const fixture=caption('Value',{post:'% \\label{ignored}\r\n',pre:'% 🧪\r\n'});
  assert.equal(fixture.info.label,'');
  const edit=fixture.apply('tab:data',false,'New');
  assert.equal(edit.next,fixture.source.replace('Value}','New}\\label{tab:data}'));
  assert.equal(edit.next.slice(edit.start,edit.end),'New');
  assert.throws(()=>fixture.apply('bad key'),/letters/);
});

test('inline edges, comment gaps, escaped percent and spaced declarations keep exact spelling',()=>{
  for (const options of [
    {left:'  \\label  {fig:x}\r\n '},
    {right:' \r\n\\label {fig:x}  '},
    {post:' % label next\r\n  \\label {fig:x}'},
    {post:'% \\label{ignored}\r\n  \\label% keep\r\n{fig:x}'}
  ]) {
    const fixture=caption('90\\% total',{...options,kind:'figure'});
    assert.equal(fixture.body,'90\\% total');
    assert.equal(fixture.info.label,'fig:x');
    const edit=fixture.apply('fig:longer',false,'Updated');
    assert.equal(edit.next,fixture.source.replace('90\\% total','Updated').replace('fig:x','fig:longer'));
    assert.equal(fields.scan(edit.next)(edit.start,edit.end,'figure').label,'fig:longer');
    const removed=fixture.apply('');
    assert(!removed.next.includes('fig:x'));
    if (options.post?.includes('% keep')) assert(removed.next.includes('% keep'));
  }
});

test('a joint edit rebases the preview when references precede, follow and appear in the caption',()=>{
  const f=caption('Data \\ref{t}',{pre:'🧪 Table~\\ref{t}.\r\n',right:' \\label{t}',
    post:'\r\n\\ref{t} % \\ref{t} unchanged'});
  assert.throws(()=>f.apply('new'),/referenced/);
  assert.throws(()=>f.apply('',true),/referenced/);
  const result=f.apply('tab:long',true,'Revised \\ref{t}');
  const expected=f.source.replace('Data','Revised').replaceAll('{t}','{tab:long}').replace('% \\ref{tab:long}','% \\ref{t}');
  assert.equal(result.next,expected);
  assert.equal(result.next.slice(result.start,result.end),'Revised \\ref{tab:long} \\label{tab:long}');
});

test('unnumbered, detached, computed, nested or multiple labels stay out of the key field',()=>{
  for (const options of [
    {star:'*'},{post:'\\label{a}\\label{b}'},{post:'\\label{\\computed}'},
    {right:'\\emph{\\label{nested}}'},{post:'\\stepcounter{section}\\label{other}'},
    {left:'\\label{a}',post:'\\label{b}'},{post:'\\caption{second}'}
  ]) {
    const f=caption('Only text',options);
    assert.equal(f.info.editable,false);
    assert.throws(()=>f.apply('tab:new'),/source/);
    assert.equal(f.apply('',false,f.body.replace('Only','New')).next,f.source.replace('Only','New'));
  }
});

test('duplicate declarations and uncertain references cannot redirect an edit',()=>{
  for (const pre of ['\\label{tab:x}', '\\customref{tab:x}']) {
    const f=caption('Data',{pre,post:'\\label{tab:x}'});
    assert.throws(()=>f.apply('tab:other',true),/ambiguous/);
    assert.equal(f.apply('tab:x',false,'Other').next,f.source.replace('Data','Other'));
  }
});
