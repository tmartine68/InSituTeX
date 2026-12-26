const {test}=require('node:test');
const assert=require('node:assert/strict');
const {readFileSync}=require('node:fs');
const {join}=require('node:path');
const {runInNewContext}=require('node:vm');

const script=readFileSync(join(__dirname,'find.js'),'utf8');
const find=runInNewContext(script.slice(0,script.indexOf('window.documentFind='))+'\nfindText');
function row(text,y) {
  return [text,y,y+10,Array.from(text,(_,i)=>[10*i,10*i+9]).flat()];
}

test('Find escapes literal source commands, punctuation and regex characters',()=>{
  const query=String.raw`\cite{a.b+1} [x]? $`;
  const source=String.raw`\cite{axb+1} [x]? $ `+query.replace(' ','\r\n  ');
  assert.equal([...source.matchAll(find.pattern(query,true,false))].length,1);
  assert.equal(find.pattern('  ',false,false),null);
  assert.equal(find.pattern('Paper',false,true).test('paper'),false);
  assert.equal(find.pattern('Paper',false,false).test('paper'),true);
});

test('Search geometry follows UTF-16 offsets and whole printed glyphs',()=>{
  const {text,ink}=find.index([row('🧪 The oﬃce',0),row('is open.',15)],false);
  assert.equal(text,'🧪 The office is open.');
  const start=text.indexOf('ffi');
  const boxes=find.boxes(ink,start,start+3);
  assert.equal(boxes.length,1);
  assert.equal(boxes[0].x,70);
  assert.equal(boxes[0].right,79);
  assert.equal(find.boxes(ink,start,text.length).length,2);
});

test('Search handles a line wrap inside a word and literal hyphens',()=>{
  const rows=[row('inter-',0),row('action',12)];
  assert.equal(find.index(rows,false).text,'interaction');
  assert.equal(find.index(rows,true).text,'inter-action');
  assert.equal(find.index([row('well-known',0)],false).text,'well-known');
});

test('Replace All uses one snapshot, full paths, UTF-16 offsets and literal replacement strings',()=>{
  const file='chapters/a.tex',other='parts/a.tex';
  const files={[file]:'% 🧪\r\nCat cat.\r\n',[other]:'cat','main.tex':'untouched'};
  const before={...files},ranges=[];
  for (const [name,text] of Object.entries(files))
    for (const m of text.matchAll(find.pattern('cat',true,false)))
      ranges.push({name,a:m.index,b:m.index+m[0].length});
  const {updated,changed}=find.splice(files,ranges.reverse(),'cat$&');
  assert.equal(changed,3);
  assert.equal(updated[file],'% 🧪\r\ncat$& cat$&.\r\n');
  assert.equal(updated[other],'cat$&');
  assert.equal(updated['main.tex'],'untouched');
  assert.deepEqual(files,before);
  assert.equal(find.splice(files,ranges,'').updated[file],'% 🧪\r\n .\r\n');
  assert.equal(find.splice(files,ranges,'cat').changed,1);
});

test('No partial or duplicate source changes on invalid replacement ranges',()=>{
  const files={main:'alpha',second:'beta'};
  const first={name:'main',a:0,b:4};
  assert.throws(()=>find.splice(files,[first,first],'A'),/Overlapping/);
  assert.throws(()=>find.splice(files,[first,{name:'second',a:0,b:6}],'A'),/outdated/);
  assert.deepEqual(files,{main:'alpha',second:'beta'});
});
