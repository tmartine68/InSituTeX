const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const text=vm.runInNewContext(fs.readFileSync(path.join(__dirname,'page-text.js'),'utf8')+'\npageText');

test('ordinary parentheses and punctuation stay literal, reserved characters print as text',()=>{
  const phrase='(ABC: not sure) a+b=2 / who? @home; 4*3!';
  assert.equal(text.toSource(phrase),phrase);
  assert(!text.needsMapping(phrase));
  assert.equal(text.toSource('50% & $5_ #{} \\^~|<>[]`'),
    '50\\% \\& \\$5\\_ \\#\\{\\} \\textbackslash{}\\textasciicircum{}\\textasciitilde{}'+
    '\\textbar{}\\textless{}\\textgreater{}{[}{]}\\textasciigrave{}');
});

test('every printed character has one forward and backward step even before the next layout',()=>{
  const chars=[...Array.from({length:95},(_,i)=>String.fromCharCode(i+32)),'é','🧪','\\','%','{','}'];
  const source=text.toSource(chars.join(''));
  assert.equal(text.toPage(source),chars.join(''));
  let at=0;
  for (const ch of chars) {
    const next=text.after(source,at,source.length);
    assert.equal(source.slice(at,next),text.toSource(ch));
    assert.equal(text.before(source,next,0),at);
    at=next;
  }
  assert.equal(at,source.length);
  assert.equal(text.before('\\%',1,1),0);
  assert.equal(text.after('\\%',0,1),1);
});

test('escaped or Unicode prose needs glyph verification, comments and ordinary email do not',()=>{
  assert(text.needsMapping('Price \\$1 or 5\\%'));
  assert(text.needsMapping('José'));
  assert(!text.needsMapping('% Price \\$1 or 5\\% 🧪\n\\texttt{a-b@x.org}'));
  for (const c of ['\0','\x08','\uD800','\uDC00']) assert.throws(()=>text.toSource('bad'+c));
  assert.equal(text.toSource('a\r\nb\tc'),'a\r\nb\tc');
});

test('a split at either edge of a printed space preserves local line endings and joins exactly',()=>{
  for (const gap of ['', ' ', '    ', '\t', ' \n ', '\t\r\n  ', '\r']) {
    const source='Alpha'+gap+'Beta';
    const left=i=>i===5, right=i=>i===5+gap.length;
    const nl=gap.match(/\r\n?|\n/)?.[0]??'\n';
    for (const at of [5,5+gap.length]) {
      for (const br of [nl+nl,'\\\\{}'+nl]) {
        const patch=text.split(source,at,br.startsWith('\\'),left,right);
        assert.equal(patch.source,'Alpha'+br+'Beta');
        assert.equal(patch.offset,5+br.length);
        assert.equal(patch.paragraph,undefined);
        const joined=text.join(patch.source,patch.offset,left,i=>i===patch.offset,patch.restore);
        assert.equal(joined.source,source);
        assert.equal(joined.offset,at);
      }
    }
  }
});

test('an empty paragraph keeps the existing separator and closing commands intact',()=>{
  for (const tail of ['','\n\nBeta','\r\n\r\n  Beta','\\end{document}','\n\\begin{figure}']) {
    const left=i=>i===5, right=i=>i===5+tail.length && tail.endsWith('Beta');
    const patch=text.split('Alpha'+tail,5,false,left,right);
    const nl=tail.startsWith('\r')?'\r\n':'\n';
    assert.equal(patch.source,'Alpha'+nl+nl+tail);
    assert.equal(patch.paragraph,5);
    assert.equal(text.join(patch.source,patch.offset,left,right,patch.restore).source,'Alpha'+tail);
  }
});

test('Backspace and forward Delete join the same breaks from opposite edges',()=>{
  for (const gap of ['\n\n',' \r\n\t\r\n  ','\n\n\n','\\par ',' \\\\','\\\\{}\n']) {
    const at=5+gap.length;
    const join=tail=>text.join('Alpha'+gap+tail,at,i=>i===5,i=>i===at);
    assert.equal(join('Beta').source,'Alpha Beta');
    assert.equal(join('Beta').offset,6);
    assert.equal(join('.').source,'Alpha.');
    const forward=tail=>text.joinForward('Alpha'+gap+tail,5,i=>i===5,i=>i===at);
    assert.equal(forward('Beta').source,'Alpha Beta');
    assert.equal(forward('Beta').offset,5);
    assert.equal(forward('.').source,'Alpha.');
  }
  for (const gap of [' ', '\n', '\r\n', ' % comment\n\n', '\\par', '\\\\* ', '\\\\[3pt]\n',
                     '\\label{x}\n\n', ' $a$ ', '\\todo{check}\n\n', '}\\par ']) {
    const at=5+gap.length;
    assert.equal(text.join('Alpha'+gap+'Beta',at,i=>i===5,i=>i===at),undefined,gap);
    assert.equal(text.joinForward('Alpha'+gap+'Beta',5,i=>i===5,i=>i===at),undefined,gap);
  }
});

test('forward Delete requires both body edges and only removes the break in front of the cursor',()=>{
  const source='Alpha  \r\n\r\n  Beta';
  const next=source.indexOf('Beta'), left=i=>i===5, right=i=>i===next;
  assert.equal(text.joinForward(source,7,left,right).source,'Alpha Beta');
  assert.equal(text.joinForward(source,next,left,right),undefined);
  assert.equal(text.joinForward(source,5,left,()=>false),undefined);
  assert.equal(text.joinForward(source,5,()=>false,right),undefined);
  assert.equal(text.joinForward('Alpha\n\n',5,left,()=>false),undefined);
  const empty=text.split(source,5,false,left,right);
  const patch=text.joinForward(empty.source,empty.offset,left,i=>i===next+4,empty.paragraph);
  assert.equal(patch.source,'Alpha\r\n\r\nBeta');
  assert.equal(patch.offset,empty.offset);
});

test('no inferred body edges across a protected field, macro, comment or file boundary',()=>{
  const no=()=>false, left=i=>i===5;
  assert.equal(text.split('Alpha Beta',6,false,no,i=>i===6),undefined);
  assert.equal(text.split('Alpha\n\nBeta',7,false,left,i=>i===7),undefined);
  assert.equal(text.join('Alpha\n\nBeta',7,left,no),undefined);
  assert.equal(text.join('Alpha\n\nBeta',7,no,i=>i===7),undefined);
  for (const tail of [' Beta','\\cite{x}','% note',' $x$','}', '\\textit{word}']) {
    assert.equal(text.split('Alpha'+tail,5,false,left,no),undefined);
    assert.equal(text.split('Alpha'+tail,5,true,left,no),undefined);
  }
});
