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

const acs='\\documentclass[journal=jctcce,manuscript=article,layout=onecolumn]{achemso}\n';
test('achemso uses its own setspace and runs the selected preset after the class reset',()=>{
  const source=acs+body;
  for (const [value,command] of [['1','\\setstretch{1}'],['1.5','\\onehalfspacing'],['2','\\doublespacing']]) {
    const next=rewrite(source,value);
    assert.equal(next,source.replace(begin,begin+'\n'+command));
    assert.equal(rewrite(next,value),next);
    assert.equal(rewrite(next,'original'),source);
    assert.equal(rewrite(next,'2'),source.replace(begin,begin+'\n\\doublespacing'));
  }
});

test('migrate an ignored preset in one edit and map positions across both changes',()=>{
  const source=(acs+pkg+'\n  \\onehalfspacing\n% 🧪 Preserve\n'+begin+' % opening\n'+
    '  \\input{part}\n\\end{document}\n').replaceAll('\n','\r\n');
  const base=source.replace('  \\onehalfspacing\r\n','');
  const files={'main.tex':source,'part.tex':'Some words.'};
  assert.equal(spacing.inspect(source).value,'original');
  // Selecting the old (ineffective) preset must still make the edit.
  const patch=spacing.change(files,'main.tex','1.5');
  assert.equal(patch.source,base.replace('  \\input','\\onehalfspacing\r\n  \\input'));
  assert.equal(rewrite(patch.source,'original'),base);
  for (const token of [pkg,'🧪',begin,'% opening','\\input','\\end']) {
    assert.equal(patch.map(source.indexOf(token)),patch.source.indexOf(token),token);
  }
  assert.equal(patch.map(source.length),patch.source.length);
  assert.deepEqual(files,{'main.tex':source,'part.tex':'Some words.'});
});

test('recognize only the literal ACS class, including commented multiline options',()=>{
  const root='\\documentclass[% ignore ]\n journal=jacsat,\n manuscript=article\n]{achemso}\n'+
    pkg+'\n\\doublespacing % keep this\n'+begin+'Text.\n\\end{document}';
  const after=rewrite(root,'1');
  assert.equal(after,root.replace('\\doublespacing','').replace(begin,begin+'\n\\setstretch{1}\n'));
  for (const line of ['% \\documentclass{achemso}','\\newcommand{\\example}{\\documentclass{achemso}}',
                      '\\usepackage{achemso}','\\documentclass{achemsoextra}']) {
    const input=doc+line+'\n'+body;
    assert.equal(rewrite(input,'2'),input.replace(begin,pkg+'\n\\doublespacing\n'+begin));
  }
});

test('ACS keeps local formatting, pre-existing body presets and comments intact',()=>{
  const main=acs+pkg+'\n'+begin+'\n% Keep\n\\onehalfspacing % note\n{\\singlespacing Table}\n\\end{document}';
  assert.equal(rewrite(main,'2'),main.replace('\\onehalfspacing','\\doublespacing'));
  assert.equal(rewrite(main,'original'),main.replace('\\onehalfspacing',''));
  const legacy=acs+'\\usepackage[doublespacing]{setspace}\n'+body;
  assert.equal(rewrite(legacy,'1'),acs+pkg+'\n'+body.replace(begin,begin+'\n\\setstretch{1}'));
  assert.throws(()=>rewrite(acs+'\\onehalfspacing\n\\doublespacing\n'+body,'1'),/main LaTeX/);
});
