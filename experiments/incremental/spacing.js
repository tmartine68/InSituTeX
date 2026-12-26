'use strict';

// Candidate project files only. Callers look them up by exact path in the
// current project and never inspect the system packages installed by TeX.
function localPackageFiles(command,list) {
  const ext=command==='documentclass' || command==='LoadClass'?'.cls':'.sty';
  return list.split(',').map(n=>n.trim().replace(/^\.\//,''))
    .filter(n=>n && !n.includes('\\')).map(n=>n.endsWith(ext)?n:n+ext);
}

// Read and change literal document-wide setspace directives only. The
// dropdown has no persistent state of its own. Positions are UTF-16 offsets
// in the unmodified main file, including any original CRLFs.
const documentSpacing=(()=>{
  const commands={'1':'\\setstretch{1}','1.5':'\\onehalfspacing','2':'\\doublespacing'};
  const options={'1':'singlespacing','1.5':'onehalfspacing','2':'doublespacing'};
  const values={singlespacing:'1',onehalfspacing:'1.5',doublespacing:'2',setstretch:'1'};
  const ambiguous='Could not identify one document-wide spacing setting. Edit the main LaTeX source directly.';
  let last, state;

  function inspect(source) {
    if (source!==last) {
      state=scan(source)??{value:'original',error:ambiguous};
      last=source;
    }
    return state;
  }

  function skip(source,at) {
    return at+/^(?:\s|%[^\r\n]*)*/.exec(source.slice(at))[0].length;
  }

  function scan(source,fragment=false) {
    // Only literal declarations at the outer level are eligible. Ignore
    // comments, escaped braces, macro bodies and deferred formatting.
    const tokens=/\\([a-zA-Z@]+)|\\[^\r\n]|%[^\r\n]*|[{}]/g;
    const inputs=[];
    let depth=0, group=0, conditional=0, begin, setting, option, loaded=false;
    let acs=false, afterBegin, ignored;
    for (const match of source.matchAll(tokens)) {
      const [token,name]=match, start=match.index;
      if (token==='{') { depth++; continue; }
      if (token==='}') { if (--depth<0) return; continue; }
      if (depth || !name) continue;
      if (name==='begingroup' || name==='bgroup') { group++; continue; }
      if (name==='endgroup' || name==='egroup') { group--; continue; }
      if (group) continue;
      if (name==='begin') {
        const opening=/^\\begin\s*\{document\}/.exec(source.slice(start));
        if (!opening || conditional || fragment) return;
        begin=start;
        const end=start+opening[0].length;
        if (acs) {
          // achemso.cls loads setspace and resets spacing at document start.
          // A legacy preset is ineffective. Leave it alone until the user
          // chooses a preset, including the same one that was ignored.
          if (setting && option) return;
          ignored=setting??option;
          setting=option=undefined;
          afterBegin=end;
        }
        // A directive immediately following \begin{document} is also global.
        const at=skip(source,end);
        const body=directive(source,at);
        if (body) {
          if (setting) return;
          setting=body;
        }
        const next=body?skip(source,body.end):at;
        if (/^\\(?:linespread|setstretch|singlespacing|onehalfspacing|doublespacing)\b/.test(source.slice(next))) return;
        break;
      }
      if (/^if/.test(name) && name!=='ifthenelse' &&
          !/\\newif\s*$/.test(source.slice(Math.max(0,start-30),start))) conditional++;
      if (name==='fi' && conditional) conditional--;
      if (name==='input' && !conditional) {
        const input=/^\\input\s*\{(?:\.\/)?([^{}\\%]+)\}/.exec(source.slice(start));
        if (input) inputs.push(/\.(tex|sty|cls)$/.test(input[1])?input[1]:input[1]+'.tex');
      }
      if (name==='documentclass' && !conditional) {
        // ACS templates often comment out individual journal options.
        let at=skip(source,start+token.length);
        if (source[at]==='[') {
          const opts=/^\[(?:[^\]\\%]|\\[^\r\n]|%[^\r\n]*)*\]/.exec(source.slice(at));
          if (!opts) return;
          at=skip(source,at+opts[0].length);
        }
        const cls=/^\{([^{}%]+)\}/.exec(source.slice(at));
        if (cls) {
          inputs.push(...localPackageFiles(name,cls[1]));
          acs=cls[1].trim()==='achemso';
        }
        continue;
      }
      if (['usepackage','RequirePackage','LoadClass'].includes(name)) {
        const pkg=/^\\[a-zA-Z]+\s*(?:\[([^\]%]*)\]\s*)?\{([^{}%]+)\}/.exec(source.slice(start));
        if (!pkg) continue;
        if (!conditional) inputs.push(...localPackageFiles(name,pkg[2]));
        if (name==='LoadClass' ||
            !pkg[2].split(',').some(n=>n.trim()==='setspace')) continue;
        if (conditional) return;
        loaded=true;
        if (!pkg[1] || fragment) continue;
        const parts=pkg[1].split(',');
        for (const [i,part] of parts.entries()) {
          const key=part.trim();
          if (!Object.values(options).includes(key)) continue;
          if (option || pkg[2].trim()!=='setspace') return;
          const left=start+pkg[0].indexOf('[')+1;
          const pos=left+parts.slice(0,i).reduce((n,p)=>n+p.length+1,0);
          const a=pos+part.indexOf(key);
          option={value:values[key],start:a,end:a+key.length,option:true,
            remove:parts.length===1?[left-1,left+pkg[1].length+1]:
              i===0?[pos,pos+part.length+1]:[pos-1,pos+part.length]};
        }
      }
      if (fragment) continue;
      if (name==='linespread' && (setting || option)) return;
      if (!Object.hasOwn(values,name)) continue;
      const candidate=directive(source,start);
      if (!candidate) {
        if (setting || option) return;
        continue; // Preserve a custom stretch as the underlying default.
      }
      const line=Math.max(source.lastIndexOf('\n',start-1),source.lastIndexOf('\r',start-1))+1;
      if (conditional || setting || source.slice(line,start).trim() ||
          !/^[ \t]*(?:%|\r|\n|$)/.test(source.slice(candidate.end))) return;
      setting=candidate;
    }
    if (begin===undefined && !fragment) return;
    const active=setting??option;
    return {begin,afterBegin,ignored,active,value:active?.value??'original',loaded,inputs};
  }

  function hasPackage(info,files,root) {
    // A shared setup file can already load setspace. Follow only literal
    // preamble inputs in this project, without changing those files.
    const visited=new Set([root]), queue=[info];
    for (const part of queue) {
      if (part.loaded) return true;
      for (const name of part.inputs) {
        if (visited.has(name) || !Object.hasOwn(files,name)) continue;
        visited.add(name);
        const child=scan(files[name],true);
        if (!child) throw Error(ambiguous);
        queue.push(child);
      }
    }
    return false;
  }

  function directive(source,start) {
    const m=/^\\(singlespacing|onehalfspacing|doublespacing|setstretch)(?![a-zA-Z@])/.exec(source.slice(start));
    if (!m) return;
    const text=m[1]==='setstretch'?/^\\setstretch[ \t]*\{[ \t]*1(?:\.0+)?[ \t]*\}/.exec(source.slice(start))?.[0]:m[0];
    if (!text) return;
    const end=start+text.length;
    // Remove a whole standalone line on Default. Preserve trailing comments
    // and any other text on the same line exactly.
    const nl=/^[ \t]*(?:\r\n?|\n)/.exec(source.slice(end));
    const line=Math.max(source.lastIndexOf('\n',start-1),source.lastIndexOf('\r',start-1))+1;
    const remove=nl && !source.slice(line,start).trim()?[line,end+nl[0].length]:[start,end];
    return {start,end,value:values[m[1]],remove};
  }

  function splice(source,start,end,text) {
    const shift=text.length-(end-start);
    return {source:source.slice(0,start)+text+source.slice(end),
      map:offset=>offset<start?offset:offset>=end?offset+shift:start};
  }

  function change(files,root,value) {
    const source=files[root], info=inspect(source);
    if (info.error) throw Error(info.error);
    if (info.value===value) return;
    const active=info.active;
    let start,end,text;
    if (value==='original') {
      [start,end]=active.remove;
      text='';
    } else if (!Object.hasOwn(commands,value)) {
      throw Error('Choose a line spacing from the menu.');
    } else if (active) {
      ({start,end}=active);
      text=active.option?options[value]:commands[value];
      // A braced \setstretch{1} may touch the first word in the body.
      if (!active.option && value!=='1' && /^[a-zA-Z@]/.test(source.slice(end))) text+=' ';
    } else if (info.afterBegin!==undefined) {
      // Keep a trailing comment next to \begin{document}. If the body
      // starts on the same line, make room before its first token.
      const tail=/^[ \t]*(?:%[^\r\n]*)?(\r\n?|\n)/.exec(source.slice(info.afterBegin));
      const nl=tail?.[1]??source.match(/\r\n?|\n/)?.[0]??'\n';
      start=end=info.afterBegin+(tail?.[0].length??0);
      text=(tail?'':nl)+commands[value]+nl;
    } else {
      // Reuse a package declared in the main file or a preamble input.
      // Stage both additions as one splice and one document undo step.
      const nl=source.match(/\r\n?|\n/)?.[0]??'\n';
      start=end=info.begin;
      const prefix=/(?:^|[\r\n])[ \t]*$/.test(source.slice(0,start))?'':nl;
      const pkg=hasPackage(info,files,root)?'':'\\usepackage{setspace}'+nl;
      text=prefix+pkg+commands[value]+nl;
    }
    let patch=splice(source,start,end,text);
    if (info.ignored && !active) {
      // Apply the later edit first so the preamble offsets stay valid.
      // Translate caret, selection and reading position through both edits.
      const inserted=patch;
      const removed=splice(inserted.source,...info.ignored.remove,'');
      patch={source:removed.source,map:offset=>removed.map(inserted.map(offset))};
    }
    const after=inspect(patch.source);
    if (after.error || after.value!==value) throw Error(ambiguous);
    return patch;
  }

  return {inspect,change};
})();
