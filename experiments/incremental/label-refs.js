'use strict';

// Index literal label keys in the open TeX files. Offsets refer to the
// original UTF-16 strings, including CRLFs, even when a comment is ignored.
const labelRefs=(()=>{
  const key=/^[A-Za-z0-9:._-]+$/;
  const single=/^(?:(?:auto)?(?:page)?ref|eqref|[nN]ameref|[vV](?:page)?ref)$/;
  const list=/^(?:[cC](?:page)?ref|labelc(?:page)?ref|(?:lc)?name[cC]refs?)$/;
  const range=/^[cCvV](?:page)?refrange$/;
  const hidden=text=>text.replace(/[^\r\n]/g,'\0');

  function groupEnd(source,start) {
    let depth=1;
    for (let i=start+1;i<source.length;i++) {
      if (source[i]==='\\') i++;
      else if (source[i]==='{') depth++;
      else if (source[i]==='}' && !--depth) return i+1;
    }
    return source.length;
  }

  // Only literal true/false tests determine a branch here. Track other
  // conditionals for nesting without trying to evaluate project macros.
  function maskInactive(code) {
    if (!/\\if(?:true|false)(?![A-Za-z@])/.test(code)) return code;
    const stack=[],ranges=[];
    for (const m of code.matchAll(/\\(if[A-Za-z@]*|else|fi)(?![A-Za-z@])/g)) {
      const test=m[1];
      if (test.startsWith('if')) {
        stack.push({test,start:m.index+m[0].length});
      } else if (stack.length && test==='else') {
        const frame=stack.at(-1);
        if (frame.otherwise!=null) frame.test=null;
        frame.otherwise=m.index;
      } else if (stack.length) {
        const {test,start,otherwise}=stack.pop();
        if (test==='iffalse') ranges.push([start,otherwise??m.index]);
        if (test==='iftrue' && otherwise!=null) ranges.push([otherwise,m.index]);
      }
    }
    const parts=[];
    let last=0;
    for (const [start,end] of ranges.sort((a,b)=>a[0]-b[0])) {
      if (start<last) continue; // Already inside a skipped outer branch.
      parts.push(code.slice(last,start),hidden(code.slice(start,end)));
      last=end;
    }
    return parts.length?parts.join('')+code.slice(last):code;
  }

  // Mask examples with a non-space character. A caption may look across
  // whitespace and comments for a label, but must stop at other content.
  function mask(source) {
    const token=/\\([A-Za-z@]+)|\\[^\r\n]|%[^\r\n]*/g;
    const parts=[];
    let last=0,m;
    while ((m=token.exec(source))) {
      const [text,command]=m;
      let end=token.lastIndex;
      if (command==='begin') {
        const open=/^\s*\{((?:[vV]erbatim|[BL]Verbatim|lstlisting|minted|comment|filecontents)\*?)\}/.exec(source.slice(end));
        if (!open) continue;
        const close='\\end{'+open[1]+'}', at=source.indexOf(close,end+open[0].length);
        end=at<0?source.length:at+close.length;
      } else if (command==='verb' || command==='Verb' || command==='lstinline' || command==='mintinline') {
        const rest=source.slice(end);
        const start=command==='verb'?/^\*?/:/^\*?\s*(?:\[[^\]\r\n]*\])?/;
        end+=start.exec(rest)[0].length;
        if (command==='mintinline') end+=/^\s*\{[^{}]*\}\s*/.exec(source.slice(end))?.[0].length??0;
        const delimiter=source[end];
        if (!delimiter || /[\r\n]/.test(delimiter)) continue;
        const close=command!=='verb' && delimiter==='{'?'}':delimiter;
        if (close==='}' && delimiter==='{') end=groupEnd(source,end);
        else {
          end++;
          while (end<source.length && source[end]!==close && !/[\r\n]/.test(source[end])) end++;
          if (source[end]===close) end++;
        }
      } else if (command==='detokenize' || command==='url' || command==='nolinkurl' || command==='path') {
        const opening=/^\s*\{/.exec(source.slice(end));
        if (!opening) continue;
        end=groupEnd(source,end+opening[0].length-1);
      } else if (command==='string') {
        end+=/^\s*\\(?:[A-Za-z@]+|.)/.exec(source.slice(end))?.[0].length??0;
      } else if (command) continue;
      parts.push(source.slice(last,m.index),text[0]==='%'?' '.repeat(text.length):
        hidden(source.slice(m.index,end)));
      last=token.lastIndex=end;
    }
    return maskInactive(parts.length?parts.join('')+source.slice(last):source);
  }

  function index(files) {
    const counts=new Map(),uses=new Map(),unsafe=new Set();
    for (const [file,source] of Object.entries(files)) {
      if (!file.endsWith('.tex') || typeof source!=='string') continue;
      const code=mask(source);
      for (const match of code.matchAll(/\\([A-Za-z@]+)\*?/g)) {
        const name=match[1],label=name==='label',link=name==='hyperref';
        const multiple=list.test(name),pair=range.test(name);
        const known=single.test(name) || multiple || pair || link || label;
        if (!known && (name==='href' || !/ref(?:s|range)?$/i.test(name))) continue;
        let pos=match.index+match[0].length;
        if (label || /^[vV]/.test(name))
          pos+=/^(?:\s*\[[^\]]*\]){0,2}/.exec(code.slice(pos))[0].length;
        const args=[];
        for (let i=0;i<(pair?2:1);i++) {
          const arg=(link?/^\s*\[([^\]]*)\]/:/^\s*\{([^{}]*)\}/).exec(code.slice(pos));
          if (!arg) {
            // A nested group or macro can change which label is named.
            // Flag the visible candidates rather than rewriting a fragment.
            const opening=!link && /^\s*\{/.exec(code.slice(pos));
            if (opening) {
              const begin=pos+opening[0].length-1;
              const body=code.slice(begin,groupEnd(code,begin));
              for (const candidate of body.match(/[A-Za-z0-9:._-]+/g)??[]) unsafe.add(candidate);
            }
            break;
          }
          pos+=arg[0].length;
          const content=arg[1];
          let offset=pos-1-content.length;
          for (const part of multiple?content.split(','):[content]) {
            const value=part.trim(),start=offset+part.indexOf(value);
            args.push({value,start,end:start+value.length});
            offset+=part.length+1;
          }
        }
        // Never patch part of a malformed range, a computed key, or a
        // reference command whose argument convention is unknown.
        if (!known || (pair && args.length!==2) || args.some(a=>!key.test(a.value))) {
          for (const {value} of args) {
            const joined=value.replace(/\s/g,'');
            if (key.test(joined)) unsafe.add(joined);
          }
          continue;
        }
        for (const {value,start,end} of args) {
          if (label) counts.set(value,(counts.get(value)??0)+1);
          else {
            if (!uses.has(value)) uses.set(value,[]);
            uses.get(value).push({file,start,end});
          }
        }
      }
    }
    return {counts,uses,unsafe};
  }

  function rename(files,uses,newKey) {
    if (!key.test(newKey)) throw Error('Choose a valid reference label.');
    const grouped=new Map(),updated={...files};
    let old;
    for (const span of uses) {
      if (!grouped.has(span.file)) grouped.set(span.file,[]);
      grouped.get(span.file).push(span);
    }
    for (const [file,ranges] of grouped) {
      const source=files[file],parts=[];
      let pos=0;
      for (const {start,end} of ranges.sort((a,b)=>a.start-b.start)) {
        const value=source?.slice(start,end);
        old??=value;
        if (!file.endsWith('.tex') || !source || start<pos || end>source.length ||
            !key.test(value) || value!==old)
          throw Error('The references changed. Close and reopen the caption.');
        parts.push(source.slice(pos,start),newKey);
        pos=end;
      }
      updated[file]=parts.join('')+source.slice(pos);
    }
    return updated;
  }
  return {mask,index,rename};
})();
if (typeof module!=='undefined') module.exports=labelRefs;
