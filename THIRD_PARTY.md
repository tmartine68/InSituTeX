# Third-party notices

Original In Situ TeX code is licensed under the [GNU AGPL version 3](LICENSE).
Third-party components retain their respective licenses. The changes to
TeXpresso made in December 2026 add character mapping, a page renderer
and incremental checkpoints for multi-file editing.

## Mac release

The [release downloads](https://github.com/tmartine68/InSituTeX/releases)
include the application source, the exact engine source with patches,
and the runtime library sources with build recipes. See the
[rebuild instructions](macos/release/README.md) and
[engine notices](macos/release/ENGINE-NOTICES.md).

The Apple Silicon app bundles CPython 3.14.5 under the Python Software
Foundation license, PyMuPDF and MuPDF 1.28.2 under AGPLv3, and shared
libraries for rendering, fonts, text processing and compression. Portions
of this software are copyright © 2026 The FreeType Project
(www.freetype.org). All rights reserved. See the app's
`Contents/Resources/Notices` directory for individual licenses and credits.
The distribution build adjusts library search paths and signs the local
copies. It loads MacTeX separately from the user's TeX installation.

## TeXpresso and Tectonic

The [incremental build scripts](experiments/incremental/) apply patches to
[TeXpresso at `e8df770`](https://github.com/let-def/texpresso/tree/e8df7709077b2f86f6e16e6c86ceefb86de06f8d)
in a local build directory. The patches contain excerpts of TeXpresso and
its [Tectonic-derived XeTeX sources](https://github.com/let-def/texpresso/blob/e8df7709077b2f86f6e16e6c86ceefb86de06f8d/src/engine/engine/xetex-xetex0.c).
The Tectonic files identify the following copyrights under the MIT license.

```text
Copyright 2016-2018 The Tectonic Project
Copyright 2016-2019 The Tectonic Project
Copyright 2016-2022 The Tectonic Project
```

The MIT terms and [TeXpresso notice](https://github.com/let-def/texpresso/blob/e8df7709077b2f86f6e16e6c86ceefb86de06f8d/LICENSE) follow.

```text
MIT License

Copyright (c) 2023 Frédéric Bour <frederic.bour@lakaban.net>

Permission is hereby granted, free of charge, to any person obtaining a copy of
this software and associated documentation files (the "Software"), to deal in
the Software without restriction, including without limitation the rights to
use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies
of the Software, and to permit persons to whom the Software is furnished to do
so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## SyncTeX

The character mapping patch extends Jérôme Laurens's **SyncTeX**.
These notices apply to excerpts from
[`xetex-synctex.h`](https://github.com/let-def/texpresso/blob/e8df7709077b2f86f6e16e6c86ceefb86de06f8d/src/engine/engine/xetex-synctex.h) and
[`xetex-synctex.c`](https://github.com/let-def/texpresso/blob/e8df7709077b2f86f6e16e6c86ceefb86de06f8d/src/engine/engine/xetex-synctex.c), respectively.
Both files carry the following permission notice.

```text
Copyright (c) 2008, 2009 jerome DOT laurens AT u-bourgogne DOT fr
Copyright (c) 2008-2017 jerome DOT laurens AT u-bourgogne DOT fr

Permission is hereby granted, free of charge, to any person
obtaining a copy of this software and associated documentation
files (the "Software"), to deal in the Software without
restriction, including without limitation the rights to use,
copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the
Software is furnished to do so, subject to the following
conditions:

The above copyright notice and this permission notice shall be
included in all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND,
EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES
OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND
NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT
HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY,
WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING
FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR
OTHER DEALINGS IN THE SOFTWARE
```

The C file adds the following condition.

```text
Except as contained in this notice, the name of the copyright holder
shall not be used in advertising or otherwise to promote the sale,
use or other dealings in this Software without prior written
authorization from the copyright holder.
```

## Dependencies and research references

- The renderer links [MuPDF](https://mupdf.com/). The Python backend imports
  [PyMuPDF](https://github.com/pymupdf/PyMuPDF). Artifex offers
  [AGPLv3 and commercial licensing](https://artifex.com/licensing).
  This project uses the AGPLv3 option.
- See [TeXpresso's build instructions](https://github.com/let-def/texpresso/blob/e8df7709077b2f86f6e16e6c86ceefb86de06f8d/INSTALL.md) for native
  libraries, including SDL2. [TeX Live](https://tug.org/texlive/) supplies
  TeX programs, packages and fonts under their own terms.
- Browser tests use [Playwright](https://github.com/microsoft/playwright)
  (Apache-2.0).
- The original source-mapping research used a separate
  [SwiftLaTeX checkout](https://github.com/SwiftLaTeX/SwiftLaTeX/blob/f9e86b386759772c0c50ac4dd518a8b4aa09425c/LICENSE)
  (AGPLv3). The incremental engine implements its own mapping in TeXpresso.
