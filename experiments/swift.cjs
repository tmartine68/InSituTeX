// Run the archived Emscripten engine offline. Only trusted local fixtures.
const fs = require('node:fs'), cp = require('node:child_process');
const base = '.local/public/bin/swiftlatex';
const self = {};
const fetch = undefined;
const seen = new Map();
// Cache only resolutions, never file contents. Rebuild with --format after TeX updates.
const cache = '.local/tex-paths.json';
const paths = new Map(process.argv[2] === '--format' || !fs.existsSync(cache)
  ? [] : JSON.parse(fs.readFileSync(cache,'utf8')));
function lookup(name) {
  if (!/^[\w.][\w.-]*$/.test(name)) return -1;
  if (!seen.has(name)) {
    let path = paths.get(name);
    if (path === undefined || (path && !fs.existsSync(path))) {
      const result = cp.spawnSync('kpsewhich',['-progname=xelatex',name],{encoding:'utf8'});
      if (result.error) throw result.error;
      path = result.stdout.trim();
      if (!path || path.startsWith('/usr/local/texlive/')) paths.set(name,path);
    }
    seen.set(name, path && fs.readFileSync(path));
  }
  if (!seen.get(name)) return -1;
  FS.writeFile('/tex/'+name, seen.get(name));
  return 0;
}
function savePaths() {
  const tmp = cache+'.'+process.pid;
  fs.writeFileSync(tmp,JSON.stringify([...paths]));
  fs.renameSync(tmp,cache);
}
function startProbe() {
  prepareExecutionContext();
  const format = '.local/xelatex.fmt';
  if (process.argv[2] === '--format') {
    if (_compileFormat()) throw Error(self.memlog.slice(-1500));
    fs.writeFileSync(format, FS.readFile('xelatex.fmt'));
    paths.clear();
    savePaths();
    return;
  }
  FS.writeFile('swiftlatex22p.fmt',fs.readFileSync(format));
  const dir = process.argv[2];
  for (const mode of [0,1]) {
    prepareExecutionContext();
    FS.writeFile('main.tex',fs.readFileSync(dir+'/main.tex'));
    cwrap('setMainEntry','number',['string'])('main.tex');
    if (_compileLaTeX(mode)) throw Error(self.memlog.slice(-1500));
    const file = mode?'main.xdv':'main.html';
    const data = Buffer.from(FS.readFile(file));
    if (mode) {
      // Relocate MEMFS font paths without changing XDV offsets.
      fs.mkdirSync(dir+'/ft');
      for (const [name, bytes] of seen) {
        if (!bytes || !/\.otf$/i.test(name)) continue;
        const pos = data.indexOf('/tex/'+name);
        if (pos < 0) continue;
        fs.writeFileSync(dir+'/ft/'+name, bytes);
        for (let i=pos; i>=0; i=data.indexOf('/tex/'+name,i+5)) data.write('./ft/',i);
      }
    }
    fs.writeFileSync(dir+'/'+file,data);
    // Both passes must start without generated auxiliary files.
    for (const name of ['main.aux','main.log','main.out']) {
      if (FS.analyzePath(name).exists) FS.unlink(name);
    }
  }
  savePaths();
}
const glue = fs.readFileSync(base+'.js','utf8')
  .replace('var Module={};','var Module={wasmBinary:fs.readFileSync(base+".wasm")};')
  .replace(/function kpse_fetch_from_network_impl\((\w+),\w+\)\{/, '$&return lookup(UTF8ToString($1));')
  .replace(/function fontconfig_search_font_impl\([^)]*\)\{/, '$&return -1;');
new Function('self','require','__dirname','__filename','fs','base','fetch','cp','seen','paths','savePaths',
  "self.postMessage = msg => { if(msg.result==='ok')setImmediate(startProbe)};"+glue+'\n'+lookup.toString()+'\n'+startProbe.toString())(self,require,__dirname,__filename,fs,base,fetch,cp,seen,paths,savePaths);
