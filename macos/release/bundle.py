"""Assemble the arm64 runtime from an explicit file list. Never copy a checkout."""
from pathlib import Path
import argparse
import os
import plistlib
import re
import shutil
import subprocess
import tarfile
import signing

ROOT = Path(__file__).resolve().parents[2]
EDITOR = """live.py bridge.py checkpoint.py project.py project_paths.py project_inputs.py page_cache.py prose.py bibliography.py captions.py
cells.py comments.py equations.py equation_previews.py bib_previews.py figures.py float_previews.py live.html library.css
bib-fields.js library.js citations.js hover-preview.js
label-refs.js caption-fields.js captions.js comments.js figures.js tables.js heading-styles.js scroll-sync.js spacing.js page-text.js live.js find.js""".split()
# These modules are launched by the native app only. The worker registers
# its two development modes only when their separate fixtures exist.
WORKERS = """project_store.py project_worker.py project_folders.py working_files.py
overleaf_worker.py overleaf_exchange.py overleaf_transport.py overleaf_sync.py overleaf_merge.py""".split()
WORKER_MODULES = {Path(name).stem for name in WORKERS}
BRIDGES = ['desktop.js', 'managed.js']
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

def support_file(path, resources):
    """Restrict the two upstream trees that vary between Python and library versions."""
    if path.is_relative_to(resources/'Notices'):
        return path.suffix.lower() in ('', '.txt', '.md', '.html', '.lib', '.gpl3')
    python = resources/'runtime/python'
    if path.is_relative_to(python/'lib/python3.14'):
        return path.name == 'fetch_macholib' or path.suffix in (
            '.py', '.so', '.dylib', '.rst', '.ini', '.css', '.typed', '.ctypes', '.bat')
    return path == python/'bin/python3'

def verify_local_editor(app):
    """Require the native Mac client, with no sync interface on the web server."""
    contents = app/'Contents'
    resources = contents/'Resources'
    runtime = resources/'runtime'
    editor = runtime/'experiments/incremental'
    expected = ({editor/name for name in EDITOR + WORKERS}
                | {runtime/'engines'/name for name in BINARIES}
                | {runtime/'latex-word-prototype/sample.tex'})
    bridges = {resources/name for name in BRIDGES}
    shell = {contents/'Info.plist', contents/'MacOS/In Situ TeX', resources/'In Situ TeX.icns',
             contents/'CodeResources', contents/'_CodeSignature/CodeResources'}
    shell.update(contents/'Frameworks'/name for name in LIBS)
    if app.is_symlink():
        raise ValueError('Unexpected symlink: ' + str(app))
    for path in app.rglob('*'):
        if path.is_symlink():
            raise ValueError('Unexpected symlink: ' + str(path))
        name = path.name.casefold()
        if path in expected or path in bridges or path in shell:
            continue
        # Never let support files hide a second worker, Git or project data.
        if (name.startswith(('.', 'git-', 'overleaf_', 'test_overleaf'))
                or name.partition('.')[0] in WORKER_MODULES
                or name in ('git', 'desktop.js', 'managed.js')
                or (name.partition('.')[0] in ('credentials', 'token', 'password', 'secrets')
                    and path not in (runtime/'python/lib/python3.14/token.py', runtime/'python/lib/python3.14/secrets.py'))
                or not (path.is_dir() or path.is_file() and support_file(path, resources))):
            raise ValueError('Unexpected bundle component: ' + str(path.relative_to(app)))
    info = plistlib.loads((contents/'Info.plist').read_bytes())
    if (info.get('CFBundleIdentifier') != 'io.github.tmartine68.InSituTeX'
            or info.get('CFBundleExecutable') != 'In Situ TeX'
            or 'InSituTeXRoot' in info or 'InSituTeXLocalBuild' in info):
        raise ValueError('Expected a self-contained --release build')
    binary = (contents/'MacOS'/info['CFBundleExecutable']).read_bytes()
    # Swift can encode short literals such as --overleaf inline. Check the
    # long menu identifiers and worker names, not shared panel help text.
    required = ('Open from Overleaf…', 'overleaf.projects', 'overleaf.interval.0',
                'Overleaf Projects Folder', 'Change Project Folder…',
                'Enable automatic sync for this project?', 'overleaf_worker.py', 'project_worker.py')
    forbidden = ('--pilot', '--simulate', '--test-overleaf', 'local.pagetex.overleaf-pilot',
                 'local.pagetex.overleaf-demo', 'local.pagetex.overleaf-tests', 'local.pagetex.overleaf.live',
                 'overleaf.connection', 'Edit Simulated Collaborator',
                 'synthetic-project-secret-')
    if any(marker.encode() in binary for marker in forbidden):
        raise ValueError('A development entry point is present in the release executable')
    if any(marker.encode() not in binary for marker in required):
        raise ValueError('Missing the native Overleaf client in the release executable')
    for path in expected | bridges:
        if not path.is_file():
            raise ValueError('Missing release file: ' + str(path.relative_to(app)))
        if path in bridges:
            source = ROOT/'macos'/path.name
        elif path.is_relative_to(runtime/'engines'):
            continue
        else:
            source = ROOT/path.relative_to(runtime)
        if source.is_symlink() or path.read_bytes() != source.read_bytes():
            raise ValueError('Source mismatch: ' + str(path.relative_to(app)))
    server = (editor/'live.py').read_text()
    if any(marker in server for marker in {'overleaf_', 'managed.js'} | WORKER_MODULES):
        raise ValueError('The HTTP server must not expose native workers')
    if '"--overleaf"' not in (editor/'overleaf_worker.py').read_text():
        raise ValueError('Missing the native Overleaf worker mode')

def verify_and_sign(app, signer=None):
    verify_local_editor(app)
    machos = []
    for path in app.rglob('*'):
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
    signing.sign_app(app, machos, signer)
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
    parser.add_argument('--identity', help='Developer ID Application certificate fingerprint')
    args = parser.parse_args()
    signer = signing.identity(args.identity) if args.identity is not None else None
    res = args.app/'Contents/Resources'
    runtime = res/'runtime'
    if not all((res/name).is_file() for name in BRIDGES) or runtime.exists():
        raise ValueError('Start with a freshly built --release app')
    for name in EDITOR + WORKERS:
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
    verify_and_sign(args.app, signer)

if __name__=='__main__':
    main()
