'use strict';

// Only edit literal values. Keep keys, macros, concatenations, comments and
// delimiters in the original database. Offsets use JS string units throughout.
const bibFields=(()=>{
  const sourceOf=new WeakMap();
  const keyOf=name=>name.toLowerCase();

  // BibTeX counts balanced braces even in a quoted value. A double quote
  // inside a brace group, e.g. the accent in G{\"o}del, is ordinary text.
  function literalEnd(s,start) {
    const close=s[start]==='{'?'}':'"';
    let depth=0;
    for (let i=start+1;i<s.length;i++) {
      if (s[i]==='{') depth++;
      else if (!depth && s[i]===close) return i+1;
      else if (s[i]==='}') {
        if (!depth) break;
        depth--;
      }
    }
    return -1;
  }
  function skip(s,i) {
    const trivia=/(?:\s|%[^\r\n]*)*/y;
    trivia.lastIndex=i;
    trivia.exec(s);
    return trivia.lastIndex;
  }
  // Find a complete outer record before parsing fields. Never search for
  // new entries inside a title, a special directive or an unclosed record.
  function recordEnd(s,start,comment) {
    const close=s[start]==='{'?'}':')';
    let depth=0;
    for (let i=start+1;i<s.length;) {
      const c=s[i];
      if (c===close && !depth) return i+1;
      if (c==='{' || (c==='"' && !comment)) {
        i=literalEnd(s,i);
        if (i<0) return -1;
      } else if (c==='%' && !comment) i=skip(s,i);
      else {
        if (close===')' && c==='(') depth++;
        if (close===')' && c===')') depth--;
        i++;
      }
    }
    return -1;
  }

  function readFields(s,entry) {
    const seen=new Set(), close=entry.end-1;
    const fieldName=/[a-z][a-z0-9_.:+/-]*/iy, bare=/[a-z0-9_:.+/-]+/iy;
    let i=skip(s,entry.keyEnd);
    while (i<close) {
      if (s[i]!==',') return 'Check the commas in this entry in LaTeX source.';
      const comma=i;
      i=skip(s,i+1);
      if (i===close) {
        entry.trailing=true;
        break;
      }
      const nameStart=i;
      fieldName.lastIndex=i;
      const name=fieldName.exec(s)?.[0];
      if (!name) return 'Check the field names in LaTeX source.';
      i=skip(s,fieldName.lastIndex);
      if (s[i]!=='=') return 'Check the equals sign for '+name+' in LaTeX source.';
      if (seen.has(keyOf(name))) return 'This entry repeats the '+name+' field. Edit it in LaTeX source.';
      seen.add(keyOf(name));
      const start=skip(s,i+1);
      let end,locked=false;
      i=start;
      for (;;) {
        if (s[i]==='{' || s[i]==='"') end=literalEnd(s,i);
        else {
          bare.lastIndex=i;
          const token=bare.exec(s)?.[0];
          if (!token) return 'Check the value of '+name+' in LaTeX source.';
          if (!/^\d+$/.test(token)) locked=true;
          end=bare.lastIndex;
        }
        if (end<0 || end>close) return 'Check the delimiters of '+name+' in LaTeX source.';
        i=skip(s,end);
        if (s[i]!=='#') break;
        locked=true;
        i=skip(s,i+1);
      }
      const literal=!locked && (s[start]==='{' || s[start]==='"');
      const value=literal?s.slice(start+1,end-1):s.slice(start,end);
      entry.fields.push({name,value,locked,comma,nameStart,start,end});
    }
    if (i!==close) return 'Check this record in LaTeX source.';
  }

  function parse(s) {
    const entries=[], keys=new Map();
    const header=/%[^\r\n]*|@\s*([a-z][a-z0-9_.-]*)\s*([{(])/ig;
    const keyToken=/[^\s,{}()#="%@]+/y;
    let match;
    while ((match=header.exec(s))) {
      const type=match[1];
      if (!type) continue;
      const end=recordEnd(s,header.lastIndex-1,/^comment$/i.test(type));
      if (!/^(?:comment|string|preamble)$/i.test(type)) {
        keyToken.lastIndex=skip(s,header.lastIndex);
        const key=keyToken.exec(s)?.[0];
        if (key) {
          const typeStart=match.index+match[0].indexOf(type);
          const entry={type,typeStart,key,keyEnd:keyToken.lastIndex,start:match.index,end:end<0?s.length:end,fields:[],trailing:false};
          const problem=end<0?'Unclosed BibTeX entry. Check the source.':readFields(s,entry);
          if (problem) entry.problem=problem;
          const previous=keys.get(keyOf(key));
          if (previous) previous.problem=entry.problem='Duplicate citation key. Resolve it in LaTeX source.';
          keys.set(keyOf(key),entry);
          entries.push(entry);
          sourceOf.set(entry,s);
        }
      }
      if (end<0) break;
      header.lastIndex=end;
    }
    return entries;
  }

  function encode(name,value,style) {
    if (value.includes('\0')) throw Error('Remove the invalid character from '+name+'.');
    if (/^\d$/.test(style) && /^\d+$/.test(value)) return value;
    const braces='{'+value+'}';
    if (literalEnd(braces,0)!==braces.length) throw Error('Check the matching braces in '+name+'.');
    if (style==='"') {
      const quoted='"'+value+'"';
      if (literalEnd(quoted,0)===quoted.length) return quoted;
    }
    return braces;
  }

  function append(s,entry,added,nl,splices) {
    const last=entry.fields.at(-1);
    let sep=' ', equals=' = ';
    if (last) {
      const before=s.slice(last.comma+1,last.nameStart);
      sep=/[\r\n]/.test(before)?nl+before.match(/[ \t]*$/)[0]:before;
      const gap=s.slice(last.nameStart+last.name.length,last.start);
      if (/^[ \t]*=[ \t]*$/.test(gap)) equals=gap;
    } else if (/[\r\n]/.test(s.slice(entry.start,entry.end))) sep=nl+'  ';
    let pos=entry.end-1;
    while (/\s/.test(s[pos-1])) pos--;
    // Leave even a final end-of-line comment intact and in place.
    const previous=last?.end??entry.keyEnd;
    if (!entry.trailing) splices.push([previous,previous,',']);
    if (s.slice(previous,pos).includes('%') && !sep.startsWith(nl)) sep=nl+'  ';
    const fields=added.map(([name,text])=>name+equals+text).join(','+sep);
    splices.push([pos,pos,sep+fields+(entry.trailing && last?',':'')]);
  }

  function patchMany(s,edits) {
    const splices=[], expected=new Map();
    for (const {entry,changes,type=entry.type} of edits) {
      if (sourceOf.get(entry)!==s) throw Error('The database changed. Reopen the reference editor.');
      if (entry.problem) throw Error(entry.problem);
      if (expected.has(entry.key)) throw Error('Edit each reference only once.');
      if (type!==entry.type) {
        if (!/^[a-z]+$/i.test(type) || /^(?:string|comment|preamble)$/i.test(type))
          throw Error('Choose a valid reference type.');
        splices.push([entry.typeStart,entry.typeStart+entry.type.length,type]);
      }
      const nl=s.slice(entry.start,entry.end).match(/\r\n?|\n/)?.[0]??'\n';
      const existing=new Map(entry.fields.map(f=>[keyOf(f.name),f]));
      const values=new Map(entry.fields.map(f=>[keyOf(f.name),f.value]));
      const added=[];
      for (const [name,raw] of Object.entries(changes)) {
        if (!/^[a-z][a-z0-9_.:+/-]*$/.test(name) || typeof raw!=='string') throw Error('Invalid BibTeX field.');
        const f=existing.get(name);
        const breaks=f?.value.match(/\r\n?|\n/g)??[];
        let line=0;
        const value=raw.replace(/\r\n?|\n/g,()=>breaks[line++]??nl);
        if (value===(f?.value??'')) continue;
        if (f?.locked) throw Error('Edit expressions such as '+name+' in LaTeX source.');
        let encoded;
        try { encoded=encode(name,value,f?s[f.start]:'{'); }
        catch (err) { throw Error('In “'+entry.key+'” — '+err.message); }
        if (f) splices.push([f.start,f.end,encoded]);
        else added.push([name,encoded]);
        values.set(name,value);
      }
      if (added.length) append(s,entry,added,nl,splices);
      expected.set(entry.key,{type,values});
    }
    if (!splices.length) return s;
    const pieces=[];
    let pos=0;
    for (const [start,end,replacement] of splices.sort((a,b)=>a[0]-b[0])) {
      if (start<pos) throw Error('Conflicting BibTeX edits.');
      pieces.push(s.slice(pos,start),replacement);
      pos=end;
    }
    const result=pieces.join('')+s.slice(pos);
    for (const item of parse(result)) {
      const check=expected.get(item.key);
      if (!check) continue;
      if (item.problem || item.type!==check.type || item.fields.length!==check.values.size ||
          item.fields.some(f=>check.values.get(keyOf(f.name))!==f.value)) break;
      expected.delete(item.key);
    }
    if (expected.size) throw Error('Could not verify the updated BibTeX fields. Check the source.');
    return result;
  }
  return {parse,patchMany,patch:(source,entry,changes)=>patchMany(source,[{entry,changes}])};
})();
if (typeof module!=='undefined') module.exports=bibFields;
