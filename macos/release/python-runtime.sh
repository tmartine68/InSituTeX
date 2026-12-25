#!/bin/bash
# Build a private, relocatable interpreter. This is not the developer's venv.
set -euo pipefail
src=$1
dest=$2
echo "9c22bfe9939a6c5418fc74b289a5f1cc41859ae82ac6b163016b5844bd0a86bc  $src/Python-3.14.5.tgz" | shasum -a 256 -c -
mkdir -p "$dest/build" "$dest/bin" "$dest/lib/python3.14/lib-dynload"
tar -xzf "$src/Python-3.14.5.tgz" -C "$dest/build" --strip-components=1
cd "$dest/build"
export MACOSX_DEPLOYMENT_TARGET=26.0 PATH=/usr/bin:/bin:/usr/sbin:/sbin
export CFLAGS="-O2 -g0 -ffile-prefix-map=$PWD=/usr/src/python"
# They exist on the build host, but are unavailable on macOS 26.
export ac_cv_func_dup3=no ac_cv_func_pipe2=no ac_cv_header_libintl_h=no
./configure --prefix=/usr/local --disable-test-modules --without-ensurepip --with-pkg-config=no
make -j8
cp python.exe ../bin/python3
strip -x ../bin/python3
cp -R Lib/. ../lib/python3.14/
cp build/lib.macosx-*/*.so ../lib/python3.14/lib-dynload/
cp LICENSE ../PSF-LICENSE.txt
cd ..
# Keep the runtime library. Don't ship bytecode, test data or package managers.
python=/usr/bin/python3
"$python" - <<'PY'
import pathlib, shutil
base = pathlib.Path("lib/python3.14")
for path in ("test","idlelib","tkinter","ensurepip","venv","turtledemo","site-packages"):
    shutil.rmtree(base/path,ignore_errors=True)
for d in list(base.rglob("__pycache__")):
    shutil.rmtree(d,ignore_errors=True)
PY
bin/python3 -EsB -c 'import http.server, ctypes, zlib, subprocess, socket, hashlib, plistlib'
