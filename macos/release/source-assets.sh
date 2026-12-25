#!/bin/bash
# Inputs must be the verified upstream sources, never a developer checkout.
set -euo pipefail
cd "$(dirname "$0")/../.."
inputs=$1
libraries=$2
dest=$3
export COPYFILE_DISABLE=1
mkdir -p "$dest"
cp "$inputs/InSituTeX-Engine-Source.tar.gz" "$dest/"
# Copy upstream archives verbatim and omit filesystem metadata from the wrapper.
python3 - "$inputs" "$libraries" "$dest" <<'PY'
import sys, tarfile
from pathlib import Path
inputs,libs,dest = map(Path,sys.argv[1:])
files = {p.name:p for p in [inputs/'Python-3.14.5.tgz',inputs/'pymupdf-1.28.2.tar.gz',
                            inputs/'mupdf-1.28.2-source.tar.gz']}
for path in (libs/'Sources').rglob('*'):
    if path.is_file() and not path.is_symlink() and path.suffix in ('.xz','.gz','.tgz','.bz2','.diff','.rb','.txt'):
        files['Libraries/'+str(path.relative_to(libs/'Sources'))] = path
if len([k for k in files if k.startswith('Libraries/') and k.endswith(('.tgz','.xz','.gz','.bz2'))])!=9:
    raise ValueError('Expected all nine library sources')
files['Libraries/SOURCES.txt'] = libs/'Notices/Libraries.txt'
with tarfile.open(dest/'InSituTeX-Runtime-Source.tar','w') as archive:
    for name,path in sorted(files.items()):
        entry = tarfile.TarInfo('InSituTeX-Runtime-Source/'+name)
        entry.size = path.stat().st_size
        with path.open('rb') as f:
            archive.addfile(entry,f)
PY
cd "$dest"
shasum -a 256 InSituTeX-*.dmg InSituTeX-*.tar* > SHA256SUMS.txt
shasum -a 256 -c SHA256SUMS.txt
