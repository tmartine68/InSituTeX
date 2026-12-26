'use strict';

// Only text entered on the typeset page goes through this codec. The source
// panel, equation editor and other LaTeX fields already contain TeX.
const pageText=(()=>{
  const encode=new Map([
    ...Array.from('#$%&_{}',c=>[c,'\\'+c]),
    ['\\','\\textbackslash{}'], ['^','\\textasciicircum{}'], ['~','\\textasciitilde{}'],
    ['|','\\textbar{}'], ['<','\\textless{}'], ['>','\\textgreater{}'], ['`','\\textasciigrave{}'],
    // A bracket at an argument boundary can start an optional argument.
    ['[','{[}'], [']','{]}']
  ]);
  const decode=new Map(Array.from(encode,([char,tex])=>[tex,char]));
  decode.set('\\textquotedbl{}','"');
  decode.set('\\textquotesingle{}',"'");
  const pattern=Array.from(decode.keys(),s=>s.replace(/[.*+?^${}()[\]\\|]/g,'\\$&')).join('|');
  const token=new RegExp(pattern,'g');
  const atStart=new RegExp('^(?:'+pattern+')');
  const atEnd=new RegExp('(?:'+pattern+')$');
  const longest=Math.max(...Array.from(decode.keys(),s=>s.length));

  function toSource(text) {
    if (/[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\ud800-\udfff]/u.test(text))
      throw Error('The text contains an invalid or nonprinting character. Nothing was inserted.');
    return text.replace(/[^a-zA-Z0-9\s]/gu,c=>encode.get(c)??c);
  }
  function toPage(source) {
    return source.replace(token,s=>decode.get(s));
  }
  // Until the next layout, only the cursor's verified literal range and
  // newly inserted text are editable. Never split an escape or a surrogate.
  function before(source,offset,start) {
    const part=source.slice(Math.max(start,offset-longest),offset);
    const length=atEnd.exec(part)?.[0].length??(/[\uDC00-\uDFFF]$/.test(part)?2:1);
    return offset-length;
  }
  function after(source,offset,end) {
    const part=source.slice(offset,Math.min(end,offset+longest));
    const length=atStart.exec(part)?.[0].length??(part.codePointAt(0)>0xffff?2:1);
    return offset+length;
  }
  // The fast single-file scanner covers direct ASCII. Expansions and
  // characters transformed by TeX need the verified project glyph pass.
  const extended=new RegExp(pattern+'|[\\x27"\\u0080-\\u009f\\u00a1-\\uffff]|[A-Za-z0-9]-[A-Za-z0-9]');
  function needsMapping(source) {
    if (!extended.test(source)) return false;
    return extended.test(source.replace(/(?<!\\)%[^\r\n]*/g,'')
      .replace(/\\texttt *\{[A-Za-z0-9 .,!?:;/@+*=()-]*\}/g,''));
  }
  // Structural edits operate on source boundaries, never through the
  // literal text encoder. Both callbacks require a verified body glyph in
  // the active file immediately before or after the supplied offset.
  const forced='\\\\{}'; // End LaTeX's optional-argument scan before the next word.
  const breakCommands=[forced,'\\\\','\\par'];
  function gap(source,offset) {
    let a=offset,b=offset;
    while (a>0 && /[ \t\r\n]/.test(source[a-1])) a--;
    while (b<source.length && /[ \t\r\n]/.test(source[b])) b++;
    const breaks=source.slice(a,b).match(/\r\n?|\n/g)??[];
    return {a,b,breaks};
  }
  function split(source,at,lineOnly,left,right) {
    const {a,b,breaks}=gap(source,at);
    if (!left(a)) return;
    const between=breaks.length<2 && right(b);
    // At the end of a paragraph keep its existing separator or closing
    // environment intact. Never consume an unmapped command or comment.
    if (!between && !/^[ \t]*(?:[\r\n]|$|\\end\{)/.test(source.slice(at))) return;
    if (!between && /[\r\n]/.test(source.slice(a,at))) return;
    const end=between?b:at;
    const nl=breaks[0]??source.match(/\r\n?|\n/)?.[0]??'\n';
    const text=(lineOnly?forced:nl)+nl;
    const offset=a+text.length;
    const paragraph=between?undefined:a;
    return {source:source.slice(0,a)+text+source.slice(end),offset,paragraph,
      restore:{a,at,text,paragraph,gap:source.slice(a,end)}};
  }
  function join(source,at,left,right,restore) {
    // Exact inverse immediately after a split, including a word cut in
    // two or spaces and a physical newline collapsed into one printed gap.
    if (restore && left(restore.a) && source.slice(restore.a,at)===restore.text)
      return {source:source.slice(0,restore.a)+restore.gap+source.slice(at),offset:restore.at};
    if (!right(at)) return;
    const {a,b,breaks}=gap(source,at);
    if (at!==b) return;
    let start=a;
    if (breaks.length<2) {
      const command=breakCommands.find(cmd=>source.endsWith(cmd,a));
      if (!command || (command==='\\par' && /[A-Za-z@]/.test(source[a]))) return;
      start-=command.length;
      while (start>0 && /[ \t]/.test(source[start-1])) start--;
    }
    if (!left(start)) return;
    const space=/[([{]/.test(source[start-1]) || /[).,;:!?}\]]/.test(source[at])?'':' ';
    return {source:source.slice(0,start)+space+source.slice(at),offset:start+space.length};
  }
  function joinForward(source,at,left,right,paragraph) {
    const {a,b,breaks}=gap(source,at);
    if (paragraph!=null) {
      // An empty line still belongs to the break just inserted. Keep that
      // break and pull the next paragraph up to the empty insertion point.
      if (left(paragraph) && right(b) && source.slice(at,b).match(/\r\n?|\n/g)?.length>=2)
        return {source:source.slice(0,at)+source.slice(b),offset:at};
      return;
    }
    if (!left(a) || /[\r\n]/.test(source.slice(a,at))) return;
    let end=b;
    if (!breaks.length) {
      const command=breakCommands.find(cmd=>source.startsWith(cmd,b));
      if (!command) return;
      end=gap(source,b+command.length).b;
    }
    // Check the same separator from its other end. Require the join to
    // reach this exact edge and leave the caret before any joining space.
    const patch=join(source,end,start=>start===a,right);
    if (patch) return {source:patch.source,offset:a};
  }
  return {toSource,toPage,before,after,needsMapping,split,join,joinForward};
})();
