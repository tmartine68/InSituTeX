// Run with node experiments/incremental/bib-fields.cjs. No TeX or server needed.
const assert=require('node:assert/strict');
const test=require('node:test');
const {parse,patch,patchMany}=require('./bib-fields.js');

const db='\ufeff'+[
  '% @book{example, title={Ignored}}',
  '@comment{An example @misc{other, author = {Jane}}}',
  '@string{chem = "Chemistry"}',
  '@preamble{ "Testing (a)" # chem }',
  '@Article (G:1,',
  '  Author = {Bell, Jane and {Ice and Water Group}},',
  '  Title = "G{\\"o}del and {NASA} (Part I)",',
  '  journal = chem # " Letters",',
  '  Month = jan,',
  '  year = 2001,',
  '  note = {100\\% complete, title = {False positive},',
  '@book{never, title = {Within a note}}},',
  ')',
  '@misc{elsewhere, Title={Same study}, year=2001}',
  ''
].join('\r\n');

test('parse literal, numeric and symbolic values and skip hidden entry-like text',()=>{
  const entries=parse(db);
  assert.deepEqual(entries.map(e=>[e.type,e.key,e.problem]),[
    ['Article','G:1',undefined],['misc','elsewhere',undefined]
  ]);
  const first=entries[0];
  assert.equal(first.start,db.indexOf('@Article'));
  assert.equal(first.end,db.indexOf('\r\n@misc{elsewhere'));
  assert.deepEqual(first.fields.map(f=>[f.name,f.value,f.locked]),[
    ['Author','Bell, Jane and {Ice and Water Group}',false],
    ['Title','G{\\"o}del and {NASA} (Part I)',false],
    ['journal','chem # " Letters"',true],
    ['Month','jan',true],
    ['year','2001',false],
    ['note','100\\% complete, title = {False positive},\r\n@book{never, title = {Within a note}}',false]
  ]);
  for (const field of ['month','journal'])
    assert.throws(()=>patch(db,first,{[field]:'Other'}),/expressions/);
});

test('apply multiple changes in reverse order with CRLF and no unrelated rewrites',()=>{
  const [first,last]=parse(db);
  const revised=patchMany(db,[
    {entry:last,changes:{title:'Other {DNA}',year:'in press',pages:'4--12'}},
    {entry:first,changes:{author:'Bell, Jo',title:'An {NMR} experiment',year:'1998',doi:'10.1234/example'}}
  ]);
  assert.equal(revised,db.replace('Bell, Jane and {Ice and Water Group}','Bell, Jo')
    .replace('G{\\"o}del and {NASA} (Part I)','An {NMR} experiment')
    .replace('year = 2001','year = 1998')
    .replace('\r\n)','\r\n  doi = {10.1234/example},\r\n)')
    .replace('Same study','Other {DNA}').replace('year=2001','year={in press}, pages={4--12}'));
  assert.equal(patchMany(revised,[]),revised);
  assert.throws(()=>patch(revised,last,{year:'2003'}),/changed/);
  assert.throws(()=>patchMany(db,[{entry:first,changes:{}},{entry:first,changes:{}}]),/once/);
});

test('preserve mixed line endings and untouched spacing when given textarea strings',()=>{
  const s='@misc{m,\r\n\tTiTLe  =  {First\r\nSecond\nThird}, % keep this\r\n}';
  const [entry]=parse(s);
  assert.equal(patch(s,entry,{title:'First\nSecond\nThird',month:''}),s);
  assert.equal(patch(s,entry,{title:'One\nTwo\nThree\nFour',url:'https://example.org'}),
    '@misc{m,\r\n\tTiTLe  =  {One\r\nTwo\nThree\r\nFour}, % keep this\r\n\turl  =  {https://example.org},\r\n}');
  const inline='@misc{a,note={line} % keep\n}';
  assert.equal(patch(inline,parse(inline)[0],{year:'2001'}),'@misc{a,note={line}, % keep\n  year={2001}\n}');
});

test('change only the reference type token and requested fields',()=>{
  const source='@  MisC (Paper,\r\n  TiTle={Keep {NMR}}, year=2010, extra="Stay")';
  const [entry]=parse(source);
  const edit=type=>patchMany(source,[{entry,type,changes:{year:'2024'}}]);
  assert.equal(edit('article'),source.replace('MisC','article').replace('2010','2024'));
  assert.throws(()=>edit('comment'),/reference type/);
  assert.throws(()=>edit('book{new,'),/reference type/);
});

test('preserve quotes where safe and keep punctuation and nested TeX inside one literal',()=>{
  const s='@book{x,title="Old",year=17,chapter={1}}@misc(y,title={Next})';
  const [entry]=parse(s);
  assert.equal(patch(s,entry,{title:'A {"quoted"} word',year:'23'}),
    s.replace('Old','A {"quoted"} word').replace('17','23'));
  const title='A "quoted" word, author={Text} # @misc{notARecord}';
  const changed=patch(s,entry,{title,year:'',chapter:''});
  assert.equal(changed,'@book{x,title={'+title+'},year={},chapter={}}@misc(y,title={Next})');
  assert.equal(parse(changed).length,2);
  for (const text of ['A {bad title','Bad } braces {','},year=2025,title={'])
    assert.throws(()=>patch(s,entry,{title:text}),/braces/);
  assert.throws(()=>patch(s,entry,{title:'invalid\0value'}),/invalid character/);
  assert.throws(()=>patch(s,entry,{'year = 2222, title':'oops'}),/Invalid/);
});

test('refuse malformed entries, duplicate fields and duplicate keys',()=>{
  for (const s of [
    '@book{a,title={x},TITLE={y}}',
    '@misc{a,title="Missing end}',
    '@misc{a,title={Missing end}',
    '@misc{a,title={Bad} note={missing comma}}',
    '@misc{a,title=,}',
    '@misc{a,title="one" # }',
    '@misc{a,year=123} @article{A,title={Ambiguous}}'
  ]) {
    const entries=parse(s);
    assert(entries.length>0);
    for (const entry of entries) {
      assert(entry.problem,s);
      assert.throws(()=>patch(s,entry,{title:'Replacement'}));
    }
  }
  assert.equal(parse('@book{a,title={bad\n@book{fake,title={inside}}').length,1);
});

test('insert fields in empty records and respect compact or indented styles',()=>{
  for (const [s,result] of [
    ['@misc{x,}','@misc{x, title = {A}, year = {2025}}'],
    ['@misc(x)','@misc(x, title = {A}, year = {2025})'],
    ['@misc{x,author={B}}','@misc{x,author={B},title={A},year={2025}}'],
    ['@misc{x,\n  author = {B},\n}','@misc{x,\n  author = {B},\n  title = {A},\n  year = {2025},\n}']
  ]) assert.equal(patch(s,parse(s)[0],{title:'A',year:'2025'}),result);
});
