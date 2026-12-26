const {test}=require('node:test');
const assert=require('node:assert/strict');
const {readFileSync}=require('node:fs');
const {join}=require('node:path');
const {runInNewContext}=require('node:vm');

const source=readFileSync(join(__dirname,'live.js'),'utf8');
const {reusableHits,lineIndex}=runInNewContext(
  source.slice(source.indexOf('function reusableHits('),source.indexOf('function currentStop('))+
  '\n({reusableHits,lineIndex})');

function glyph(page,offset,x,y,end=offset+1) {
  return {page,p:{width:612},offset,end,x,right:x+6,y,bottom:y+10,mid:y+5};
}
const index=glyphs=>lineIndex(new Map(glyphs.map(g=>[g.offset,g])));

test('Retain only matching prefix and suffix boxes across an edited paragraph',()=>{
  const file='chapters/a.tex';
  const hits=[[5,10,10,16,20,file],[6,16,10,22,20,file],[8,10,30,16,40,file]];
  const p={width:612,height:792,hits};
  const entries=hits.map(([i,x,y,right,bottom])=>[i,{p,x,y,right,bottom}]);
  const changed={...p,hits:[hits[0],[6,16,10,21,20,file],[7,21,10,27,20,file],
                            [12,10,30,16,40,file]]};
  assert.deepEqual({...reusableHits(entries,changed)},{start:1,tail:1});
  assert.deepEqual({...reusableHits(entries,{...p,hits:[hits[0],hits[2]]})},{start:1,tail:1});
  assert.equal(reusableHits(entries,{...changed,height:740}),undefined);
  assert.equal(reusableHits(entries,{...p,hits:hits.map(h=>[...h.slice(0,5),'appendix/a.tex'])}),undefined);
});

test('Shift a cached row after reflow and recompute line numbers and ligature endpoints',()=>{
  const first={},last={};
  const a=glyph(first,0,10,10), b=glyph(last,2,10,10,5), c=glyph(last,5,16,10);
  const before=index([a,b,c]);
  const row=before.lines[1];
  const inserted=glyph(first,1,10,30);
  for (const g of [b,c]) { g.offset+=2; g.end+=2; }
  const next=index([a,inserted,b,c]);
  assert.equal(next.lines[2],row);
  assert.equal(next.ends.get(7),4);
  assert.equal(next.byOffset.has(5),false);
  assert.equal(next.byOffset.get(7).g,c);
  assert.equal(next.byOffset.get(7).line,2);
  assert.equal(next.byOffset.get(7).index,5);
  assert.deepEqual(Array.from(next.stops,e=>e.offset),[0,1,1,2,4,7,8]);
});

test('Changes to relative offsets, end edges or glyph membership rebuild rows',()=>{
  const page={}, a=glyph(page,2,10,10), b=glyph(page,3,16,10);
  const row=index([a,b]).lines[0];
  a.end=4;
  const split=index([a,b]);
  assert.notEqual(split.lines[0],row);
  assert.equal(split.ends.has(3),false);
  b.offset=4; b.end=5;
  const joined=index([a,b]);
  assert.deepEqual(Array.from(joined.stops,e=>e.offset),[2,4,5]);
  const replacement=glyph(page,4,20,40);
  const changed=index([a,replacement]);
  assert.equal(changed.lines.length,2);
  assert.equal(changed.byOffset.get(4).g,replacement);
});

test('Shifted hits rebind both source edges and require the exact previous map',()=>{
  const expand=runInNewContext(source.slice(source.indexOf('function expandShift('),
    source.indexOf('async function typeset('))+'\nexpandShift');
  const old={mapping:'base',pixels:'image',search:[['words']],
    hits:[[4,1,2,3,4,'a.tex',1],[5,3,2,5,4,'a.tex',1,8]]};
  const fresh=()=>({mapping:'changed',pixels:'image',shift:{file:'a.tex',delta:2,base:'base'}});
  const next=fresh();
  expand(next,old);
  assert.deepEqual(next.hits,[[6,1,2,3,4,'a.tex',1],[7,3,2,5,4,'a.tex',1,10]]);
  assert.equal(next.search,old.search);
  assert.equal(old.hits[1][7],8);
  for (const before of [undefined,{...old,mapping:'other'},{...old,pixels:'old'},
      {...old,hits:[[4,1,2,3,4,'b.tex',1]]}])
    assert.throws(()=>expand(fresh(),before),/previous page|Mismatched/);
});
