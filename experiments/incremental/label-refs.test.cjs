const test=require('node:test');
const assert=require('node:assert/strict');
const labelRefs=require('./label-refs.js');

test('cross-file updates touch only reference keys, including UTF-16 and CRLF offsets',()=>{
  const main='🧪 See \\ref* % key follows\r\n {fig:a}, \\pageref{fig:a} and \\ref{fig:ab}.\r\n';
  const other=String.raw`\caption{Test}\label  {fig:a} See \autoref{fig:a}, \nameref{fig:a}.`;
  const files={'main.tex':main,'sections/item.tex':other,'notes.bib':String.raw`\ref{fig:a}`};
  const {counts,uses,unsafe}=labelRefs.index(files);
  assert.deepEqual([...counts],[['fig:a',1]]);
  assert.equal(unsafe.size,0);
  assert.equal(uses.get('fig:ab').length,1);
  const refs=uses.get('fig:a');
  assert.equal(refs.length,4);
  for (const {file,start,end} of refs) assert.equal(files[file].slice(start,end),'fig:a');
  const updated=labelRefs.rename(files,refs,'fig:trial.2-A_0');
  assert.deepEqual(updated,{...files,
    'main.tex':main.replaceAll('{fig:a}','{fig:trial.2-A_0}'),
    'sections/item.tex':other.replaceAll('ref{fig:a}','ref{fig:trial.2-A_0}')});
  assert.equal(files['main.tex'],main);
  assert.equal(files['sections/item.tex'],other);
});

test('cleveref lists, ranges, hyperref and ordinary equation references',()=>{
  const source=String.raw`\cref{fig:x, tab:k,fig:x} \Cref*{tab:k, fig:x}
\crefrange{fig:x} {fig:y} and \Cpagerefrange{fig:y}{fig:x}.
\hyperref[fig:x]{fig:x} \eqref{fig:x} \vref[there]{fig:x} \labelcref{fig:x}`;
  const files={'chapter.tex':source};
  const {uses}=labelRefs.index(files);
  assert.equal(uses.get('fig:y').length,2);
  assert.equal(uses.get('tab:k').length,2);
  assert.equal(uses.get('fig:x').length,9);
  assert.equal(labelRefs.rename(files,uses.get('fig:x'),'tab:r')['chapter.tex'],
    source.replaceAll('fig:x','tab:r').replace('[tab:r]{tab:r}','[tab:r]{fig:x}'));
});

test('mask skips comments, control symbols, verbatim examples and displayed code',()=>{
  const samples=[
    String.raw`% \ref{x} \label{x}`,
    String.raw`\\ref{x} \\label{x}`,
    String.raw`\\% \ref{x}`,
    String.raw`\verb*|\label{x} \ref{x}|`,
    String.raw`\lstinline[language=TeX]!\ref{x}!`,
    String.raw`\mintinline{latex}|\ref{x}|`,
    String.raw`\string\ref{x}`,
    String.raw`\detokenize{\ref{x}}`,
    ...['comment','lstlisting','filecontents*','verbatim','Verbatim','minted'].map(env=>
      '\\begin{'+env+'}\r\n\\label{x} \\ref{x}\r\n\\end{'+env+'}')
  ].join('\r\n');
  const source=samples+'\r\n'+String.raw`90\% \ref{x} % \ref{x}`;
  const masked=labelRefs.mask(source);
  assert.equal(masked.length,source.length);
  assert.deepEqual(masked.match(/\r\n/g),source.match(/\r\n/g));
  assert(!masked.includes('\\label'));
  const files={'a.tex':source};
  const {counts,uses}=labelRefs.index(files);
  assert.equal(counts.size,0);
  assert.equal(uses.get('x').length,1);
  assert.equal(labelRefs.rename(files,uses.get('x'),'xyz')['a.tex'],
    samples+'\r\n'+String.raw`90\% \ref{xyz} % \ref{x}`);
});

test('duplicate declarations, unsupported commands and incomplete lists are identifiable',()=>{
  const source=String.raw`\label[figure]{fig:a} \customref{fig:a} \cref{b,\key} \crefrange{c}
  \ref{{d}} \cref{e,\macro{f}} \ref{g% comment
  h}`;
  const files={'a.tex':source,'b.tex':'\\label{fig:a}','c.sty':'\\label{fig:a}'};
  const {counts,uses,unsafe}=labelRefs.index(files);
  assert.equal(counts.get('fig:a'),2);
  assert.equal(uses.size,0);
  for (const key of ['fig:a','b','c','d','e','gh']) assert(unsafe.has(key),key);
});

test('invalid labels, overlapping edits and mixed keys fail without modifying files',()=>{
  const files={'main.tex':String.raw`\ref{a} \ref{b}`};
  const {uses}=labelRefs.index(files);
  const a=uses.get('a'),b=uses.get('b');
  assert.throws(()=>labelRefs.rename(files,a,'bad}'));
  assert.throws(()=>labelRefs.rename(files,[...a,...a],'other'));
  assert.throws(()=>labelRefs.rename(files,[...a,...b],'other'));
  assert.equal(files['main.tex'],String.raw`\ref{a} \ref{b}`);
});

test('only the disabled branches of balanced literal conditionals are hidden',()=>{
  const source=String.raw`\iffalse % \fi
  \label{x} \ref{x} \ifdefined\example \ref{x} \else \iftrue \ref{x}\fi \fi
\else \label{x} A~\ref{x} \fi
\iftrue B~\ref{x} \else \ref{x} \verb|\fi| \fi
\ifcustom C~\ref{x} \else D~\ref{x} \fi
\iffalse E~\ref{x}`.replaceAll('\n','\r\n');
  const files={'a.tex':source};
  const {uses,counts}=labelRefs.index(files);
  assert.equal(counts.get('x'),1);
  assert.equal(uses.get('x').length,5);
  assert.equal(labelRefs.rename(files,uses.get('x'),'y')['a.tex'],
    source.replaceAll(/([ABCDE]~\\ref)\{x\}/g,'$1{y}'));
});
