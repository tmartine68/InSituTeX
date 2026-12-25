#!/bin/bash
# Experimental arm64 source build in a disposable copy only.
set -eu
mkdir -p .local/native
git -C upstream/SwiftLaTeX archive f9e86b386759772c0c50ac4dd518a8b4aa09425c webassembly | tar -x -C .local/native
cd .local/native/webassembly
export PKG_CONFIG_PATH="/opt/homebrew/opt/icu4c/lib/pkgconfig:${PKG_CONFIG_PATH:-}"
deps="icu-uc icu-i18n harfbuzz freetype2 libpng fontconfig"
sed -i '' 's/emar rcs xpdf.a/true/;s%TextString.cc%TextString.cc xpdf/PDFDocEncoding.cc%' xpdf/Makefile
sed -i '' 's@xpdf/xpdf.a@xpdf/goo/*.o xpdf/xpdf/*.o@' Makefile
make -C xpdf -j6 CXX=clang++ CFLAGS="-O1 -std=c++17 -fno-exceptions -fno-rtti"
python3 - <<'PY'
p='kpseemu.c'
s=open(p).read()
s=s[:s.index('#ifndef WEBASSEMBLY_BUILD')]+s[s.index('static void _prepend'):]
s=s[:s.index('  // Download from network')]+r"""
  if (strspn(local_name,"abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._+-") != strlen(local_name) || local_name[0]=='-') return NULL;
  char cmd[1024], path[2048];
  snprintf(cmd,sizeof(cmd),"kpsewhich -progname=xelatex '%s'",local_name);
  FILE *f=popen(cmd,"r");
  if (!f) return NULL;
  char *found=fgets(path,sizeof(path),f);
  pclose(f);
  if (!found) return NULL;
  path[strcspn(path,"\n")]=0;
  return concat3("",path,NULL);
}
"""
open(p,'w').write(s)
PY
sed -i '' "s/#ifndef WEBASSEMBLY_BUILD/#if 1/" main.c
echo 'char *fontconfig_search_font(const char *name, const char *variant) { return NULL; }' >> main.c
make -B -j6 CC='clang -std=gnu11' CXX='clang++ -std=c++17' CFLAGS="-DWEBASSEMBLY_BUILD -O1 -Wno-parentheses-equality -Wno-pointer-sign -fcommon $(pkg-config --cflags $deps)" CXX_LINK="clang++ -Wl,-dead_strip -o swift-native $(pkg-config --libs $deps) -lz"
