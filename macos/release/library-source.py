"""Collect exact library sources and notices for the Mac release, offline once cached."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile

root = Path(sys.argv[1]).resolve()
sources = root/'Sources'
notes = root/'Notices'
recipes = sources/'Homebrew'
brew = Path('/opt/homebrew')
for folder in (notes, recipes):
    folder.mkdir(parents=True, exist_ok=True)
versions = {
    'sdl2':'2.32.10','libpng':'1.6.58','harfbuzz':'14.4.0','graphite2':'1.3.15',
    'icu4c@78':'78.3','glib':'2.88.3','gettext':'1.0','freetype':'2.14.3','pcre2':'10.48',
}
extra = {
    'gettext':['https://mirrors.kernel.org/gnu/gettext/gettext-1.0.tar.gz',
               'https://mirrors.ocf.berkeley.edu/gnu/gettext/gettext-1.0.tar.gz'],
    'freetype':['https://download-mirror.savannah.gnu.org/releases/freetype/freetype-2.14.3.tar.xz',
                'https://distfiles.macports.org/freetype/freetype-2.14.3.tar.xz'],
    'libpng':['https://distfiles.macports.org/libpng/libpng-1.6.58.tar.xz',
              'https://download.sourceforge.net/libpng/libpng-1.6.58.tar.xz'],
}
def digest(path):
    return sha256(path.read_bytes()).hexdigest()

def fetch(file, urls, expected):
    if file.exists() and digest(file)==expected:
        return
    for url in urls:
        tmp = file.with_suffix(file.suffix+'.part')
        result = subprocess.run(['curl','-fsSL','--proto','=https','--proto-redir','=https',
                                 '--connect-timeout','8','--max-time','130','-o',tmp,url])
        if result.returncode==0 and digest(tmp)==expected:
            tmp.replace(file)
            print('Verified', file.name, flush=True)
            return
        tmp.unlink(missing_ok=True)
    raise RuntimeError('Could not verify '+file.name)

def collect(name):
    keg = (brew/'opt'/name).resolve()
    if keg.name.split('_')[0]!=versions[name]:
        raise ValueError('Expected '+name+' '+versions[name])
    recipe = keg/'.brew'/(name+'.rb')
    text = recipe.read_text()
    urls = re.findall(r'^  (?:url|mirror) "(https://[^"]+)"',text,re.M)
    hashcode = re.search(r'^  sha256 "([a-f0-9]{64})"',text,re.M)[1]
    archive = sources/urls[0].split('/')[-1]
    fetch(archive,extra.get(name,[])+urls,hashcode)
    shutil.copyfile(recipe, recipes/recipe.name)
    with tarfile.open(archive) as tar:
        for entry in tar:
            path = Path(entry.name)
            if (not entry.isfile() or len(path.parts)>4 or '..' in path.parts or path.is_absolute()
                or not re.match(r'^(?:license|licence|copying|copyright|ftl|authors|notice)(?:[.-].*)?$',path.name,re.I)):
                continue
            out = notes/name/path
            out.parent.mkdir(parents=True,exist_ok=True)
            out.write_bytes(tar.extractfile(entry).read())
    for p in keg.iterdir():
        if p.is_file() and re.match(r'^(COPYING|LICENSE)(?:\.\w+)?$',p.name,re.I):
            (notes/name).mkdir(exist_ok=True)
            shutil.copyfile(p, notes/name/p.name)
    if not (notes/name).is_dir():
        raise RuntimeError('Missing notice: '+name)
    return f'{name} {keg.name}   {urls[0]}   {hashcode}'

with ThreadPoolExecutor(max_workers=5) as pool:
    info = list(pool.map(collect,versions))
patch = recipes/'Patches/glib/hardcoded-paths.diff'
patch.parent.mkdir(parents=True,exist_ok=True)
core = 'https://raw.githubusercontent.com/Homebrew/homebrew-core/HEAD/'
fetch(patch,[core+'Patches/glib/hardcoded-paths.diff'],
      'd846efd0bf62918350da94f850db33b0f8727fece9bfaf8164566e3094e80c97')
fetch(recipes/'core-LICENSE.txt',[core+'LICENSE.txt'],
      'f80329e58613ad669c0e73cb132d8060b9b2c55e339c73848068e4d1567f4627')
(notes/'Libraries.txt').write_text('In Situ TeX includes the following dynamically linked libraries.\n'
    'The release contains their original sources and Homebrew recipes.\n'
    'Portions of this software are copyright © 2026 The FreeType Project (www.freetype.org). '
    'All rights reserved.\nGraphite2 and GNU libintl use the LGPL 2.1 option.\n\n'+'\n'.join(info)+'\n')
