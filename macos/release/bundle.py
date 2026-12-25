"""Assemble the arm64 runtime from an explicit file list. Never copy a checkout."""
from pathlib import Path
import argparse
import os
import re
import shutil
import subprocess
import tarfile

ROOT = Path(__file__).resolve().parents[2]
EDITOR = """live.py bridge.py checkpoint.py project.py prose.py bibliography.py captions.py
cells.py equations.py figures.py live.html library.css bib-fields.js library.js citations.js
captions.js figures.js tables.js heading-styles.js scroll-sync.js live.js""".split()
BINARIES = ['tagged-txp/build/browser', 'tagged-txp/build/texpresso-xetex',
            'project-txp/build/texpresso-xetex']
LIBS = {
    'libSDL2-2.0.0.dylib':'sdl2', 'libfreetype.6.dylib':'freetype',
    'libharfbuzz.0.dylib':'harfbuzz', 'libgraphite2.3.dylib':'graphite2',
    'libpng16.16.dylib':'libpng', 'libicuuc.78.dylib':'icu4c@78',
    'libicudata.78.dylib':'icu4c@78', 'libglib-2.0.0.dylib':'glib',
    'libintl.8.dylib':'gettext', 'libpcre2-8.0.dylib':'pcre2',
}

def copy(src, dst):
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dst)
    dst.chmod(0o755 if os.access(src, os.X_OK) else 0o644)

def output(*args):
    return subprocess.check_output(args, text=True).strip()

def links(path):
    return [line.strip().split(' (compatibility version')[0]
            for line in output('otool', '-L', path).splitlines()[1:]]

def relocate(app, python, executables):
    frameworks = app/'Contents/Frameworks'
    libraries = {name:frameworks/name for name in LIBS}
    for name, formula in LIBS.items():
        copy(Path('/opt/homebrew/opt')/formula/'lib'/name, libraries[name])
    modules = python/'lib/python3.14/site-packages/pymupdf'
    for name in ['libmupdf.dylib','libmupdfcpp.so']:
        libraries[name] = modules/name
    for path in list(libraries.values()) + executables + list(modules.glob('_*.so')):
        options = []
        for link in links(path):
            if link.startswith(('/usr/lib/', '/System/Library/')):
                continue
            name = Path(link).name
            if name == path.name:
                options += ['-id','@rpath/' + name]
            else:
                target = libraries[name]
                options += ['-change',link,'@loader_path/' + os.path.relpath(target, path.parent)]
        if options:
            subprocess.run(['install_name_tool', *options, path], check=True)

def verify_and_sign(app):
    machos = []
    for path in app.rglob('*'):
        if path.is_symlink():
            raise ValueError('Unexpected symlink: ' + str(path))
        if not path.is_file():
            continue
        data = path.read_bytes()
        if any(value in data for value in [str(ROOT).encode(), str(Path.home()).encode() + b'/']):
            raise ValueError('Build path leaked in ' + str(path))
        if data[:4] != bytes.fromhex('cffaedfe'):
            if path.suffix in ('.so','.dylib') or path.name in ('browser','texpresso-xetex','python3'):
                raise ValueError('Expected an arm64 Mach-O file: ' + str(path))
            continue
        machos.append(path)
        if output('lipo','-archs',path) != 'arm64':
            raise ValueError('Wrong architecture: ' + str(path))
        target = output('xcrun','vtool','-show-build',path)
        match = re.search(r'minos (\d+)\.(\d+)', target)
        if not match or tuple(map(int, match.groups())) > (26, 0):
            raise ValueError('Wrong macOS target: ' + target)
        for dep in links(path):
            if dep.startswith(('/System/Library/','/usr/lib/')) or dep == '@rpath/' + path.name:
                continue
            if dep.startswith('@loader_path/'):
                candidate = (path.parent / dep[len('@loader_path/'):]).resolve()
                if candidate.is_relative_to(app) and candidate.is_file():
                    continue
            raise ValueError(f'Unresolved library {dep} for {path}')
    for path in machos:
        if path.parent == app/'Contents/MacOS':
            continue
        subprocess.run(['codesign','--force','--sign','-','--timestamp=none',path],
                       check=True, stderr=subprocess.PIPE)
    subprocess.run(['codesign','--force','--sign','-','--timestamp=none',app], check=True)
    subprocess.run(['codesign','--verify','--deep','--strict',app], check=True)
    print(f'Checked {len(machos)} arm64 binaries and their deployment targets, libraries and signatures.')

def notices(dest, inputs, py, libraries):
    for name in ['LICENSE','THIRD_PARTY.md']:
        copy(ROOT/name, dest/name)
    copy(py/'PSF-LICENSE.txt', dest/'PSF-LICENSE.txt')
    copy(ROOT/'macos/release/ENGINE-NOTICES.md', dest/'ENGINE-NOTICES.md')
    shutil.copytree(ROOT/'macos/release/engine-licenses', dest/'engine-licenses')
    shutil.copytree(libraries/'Notices', dest/'Libraries')
    for filename in ('mupdf-1.28.2-source.tar.gz','pymupdf-1.28.2.tar.gz'):
        with tarfile.open(inputs/filename) as tar:
            for member in tar:
                if not member.isfile() or not re.match(
                    r'^(?:copying|copyright|license|licence|notice|authors|ftl|ofl)(?:[-.].*)?$',
                    Path(member.name).name, re.I):
                    continue
                path = dest/'Artifex'/member.name
                if not path.resolve().is_relative_to(dest) or member.size > 1024*1024:
                    raise ValueError(member.name)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(tar.extractfile(member).read())

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ['app','inputs','python','engines','libraries']:
        parser.add_argument(name, type=lambda p:Path(p).resolve())
    args = parser.parse_args()
    res = args.app/'Contents/Resources'
    runtime = res/'runtime'
    if not (res/'desktop.js').is_file() or runtime.exists():
        raise ValueError('Start with a freshly built --release app')
    for name in EDITOR:
        relative = Path('experiments/incremental')/name
        copy(ROOT/relative, runtime/relative)
    copy(ROOT/'latex-word-prototype/sample.tex',runtime/'latex-word-prototype/sample.tex')
    python = runtime/'python'
    for folder in ['lib','bin']:
        shutil.copytree(args.python/folder,python/folder,copy_function=copy)
    shutil.copytree(args.engines/'pymupdf',python/'lib/python3.14/site-packages/pymupdf',
                    ignore=shutil.ignore_patterns('mupdf-devel','__pycache__'),copy_function=copy)
    executables = []
    for name in BINARIES:
        out = runtime/'engines'/name
        copy(args.engines/name, out)
        executables.append(out)
    relocate(args.app, python, executables)
    notices(res/'Notices',args.inputs,args.python,args.libraries)
    verify_and_sign(args.app)

if __name__=='__main__':
    main()
