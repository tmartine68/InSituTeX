// Installed only in the main editor by the Mac app, after the editor scripts.
(() => {
  const bridge = window.webkit.messageHandlers.pageTeX;
  // The native Help menu offers the source and local license. The browser
  // editor retains the direct source link in the footer.
  document.querySelector('#releaseSource')?.remove();
  let previous;
  function update() {
    const state = {
      name: !revision && !sample ? 'In Situ TeX' : doc.project?.root ?? doc.name,
      edited: saved !== (doc.project?.files ?? doc.source) || draft(),
      dialog: !!document.querySelector('dialog[open]'),
      field: !!document.activeElement?.matches('textarea,input,[contenteditable=true]'),
      spacing: $('spacing')?.value ?? 'original',
      disabled: ['saveTex','savePdf','undo','redo','spacing'].filter(id => !$(id) || $(id).disabled)
    };
    const key = JSON.stringify(state);
    if (key === previous) return;
    previous = key;
    bridge.postMessage(state);
  }

  async function save(blob, name) {
    const bytes = new Uint8Array(await blob.arrayBuffer());
    return bridge.postMessage({name, data: encodeAsset(bytes)});
  }

  function remember(name, hashes) {
    return bridge.postMessage({name, remember: hashes});
  }

  // Only for byte-verified archives created by project.py's ZipFile.writestr.
  // In Situ TeX writes flat, uncompressed entries with sizes in the local headers.
  // Do not extract paths or try to handle third-party or modified archives.
  function savedProject(bytes) {
    const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.length);
    const files = [], decoder = new TextDecoder('utf-8', {fatal:true});
    let offset = 0;
    while (view.getUint32(offset, true) === 0x04034b50) {
      const flags = view.getUint16(offset + 6, true);
      const method = view.getUint16(offset + 8, true);
      const size = view.getUint32(offset + 18, true);
      const nameEnd = offset + 30 + view.getUint16(offset + 26, true);
      const start = nameEnd + view.getUint16(offset + 28, true);
      if (flags & ~0x800 || method || size !== view.getUint32(offset + 22, true) ||
          start + size > bytes.length) throw Error('Unsupported saved ZIP format.');
      const name = decoder.decode(bytes.subarray(offset + 30, nameEnd));
      files.push(new File([bytes.subarray(start, start + size)], name));
      offset = start + size;
    }
    if (view.getUint32(offset, true) !== 0x02014b50) throw Error('Incomplete saved ZIP.');
    return files;
  }

  async function reopen() {
    const last = await bridge.postMessage({reopen:true});
    if (!last) return;
    const decode = data => Uint8Array.from(atob(data), c => c.charCodeAt(0));
    const files = last.archive ? savedProject(decode(Object.values(last.files)[0])) :
      Object.entries(last.files).map(([name,data]) => new File([decode(data)], name));
    const main = files.find(file => file.name === last.root);
    if (!main) throw Error('Missing main LaTeX file.');
    return {main, files, archive:last.archive};
  }

  function command(id, pasteText) {
    if (document.querySelector('dialog[open]')) return;
    if (id === 'copy' || id === 'cut') {
      writeSelection(id === 'cut');
    } else if (id === 'paste') {
      if (pasteText && doc.cursor && !draft()) {
        focusPage();
        dispatchKey({text: pasteText});
      }
    } else if (id.startsWith('spacing:')) {
      const picker = $('spacing'), value = id.slice('spacing:'.length);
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
