// Installed only in the main editor by the Mac app, after the editor scripts.
(() => {
  const bridge = window.webkit.messageHandlers.pageTeX;
  let previous;
  function update() {
    const state = {
      name: !revision && !sample ? 'In Situ TeX' : doc.project?.root ?? doc.name,
      edited: saved !== (doc.project?.files ?? doc.source) || draft(),
      dialog: !!document.querySelector('dialog[open]'),
      field: !!document.activeElement?.matches('textarea,input,[contenteditable=true]'),
      disabled: ['saveTex','savePdf','undo','redo'].filter(id => $(id).disabled)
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
    } else if (id !== 'selectAll') {
      $(id).click();
    }
  }
  window.pageTeXDesktop = {update, save, command, remember, reopen};
  // The native title bar shows the filename and edited indicator.
  $('filename').hidden = true;
  const observer = new MutationObserver(update);
  for (const dialog of document.querySelectorAll('dialog')) observer.observe(dialog, {attributes:true, attributeFilter:['open']});
  document.addEventListener('focusin', update);
  document.addEventListener('focusout', update);
  update();
})();
