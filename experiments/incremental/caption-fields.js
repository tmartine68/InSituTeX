'use strict';

// Work only inside a caption whose long argument the renderer has mapped.
// Re-read the current source even if a label edit reused every page image.
const captionFields=(refs=>{
  function scan(source) {
    const code=refs.mask(source), floats=[];
    let current;
    for (const m of code.matchAll(/\\(begin|end)\s*\{(table|figure)\*?\}|\\(caption|label)(?![A-Za-z@])\*?/g)) {
      if (m[1]==='begin') {
        current={start:m.index,kind:m[2],captions:[],labels:[]};
      } else if (m[1]==='end') {
        if (current?.kind===m[2]) floats.push({...current,end:m.index});
        current=null;
      } else if (current) {
        current[m[3]==='caption'?'captions':'labels'].push(m.index);
      }
    }
    return (start,end,kind)=>{
      const f=floats.find(f=>f.kind===kind && f.start<start && end<f.end);
      const locked={start,end,a:start,b:end,label:'',editable:false};
      if (!f || f.captions.length!==1 || f.captions[0]>=start || f.labels.length>1 ||
          source[start-1]!=='{' || source[end]!=='}') return locked;
      if (code.startsWith('\\caption*',f.captions[0])) return {...locked,starred:true};
      const info={...locked,editable:true};
      if (!f.labels.length) return info;
      const from=f.labels[0];
      const m=/^\\label\s*\{([A-Za-z0-9:._-]+)\}/.exec(code.slice(from));
      if (!m) return locked;
      const to=from+m[0].length;
      // Keep the exact command, layout and comments in their original place.
      if (from>=start && to<=end) {
        if (!code.slice(start,from).trim()) {
          info.a=to+source.slice(to,end).match(/^\s*/)[0].length;
        } else if (!code.slice(to,end).trim()) {
          info.b=from-source.slice(start,from).match(/\s*$/)[0].length;
        } else return locked;
      } else if (from<=end || code.slice(end+1,from).trim()) return locked;
      return {...info,from,to,label:m[1]};
    };
  }

  function propose(field,text,label,update,files) {
    const {file,kind,info}=field;
    const source=files[file], {start,end,a,b,label:old,from,to}=info;
    const delta=text.length-(b-a);
    let next=source.slice(0,a)+text+source.slice(b);
    let stop=end+delta;
    if (old===label) return {start,end:stop,next};
    if (!info.editable) throw Error('Edit this label in LaTeX source.');
    if (label && !/^[A-Za-z0-9:._-]+$/.test(label))
      throw Error('Use letters, digits, colons, periods, underscores or hyphens in the label.');
    const index=field.index;
    if (label && index.counts.has(label))
      throw Error('This label is already in use. Choose another label.');
    if (old && (index.counts.get(old)!==1 || index.unsafe.has(old)))
      throw Error('This label or its references are ambiguous. Edit them in LaTeX source.');

    // Only change the key itself on rename. A new declaration belongs
    // after the closing brace, outside both long and optional short titles.
    if (!old) {
      next=next.slice(0,stop+1)+'\\label{'+label+'}'+next.slice(stop+1);
    } else {
      const shift=from>=b?delta:0;
      const first=(label?to-1-old.length:from)+shift;
      const last=to+shift-(label?1:0);
      // A comment can separate \label from its braced argument.
      const gap=source.slice(from+'\\label'.length,to-old.length-2);
      const replacement=!label && gap.includes('%')?gap:label;
      next=next.slice(0,first)+replacement+next.slice(last);
      if (to<=end) stop+=replacement.length-(last-first);
    }

    // Index the proposed caption as well. It may contain a reference or
    // move a later one. Apply all confirmed changes as a single revision.
    let updated={...files,[file]:next};
    const after=refs.index(updated);
    const uses=after.uses.get(old)??[];
    if (old && after.unsafe.has(old))
      throw Error('Check the references to this label in LaTeX source.');
    if (uses.length && (!label || !update))
      throw Error('This '+kind+' is referenced in the text. Rename it and update its references together, or keep the existing label.');
    let offset=start;
    if (uses.length) {
      updated=refs.rename(updated,uses,label);
      next=updated[file];
      const beforeRefs=stop;
      for (const use of uses) if (use.file===file) {
        const diff=label.length-(use.end-use.start);
        if (use.end<=start) offset+=diff;
        if (use.end<=beforeRefs) stop+=diff;
      }
    }
    const check=scan(next)(offset,stop,kind);
    if (!check.editable || check.label!==label || (label && after.counts.get(label)!==1))
      throw Error('Could not verify the edited caption and label. Check the LaTeX.');
    return {start:offset,end:stop,next,updated};
  }
  return {scan,propose};
})(typeof module==='undefined'?labelRefs:require('./label-refs.js'));
if (typeof module!=='undefined') module.exports=captionFields;
