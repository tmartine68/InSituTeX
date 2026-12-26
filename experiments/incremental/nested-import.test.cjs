// Offline exercise of the ordinary browser folder picker and Mac reopen data.
const {test}=require('node:test');
const assert=require('node:assert/strict');
const {execFileSync}=require('node:child_process');
const {readFileSync}=require('node:fs');
const {join}=require('node:path');
const {runInNewContext}=require('node:vm');

function importer() {
  const core=readFileSync(join(__dirname,'live.js'),'utf8');
  const mac=readFileSync(join(__dirname,'../../macos/desktop.js'),'utf8');
  const scope={
    File, Uint8Array, TextDecoder, TextEncoder, atob, btoa, crypto,
    window:{}, revision:0, input:{}, saved:'', doc:{}, controls(){}, draft:()=>false,
    change(source,cursor,name,prepared,project){scope.doc={source,name,project};},
    status(){}, render(){}, bridge:{postMessage:async()=>scope.last}
  };
  const code=core.slice(core.indexOf('function projectName('),core.indexOf("$('folderCancel').onclick"));
  const archive=mac.slice(mac.indexOf('function projectFile('),mac.indexOf('function command('));
  runInNewContext(code+archive,scope);
  return scope;
}

const root='src/main.tex';
const main=['\\documentclass{styles/paper}', '\\usepackage{styles/sample}',
            '\\graphicspath{{assets/img/}}','\\begin{document}','\\input{chapters/a}',
            '\\include{appendix/a}','\\bibliography{references/library}',
            '\\bibliographystyle{plain}','\\end{document}'].join('\r\n');
const files={
  [root]:main,'chapters/a.tex':'Chapter.\n\\includegraphics{plot}',
  'appendix/a.tex':'Appendix.\r\n','references/library.bib':'% untouched',
  'styles/paper.cls':'\\LoadClass{article}\n','styles/sample.sty':'\\RequirePackage{graphicx}\n',
  'assets/img/plot.png':Buffer.from([0x89,0x50,0,0xff])
};
const folderEntry=(path,data)=>Object.assign(
  new File([data],path.split('/').at(-1),{lastModified:100}),{webkitRelativePath:'paper/'+path});
const selected=()=>new File([main],'main.tex',{lastModified:100});

test('linked paths only, unique graphic, root and byte-preserved text',async()=>{
  const editor=importer(), entries=Object.entries(files).map(([p,d])=>folderEntry(p,d));
  const unused=folderEntry('other/a.tex','');
  unused.arrayBuffer=()=>assert.fail('Unrelated file was read');
  await editor.readProject(selected(),[...entries,unused],{folder:true});
  assert.equal(editor.doc.name,root);
  assert.deepEqual({...editor.doc.project.files},{...files,'assets/img/plot.png':files['assets/img/plot.png'].toString('base64')});
  await assert.rejects(editor.readProject(selected(),[...entries,folderEntry('other/main.tex',main)],{folder:true}),/selected main/);
  await assert.rejects(editor.readProject(selected(),[...entries,folderEntry('plot.jpg','x')],{folder:true}),/More than one/);
});

test('resolve late style graphics directories and unbraced chapter inputs',async()=>{
  const editor=importer();
  const paper={'main.tex':'\\documentclass{article}\n\\usepackage{config/local}\n\\input chapters/a\n',
    'chapters/a.tex':'\\includegraphics{plot}',
    'config/local.sty':'\\graphicspath{{figures/}}',
    'figures/plot.png':Buffer.from([1,2,3])};
  const selected=Object.entries(paper).map(([p,d])=>folderEntry(p,d));
  await editor.readProject(selected[0],selected,{folder:true});
  assert.deepEqual({...editor.doc.project.files},{...paper,'figures/plot.png':'AQID'});
});

test('reject traversal, aliases, duplicate keys and directory collisions',async()=>{
  const editor=importer();
  for (const paths of [['../a.tex'],['.git/config'],['A/b.tex','a/d.tex'],['a/./b.tex'],
                       ['/absolute.tex'],['a.tex','a.tex'],['a.tex/child','a.tex'],['a\\b.tex'],
                       ['É/a.tex','e\u0301/a.tex'],['a/.GIT/c.tex'],['root//a.tex']])
    assert.throws(()=>editor.validateProjectPaths(paths),/path|Conflicting/);
  const bad=new File(['\\input{../unsafe}'],'main.tex');
  await assert.rejects(editor.readProject(bad,[bad]),/path/);
  assert.deepEqual(editor.doc,{});
});

test('reuse packages from the linked class and its styles without changing them',()=>{
  const core=readFileSync(join(__dirname,'live.js'),'utf8');
  const spacing=readFileSync(join(__dirname,'spacing.js'),'utf8');
  const citations=readFileSync(join(__dirname,'citations.js'),'utf8');
  const helpers=spacing+'\n'+citations.slice(citations.indexOf('function citationCode('),citations.indexOf('const citeDialog='))+
    core.slice(core.indexOf('function ensurePackage('),core.indexOf('function floatInsertion('));
  const {ensurePackage,documentSpacing}=runInNewContext(helpers+'\n({ensurePackage,documentSpacing})');
  const input={
    [root]:'\\documentclass[11pt]{classes/local}\r\n\\begin{document}\r\n\\input{chapters/a}\r\n\\end{document}\r\n',
    'classes/local.cls':'\\LoadClass{article}\n\\RequirePackage{styles/shared}\n',
    'styles/shared.sty':'\\RequirePackage{setspace}\n\\RequirePackage[textsize=small]{todonotes}\n',
    'chapters/a.tex':'Text.\n'
  };
  const linked={...input};
  assert.equal(ensurePackage(linked,root,'todonotes'),0);
  assert.equal(documentSpacing.change(linked,root,'2').source,
               input[root].replace('\\begin','\\doublespacing\r\n\\begin'));
  assert.deepEqual(linked,input);
  // An unrelated style file must not suppress either package insertion.
  const unrelated={...input,[root]:input[root].replace('classes/local','article')};
  assert(ensurePackage(unrelated,root,'todonotes')>0);
  assert(documentSpacing.change(unrelated,root,'2').source.includes('\\usepackage{setspace}'));
});

test('image replacements keep the directory and new inserts do not shadow nested images',()=>{
  const figures=readFileSync(join(__dirname,'figures.js'),'utf8');
  const graphicName=runInNewContext(figures.slice(figures.indexOf('function graphicName('),
                                                    figures.indexOf('function projectSize('))+'graphicName');
  const images={'images/Plot.jpg':'old','supplement/plot-2.png':'other'};
  assert.equal(graphicName('plot.png','new',images),'plot-3.png');
  assert.equal(graphicName('plot.png','new',images,'images/Plot.jpg'),'images/plot-3.png');
  assert.equal(graphicName('new.png','new',images,'images/Plot.jpg'),'images/new.png');
});

// The bridge only receives the app's own uncompressed, hash-verified ZIPs.
function zip(entries) {
  return execFileSync('python3',['-B','-c',[
    'from io import BytesIO',
    'import sys, zipfile',
    'data=BytesIO()',
    'with zipfile.ZipFile(data,"w") as z:',
    '    for path in sys.argv[1:]: z.writestr(path, path.encode())',
    'sys.stdout.buffer.write(data.getvalue())'
  ].join('\n'),...entries]);
}

test('nested ZIP and native folder reopen keep full paths even when File.name is flat',async()=>{
  const names=[root,'a/é.tex','b/é.tex','x/plot.png'];
  for (const archive of [true,false]) {
    const editor=importer();
    editor.last={root,archive,files:archive?{'renamed.zip':zip(names).toString('base64')}:
      Object.fromEntries(Object.entries(files).map(([n,d])=>[n,Buffer.from(d).toString('base64')]))};
    const last=await editor.reopen();
    assert.equal(last.main.name,'main.tex');
    await editor.readProject(last.main,last.files,{reopening:true,archive});
    assert.equal(editor.doc.project.root,root);
    assert.deepEqual(Object.keys(editor.doc.project.files).sort(),(archive?names:Object.keys(files)).sort());
    if (archive) for (const key of names.slice(0,3)) assert.equal(editor.doc.project.files[key],key);
  }
});

test('reject malformed or unsafe saved ZIPs before reopening',()=>{
  const editor=importer(), original=zip([root,'children/a.tex']);
  for (const paths of [[root,'../a.tex'],[root,'a.tex','A.tex'],[root,'src']])
    assert.throws(()=>editor.savedProject(zip(paths)),/path|Conflicting/);
  const entry=original.readUInt32LE(original.length-6);
  for (const pos of [0,8,30,entry,entry+42,entry+46,original.length-1]) {
    const data=Buffer.from(original);
    data[pos]^=1;
    assert.throws(()=>editor.savedProject(data),/ZIP/);
  }
  const link=Buffer.from(original);
  link.writeUInt16LE(0xa000,entry+40);
  assert.throws(()=>editor.savedProject(link),/ZIP/);
});
