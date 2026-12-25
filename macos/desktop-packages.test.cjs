// Run the Mac bridge with only the editor state it needs at launch.
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {runInNewContext} = require('node:vm');
const {join} = require('node:path');

const failure = {hidden:false, textContent:''}, body = {dataset:{state:'error'}};
const messages = [], changes = [];
const spacing = {
  value:'original', options:['original','1','1.5','2'].map(value=>({value})),
  dispatchEvent(event) {changes.push([event.type,this.value]); state.window.pageTeXDesktop.update();}
};
const source = String.raw`\documentclass{article}
\usepackage[utf8]{inputenc, graphicx} % \usepackage{ignored}
\usepackage{\indirect,../unsafe,-option}
\bibliographystyle{local}`;
const files = {'paper.tex':source, 'part.tex':'\\RequirePackage{amsmath}', 'local.bst':''};
const state = {
  Event, window:{webkit:{messageHandlers:{pageTeX:{postMessage(data){messages.push(data);}}}}},
  document:{body, querySelectorAll:()=>[], querySelector:()=>null, addEventListener(){},
    createElement:()=>({setAttribute(){}})},
  MutationObserver:class {}, $:id=>id==='notice'?failure:id==='spacing'?spacing:{after(){}},
  revision:1, saved:files, doc:{name:'paper.tex',source,project:{files}},
  input:{value:source}, draft:()=>state.input.value!==state.doc.source
};
runInNewContext(readFileSync(join(__dirname,'desktop.js'),'utf8'),state);
const packages=()=>Array.from(state.window.pageTeXDesktop.packageNames());
const direct=['article.cls','inputenc.sty','graphicx.sty','amsmath.sty'];
const missing=name=>"! LaTeX Error: File `"+name+"' not found.";

failure.textContent=['XeTeX', missing('via-macro.sty'), missing('article.cls'),
  "I couldn't open style file style-2.bst", "I couldn't open style file local.bst",
  missing('../unsafe.sty'), missing('--option.sty'), missing('bad;name.cls'),
  missing('part.tex'), missing('x'.repeat(81)+'.sty')].join('\r\n');
assert.deepEqual(packages(),['via-macro.sty','article.cls','style-2.bst',...direct.slice(1)]);
body.dataset.state='ready';
assert.deepEqual(packages(),direct);
const desktop=state.window.pageTeXDesktop;
assert.equal(messages.at(-1).spacing,'original');
desktop.command('spacing:1.5');
assert.equal(messages.at(-1).spacing,'1.5');
// A menu selection alone cannot add a dependency. The source edit does.
assert.deepEqual(packages(),direct);
state.input.value=state.doc.source=source+'\n\\usepackage{setspace}\n\\onehalfspacing\n';
state.doc.project.files={...files,'paper.tex':state.doc.source};
desktop.update();
assert.equal(messages.at(-1).edited,true);
const withSpacing=['article.cls','inputenc.sty','graphicx.sty','setspace.sty','amsmath.sty'];
assert.deepEqual(packages(),withSpacing);
desktop.command('spacing:1.5');
desktop.command('spacing:3');
spacing.disabled=true;
desktop.update();
assert(messages.at(-1).disabled.includes('spacing'));
desktop.command('spacing:2');
assert.deepEqual(changes,[['change','1.5']]);
spacing.disabled=false;
desktop.command('spacing:original');
assert.equal(messages.at(-1).spacing,'original');
assert.deepEqual(packages(),withSpacing);
state.input.value=state.doc.source=source;
state.doc.project.files=files;
desktop.update();
assert.equal(messages.at(-1).edited,false);
assert.deepEqual(packages(),direct);
body.dataset.state='error';
state.input.value='\\documentclass{book}';
assert.deepEqual(packages(),['book.cls','amsmath.sty']);
state.input.value=source;
files['part.tex']='\\usepackage{'+Array.from({length:70},(_,i)=>'p'+i).join(',')+'}';
assert.equal(packages().length,64);
assert.equal(packages()[0],'via-macro.sty');
