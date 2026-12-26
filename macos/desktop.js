// Installed only in the main editor by the Mac app, after the editor scripts.
(() => {
  const bridge = window.webkit.messageHandlers.pageTeX;
  // The native Help menu offers the source and local license. The browser
  // editor retains the direct source link in the footer.
  document.querySelector('#releaseSource')?.remove();
  let previous;
  function update() {
    const state = {
      name: !revision && !sample ? 'In Situ TeX' : (doc.project?.root ?? doc.name).split('/').at(-1),
      edited: window.localProject ? window.localProject.dirty() :
        saved !== (doc.project?.files ?? doc.source) || draft(),
      dialog: !!document.querySelector('dialog[open]'),
      field: !!document.activeElement?.matches('textarea,input,[contenteditable=true]'),
      spacing: $('spacing')?.value ?? 'original',
      localGeneration: window.localProject?.generation?.() ?? null,
      localPending: window.localProject?.pending?.() ?? false,
      disabled: ['openTex','saveTex','savePdf','undo','redo','spacing'].filter(id => !$(id) || $(id).disabled)
    };
    if (!window.documentFind) state.disabled.push('find','findNext','findPrevious');
    if (!window.documentFind?.openReplace) state.disabled.push('findReplace');
    const key = JSON.stringify(state);
    if (key === previous) return;
    previous = key;
    bridge.postMessage(state);
  }

  async function save(blob, name, projectRoot) {
    const bytes = new Uint8Array(await blob.arrayBuffer());
    return bridge.postMessage({name, data:encodeAsset(bytes), ...(projectRoot && {projectRoot})});
  }

  function remember(projectRoot, hashes) {
    return bridge.postMessage({name:projectRoot.split('/').at(-1), projectRoot, remember:hashes});
  }

  // Some File implementations sanitize slashes in the constructor. Keep the
  // project path as separate metadata, never as a request for a host path.
  function projectFile(bytes, projectPath) {
    return Object.assign(new File([bytes],projectPath.split('/').at(-1)),{projectPath});
  }

  // Only for byte-verified archives created by project.py's ZipFile.writestr.
  // Require one complete directory and matching uncompressed local entries.
  // Never extract paths or try to handle third-party or modified archives.
  function savedProject(bytes) {
    const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.length);
    const u16=at=>view.getUint16(at,true),u32=at=>view.getUint32(at,true);
    const files=[], decoder=new TextDecoder('utf-8',{fatal:true,ignoreBOM:true});
    const end=bytes.length-22;
    if (end<0 || u32(end)!==0x06054b50 || u32(end+4) || u16(end+20) ||
        !u16(end+10) || u16(end+8)!==u16(end+10) || u32(end+12)+u32(end+16)!==end)
      throw Error('Incomplete saved ZIP.');
    const directory=u32(end+16);
    let offset=0, entry=directory;
    for (let i=0;i<u16(end+10);i++) {
      if (entry+46>end || u32(entry)!==0x02014b50 || u32(entry+42)!==offset ||
          offset+30>directory || u32(offset)!==0x04034b50)
        throw Error('Invalid saved ZIP directory.');
      const flags=u16(entry+8), size=u32(entry+20), length=u16(entry+28);
      const type=u16(entry+40)&0xf000, start=offset+30+length;
      if ((flags & ~0x800) || u16(entry+10) || u32(entry+24)!==size ||
          !length || entry+46+length>end || u32(entry+30) || u16(entry+34) ||
          (type && type!==0x8000) || u16(offset+6)!==flags || u16(offset+8) ||
          u32(offset+14)!==u32(entry+16) || u32(offset+18)!==size || u32(offset+22)!==size ||
          u16(offset+26)!==length || u16(offset+28) || start+size>directory)
        throw Error('Unsupported saved ZIP entry.');
      const name=decoder.decode(bytes.subarray(offset+30,start));
      if (name!==decoder.decode(bytes.subarray(entry+46,entry+46+length)))
        throw Error('Mismatched filenames in saved ZIP.');
      files.push(projectFile(bytes.subarray(start,start+size),name));
      entry+=46+length;
      offset=start+size;
    }
    if (entry!==end || offset!==directory) throw Error('Incomplete saved ZIP.');
    validateProjectPaths(files.map(file=>file.projectPath));
    return files;
  }

  async function reopen() {
    const last = await bridge.postMessage({reopen:true});
    if (!last) return;
    const decode = data => Uint8Array.from(atob(data), c => c.charCodeAt(0));
    const files = last.archive ? savedProject(decode(Object.values(last.files)[0])) :
      Object.entries(last.files).map(([name,data]) => projectFile(decode(data), name));
    const main = files.find(file => file.projectPath === last.root);
    if (!main) throw Error('Missing main LaTeX file.');
    return {main, files, archive:last.archive};
  }

  function command(id, pasteText) {
    if (document.body.inert || document.querySelector('dialog[open]')) return;
    if (id === 'copy' || id === 'cut') {
      writeSelection(id === 'cut');
    } else if (id === 'paste') {
      if (pasteText && doc.cursor && !draft()) {
        focusPage();
        dispatchKey({text: pasteText});
      }
    } else if (id === 'find') {
      window.documentFind?.open();
    } else if (id === 'findReplace') {
      window.documentFind?.openReplace?.();
    } else if (id === 'findNext' || id === 'findPrevious') {
      window.documentFind?.step(id === 'findNext' ? 1 : -1);
    } else if (id === 'zoom' || id.startsWith('spacing:')) {
      const picker = id === 'zoom' ? $('zoom') : $('spacing');
      const value = id === 'zoom' ? 'width' : id.slice('spacing:'.length);
      if (!picker || picker.disabled || picker.value === value ||
          !Array.from(picker.options).some(option => option.value === value)) return;
      picker.value = value;
      picker.dispatchEvent(new Event('change', {bubbles:true}));
    } else if (id !== 'selectAll') {
      $(id).click();
    }
  }
  // Only the native window can choose executable paths. Re-typeset in the
  // same view after Apply, retaining the source, pending draft and history.
  function beginSettingsChange() {
    if (inFlight || exporting || document.body.dataset.state==='busy' ||
        document.querySelector('dialog[open]') || document.body.inert) return false;
    document.body.inert=true;
    return true;
  }
  function endSettingsChange(applied) {
    document.body.inert=false;
    if (!applied || !doc.source) return;
    if (document.body.dataset.state==='error') notice('');
    rendered=-1;
    status('busy','Typesetting…');
    render();
  }
  // Diagnostics only. TeX still resolves package dependencies and macros.
  // Pass literal filenames, never source text or directories, to Settings.
  function packageNames() {
    const names=new Set(), files=doc.project?.files??{[doc.name]:doc.source};
    function add(file) {
      if (/^[A-Za-z0-9][A-Za-z0-9._+-]{0,79}\.(sty|cls|bst)$/.test(file) && !Object.hasOwn(files,file))
        names.add(file);
      return names.size===64;
    }
    // A macro or another package can request a file absent from literal
    // declarations. Prioritize the current failure, never a previous draft.
    const failure=$('notice');
    if (document.body.dataset.state==='error' && !failure.hidden && !draft()) {
      const missing=/^(?:! LaTeX Error: File `(\S+\.(?:sty|cls))' not found\.|I couldn't open style file (\S+\.bst))$/gm;
      for (const match of failure.textContent.matchAll(missing)) {
        if (add(match[1]??match[2])) return [...names];
      }
    }
    for (const [name,text] of Object.entries(files)) {
      if (!name.endsWith('.tex')) continue;
      const source=name===doc.name && draft()?input.value:text;
      const code=source.replace(/(?<!\\)%[^\r\n]*/g,'');
      for (const m of code.matchAll(/\\(documentclass|usepackage|RequirePackage|bibliographystyle)\s*(?:\[[^\]]*\]\s*)?\{([^{}]+)\}/g)) {
        const ext=m[1]==='documentclass'?'.cls':m[1]==='bibliographystyle'?'.bst':'.sty';
        for (const part of m[2].split(',')) {
          const base=part.trim();
          if (add(base.endsWith(ext)?base:base+ext)) return [...names];
        }
      }
    }
    return [...names];
  }
  window.pageTeXDesktop = {update, save, command, remember, reopen, beginSettingsChange, endSettingsChange, packageNames};
  const settings=document.createElement('button');
  settings.id='toolSettings';
  settings.title='In Situ TeX Settings (⌘,)';
  settings.setAttribute('aria-label','Settings');
  const tooth='M10 4V1.5h4V4';
  const teeth=Array.from({length:8},(_,i)=>
    `<path transform="rotate(${i*45} 12 12)" d="${tooth}L16.24 4.93"/>`).join('');
  settings.innerHTML='<svg aria-hidden="true" viewBox="0 0 24 24"><circle cx="12" cy="12" r="3.4"/>'+teeth+'</svg>';
  settings.onclick=()=>bridge.postMessage({settings:true});
  $('saveTex').after(settings);
  // The native title bar shows the filename and edited indicator.
  $('filename').hidden = true;
  const observer = new MutationObserver(update);
  for (const dialog of document.querySelectorAll('dialog')) observer.observe(dialog, {attributes:true, attributeFilter:['open']});
  document.addEventListener('focusin', update);
  document.addEventListener('focusout', update);
  update();
})();
