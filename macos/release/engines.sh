#!/bin/bash
# Build both pinned engine variants. Match the renderer to the MuPDF ABI
# shipped in the exact same PyMuPDF wheel as the Python service.
set -euo pipefail
root=$(cd "$(dirname "$0")/../.." && pwd)
patches="$root/experiments/incremental"
src=$1
dest=$2
export MACOSX_DEPLOYMENT_TARGET=26.0
export HOMEBREW_NO_AUTO_UPDATE=1
export COPYFILE_DISABLE=1
brew=$(brew --prefix)
wheel=pymupdf-1.28.2-cp310-abi3-macosx_11_0_arm64.whl
echo "7113846b35dbf0a033f088e4f4fb543dabeb4b0b12c112966a1ca1ee2d5eacae  $src/$wheel" | shasum -a 256 -c -
mkdir -p "$dest"
cd "$dest"
unzip -qo "$src/$wheel" 'pymupdf/*'
for flavor in tagged-txp project-txp; do
    mkdir "$flavor"
    tar -xzf "$src/InSituTeX-Engine-Source.tar.gz" -C "$flavor" --strip-components=3 InSituTeX-Engine-Source/upstream/texpresso
    (
        cd "$flavor"
        if [[ "$flavor" == tagged-txp ]]; then
            for change in texpresso headings author; do patch -p1 -F 0 < "$patches/$change.patch"; done
        else
            patch -p1 -F 0 < "$patches/checkpoint.patch"
            cp "$patches/checkpoint.h" src/engine/main/
        fi
        mkdir -p build/objects build/frontend
        cat > Makefile.config <<MAKE
CFLAGS=-O2 -I. -fPIC -I../../../pymupdf/mupdf-devel/include -I$brew/include
CC=clang \$(CFLAGS)
LDCC=clang++ \$(CFLAGS)
LIBS=-L../../../pymupdf -L$brew/lib -lmupdf -lm -lfreetype -lSDL2 -Wl,-dead_strip_dylibs
MAKE
        make common
        make -j8 _LDFLAGS=-Wl,-dead_strip_dylibs texpresso-xetex
        if [[ "$flavor" == tagged-txp ]]; then
            make -C src/frontend -j8 texpresso
            cd src/frontend
            patch -o ../../build/browser.c main.c < "$patches/browser.patch"
            make -f Makefile -f - browser <<'MAKE'
browser:
	$(CC) -I../dvi/ -I../include -c ../../build/browser.c -o $(DIR)/browser.o
	$(LDCC) -o $(BUILD)/browser $(DIR)/driver.o $(DIR)/browser.o $(DIR)/logo.o $(DIR_OBJECTS) $(DIR)/libmydvi.a $(BUILD)/common/libcommon.a $(LIBS)
MAKE
        fi
    )
done
