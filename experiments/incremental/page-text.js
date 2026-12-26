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
  return {toSource,toPage,before,after,needsMapping};
})();
