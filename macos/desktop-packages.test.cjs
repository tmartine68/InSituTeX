// Run the Mac bridge with only the editor state it needs at launch.
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {runInNewContext} = require('node:vm');
const {join} = require('node:path');

const failure = {hidden:false, textContent:''}, body = {dataset:{state:'error'}};
const source = String.raw`\documentclass{article}
\usepackage[utf8]{inputenc, graphicx} % \usepackage{ignored}
\usepackage{\indirect,../unsafe,-option}
\bibliographystyle{local}`;
const files = {'paper.tex':source, 'part.tex':'\\RequirePackage{amsmath}', 'local.bst':''};
const state = {
  window:{webkit:{messageHandlers:{pageTeX:{postMessage(){}}}}},
  document:{body, querySelectorAll:()=>[], querySelector:()=>null, addEventListener(){},
    createElement:()=>({setAttribute(){}})},
  MutationObserver:class {}, $:id=>id==='notice'?failure:{after(){}},
  revision:1, saved:files, doc:{name:'paper.tex',source,project:{files}},
  input:{value:source}, draft:()=>state.input.value!==source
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
body.dataset.state='error';
state.input.value='\\documentclass{book}';
assert.deepEqual(packages(),['book.cls','amsmath.sty']);
state.input.value=source;
files['part.tex']='\\usepackage{'+Array.from({length:70},(_,i)=>'p'+i).join(',')+'}';
assert.equal(packages().length,64);
assert.equal(packages()[0],'via-macro.sty');
