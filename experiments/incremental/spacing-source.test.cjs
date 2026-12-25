const {test}=require('node:test');
const assert=require('node:assert/strict');
const {readFileSync}=require('node:fs');
const {join}=require('node:path');
const {runInNewContext}=require('node:vm');
const spacing=runInNewContext(readFileSync(join(__dirname,'spacing.js'),'utf8')+'\ndocumentSpacing');
const begin='\\begin{document}', pkg='\\usepackage{setspace}', doc='\\documentclass{article}\n';
const body=begin+'\nSome prose.\n\\end{document}\n';
function rewrite(source,value,child={}) {
  const files={'main.tex':source,...child};
  const result=spacing.change(files,'main.tex',value);
  assert.equal(files['main.tex'],source);
  if (result) assert.equal(spacing.inspect(result.source).value,value);
  return result?.source??source;
}

test('ignore comments, macro definitions and local stretches',()=>{
  const head=doc+'% \\begin{document} \\doublespacing\n'+
    '\\newcommand{\\unused}{\\usepackage{setspace}}\n\\newcommand{\\preset}{%\n\\doublespacing\n}\n';
  const text=body.replace('Some prose.','{\\singlespacing Some prose.}');
  const input=(head+text).replaceAll('\n','\r\n');
  const next=rewrite(input,'1.5');
  const marker='\r\n'+begin;
  assert.equal(next,input.replace(marker,'\r\n'+pkg+'\r\n\\onehalfspacing'+marker));
  assert.equal(rewrite(next,'1.5'),next);
  assert.equal(rewrite(next,'original'),input.replace(marker,'\r\n'+pkg+marker));
});

test('reuse shared packages and never change included sources',()=>{
  const root=doc+'\\input{style}\n'+body;
  const children={'style.tex':'\\input{packages.tex}\n','packages.tex':'\\RequirePackage{setspace,amsmath}\n'};
  const next=rewrite(root,'2',children);
  assert.equal(next,root.replace(begin,'\\doublespacing\n'+begin));
  assert.equal(rewrite(next,'original',children),root);
  assert.equal(rewrite(doc+pkg+body,'2'),doc+pkg+'\n\\doublespacing\n'+body);
});

test('change one package option without stripping the others',()=>{
  for (const opts of ['doublespacing','nodisplayskipstretch,doublespacing','doublespacing,nodisplayskipstretch']) {
    const source=doc+'\\usepackage['+opts+']{setspace} % rest\n'+body;
    assert.equal(spacing.inspect(source).value,'2');
    assert.equal(rewrite(source,'1.5'),source.replace('doublespacing','onehalfspacing'));
    assert.equal(rewrite(source,'original'),source.replace('['+opts+']',opts.includes(',')?'[nodisplayskipstretch]':''));
  }
});

test('preserve comments and separate control words from adjacent text',()=>{
  const head=doc+pkg+'\n';
  const source=head+'  \\singlespacing % author\n'+body;
  assert.equal(rewrite(source,'2'),source.replace('singlespacing','doublespacing'));
  assert.equal(rewrite(source,'original'),source.replace('\\singlespacing',''));
  assert.equal(rewrite(head+begin+'\\setstretch{1}Hello','2'),head+begin+'\\doublespacing Hello');
  assert.equal(rewrite(head+begin+'\n% note\n\\onehalfspacing\nText','1'),head+begin+'\n% note\n\\setstretch{1}\nText');
});

test('decline ambiguous global presets',()=>{
  for (const text of ['\\singlespacing\n\\doublespacing\n'+body,
    '\\iftrue\n\\doublespacing\n\\fi\n'+body, '\\doublespacing\n\\linespread{1.1}\n'+body,
    begin+'\n\\onehalfspacing\n\\singlespacing\nText','% '+begin+'\nText']) {
    assert.throws(()=>rewrite(doc+pkg+'\n'+text,'1.5'),/main LaTeX/);
  }
  const layered=doc+'\\usepackage[doublespacing]{setspace}\n\\onehalfspacing\n'+body;
  assert.throws(()=>rewrite(layered,'original'),/main LaTeX/);
});
