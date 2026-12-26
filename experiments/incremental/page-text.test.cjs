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
