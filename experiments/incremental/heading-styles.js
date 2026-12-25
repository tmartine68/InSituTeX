'use strict';

// The original titles, sectioning commands and moving arguments stay intact.
// Print the title with its style at maketitle, after PDF metadata is set.
// For sectioning, change only the display format and restore it immediately
// afterwards, without grouping away the counter, label or after-heading state.
const headingSupport={
  Title:String.raw`\newcommand{\InSituTeXUseTitle}[1]{%
  \let\InSituTeX@title\@title
  \def\@title{\@parboxrestore\begin{#1}\noindent\InSituTeX@title\end{#1}}}`,
  BigTitle:String.raw`\newcommand{\InSituTeXUseBigTitle}[1]{%
  \let\InSituTeX@title\bigtitle
  \def\bigtitle##1{\let\bigtitle\InSituTeX@title
    \bigtitle{\begin{#1}\noindent##1\end{#1}}}}`,
  Heading:String.raw`% Read the font and spacing from the same named paragraph environment.
\def\InSituTeX@open\par\vspace#1#2\@nil{\def\InSituTeX@before{#1}\def\InSituTeX@font{#2}}
\def\InSituTeX@close\par\vspace#1\@nil{\def\InSituTeX@after{#1}}
\newcommand{\InSituTeXUseHeading}[2]{%
  \expandafter\let\expandafter\InSituTeX@a\csname #1\endcsname
  \expandafter\let\expandafter\InSituTeX@b\csname end#1\endcsname
  \expandafter\InSituTeX@open\InSituTeX@a\@nil
  \expandafter\InSituTeX@close\InSituTeX@b\@nil
  \@ifpackageloaded{titlesec}{%
    \expandafter\let\expandafter\InSituTeX@format\csname ttlf@#2\endcsname
    \expandafter\let\expandafter\InSituTeX@space\csname ttls@#2\endcsname
    \def\InSituTeX@set##1##2##3\@nil{%
      \@namedef{ttlf@#2}{##1{##2\InSituTeX@font}##3}}%
    \expandafter\InSituTeX@set\InSituTeX@format\@nil
    \def\InSituTeX@gaps##1##2##3##4##5{%
      \@namedef{ttls@#2}{{##1}{##2}{\InSituTeX@before}{\InSituTeX@after}{##5}}}%
    \expandafter\InSituTeX@gaps\InSituTeX@space
    \def\InSituTeXEndHeading{%
      \expandafter\let\csname ttlf@#2\endcsname\InSituTeX@format
      \expandafter\let\csname ttls@#2\endcsname\InSituTeX@space}%
  }{%
    \let\InSituTeX@start\@startsection
    \ifdim\InSituTeX@before=\z@ \def\InSituTeX@before{1sp}\fi
    \ifdim\InSituTeX@after=\z@ \def\InSituTeX@after{1sp}\fi
    \def\@startsection##1##2##3##4##5##6{%
      \InSituTeX@start{##1}{##2}{##3}{-\InSituTeX@before}{\InSituTeX@after}{##6\InSituTeX@font}}%
    \def\InSituTeXEndHeading{\let\@startsection\InSituTeX@start}}}`
};

// Only a cursor or selection within the displayed argument targets a
// heading. In particular, never put formatting into a running head, label
// or PDF bookmark. Require complete command lines for reversible changes.
function headingTarget({rows,offsets},begin,end,styles) {
  const a=selection?.a??doc.cursor.offset, b=selection?.b??a;
  const row=offsets.findLastIndex(n=>n<=a);
  for (let i=row;i>=0 && rows[i].trim();i--) {
    const head=rows[i].match(/^\s*\\(title|bigtitle|(?:sub)?section\*?)\s*(?:\[[^\[\]{}%]*\]\s*)?\{/);
    if (!head) continue;
    const kind=head[1].replace('*','');
    const start=offsets[i]+head[0].length;
    if (start>a || i>=end || (kind!=='title' && i<=begin)) return;
    let depth=1;
    const tokens=/\\.|%[^\r\n]*|[{}]/g;
    tokens.lastIndex=start;
    for (let token; (token=tokens.exec(doc.source));) {
      if (token[0]==='{') depth++;
      if (token[0]==='}' && --depth===0) break;
    }
    if (depth || b>=tokens.lastIndex) return;
    let first=i, last=offsets.findLastIndex(n=>n<tokens.lastIndex);
    const rest=rows[last].slice(tokens.lastIndex-offsets[last]);
    if (!/^\s*(?:\\label\s*\{[^{}%]+\}\s*)*(?:%.*)?$/.test(rest)) return;
    const type=kind==='title'?'Title':kind==='bigtitle'?'BigTitle':'Heading';
    if (kind==='title') {
      const uses=rows.flatMap((s,j)=>j>i && j>begin && j<end && /^\s*\\maketitle\s*(?:%.*)?$/.test(s)?[j]:[]);
      if (uses.length!==1) return;
      first=last=uses[0];
    }
    const prior=rows[first-1]??'';
    const marker=prior.match(/^\\(InSituTeX|PageTeX)Use(Title|BigTitle|Heading)\{((?:InSituTeX|PageTeX)\w+)\}(?:\{(section|subsection)\})?$/);
    if (marker && (!styles.has(marker[3]) || marker[2]!==type ||
        marker[4]!==(type==='Heading'?kind:undefined))) return;
    if (!marker && /^\\(?:InSituTeX|PageTeX)Use/.test(prior)) return;
    const prefix=marker?.[1]??'InSituTeX';
    if (type==='Heading') {
      const closing=rows[last+1]?.match(/^\\(InSituTeX|PageTeX)EndHeading$/);
      if (marker?.[1]!==closing?.[1]) return;
    }
    return {kind,type,prefix,id:marker?.[3],first,last,start,stop:tokens.lastIndex-1};
  }
}

function headingPatches(field,files,id,clear,patches) {
  const {heading,root,file,main,active,begin}=field;
  const {type,kind,prefix,first,last}=heading;
  const {rows,offsets,nl}=active;
  const call='\\'+prefix+'Use'+type, close='\\'+prefix+'EndHeading';
  const section=type==='Heading';
  // Adapt only the generated template. A legacy helper must still match
  // byte for byte before a style operation can remove or reuse it.
  const template=headingSupport[type].replaceAll('InSituTeX',prefix);
  const helper=('\\makeatletter\n'+template+'\n\\makeatother\n').replaceAll('\n',main.nl);
  const preamble=files[root].slice(0,main.offsets[begin]);
  const pos=preamble.indexOf(helper);
  if (pos<0) {
    if (heading.id || Object.entries(files).some(([n,s])=>n.endsWith('.tex') &&
        (s.includes(call) || (section && s.includes(close)))))
      throw Error('The heading format has been customized. Edit it in LaTeX source.');
    patches.push({name:root,start:main.offsets[begin],end:main.offsets[begin],text:helper});
  } else if (clear) {
    // Drop the exact generated helper only when removing its last use.
    const uses=Object.entries(files).filter(([n])=>n.endsWith('.tex'))
      .reduce((count,[,text])=>count+text.split(call+'{').length-1,0);
    if (uses===1) patches.push({name:root,start:pos,end:pos+helper.length,text:''});
  }
  const text=call+'{'+id+'}'+(section?'{'+kind+'}':'');
  const line=heading.id?first-1:first;
  patches.push({name:file,start:offsets[line],end:offsets[first],text:clear?'':text+nl});
  if (section && (clear || !heading.id)) {
    const stop=offsets[last]+rows[last].length;
    const end=clear?offsets[last+1]+rows[last+1].length:stop;
    patches.push({name:file,start:stop,end,text:clear?'':nl+close,closing:true});
  }
}
