# In Situ TeX · Typesetting engine notices

The native renderer and two XeTeX executables build on
[TeXpresso](https://github.com/let-def/texpresso/tree/e8df7709077b2f86f6e16e6c86ceefb86de06f8d)
by Frédéric Bour. In December 2026 the In Situ TeX project added character
mapping, a headless page renderer and checkpoints for multi-file projects.
The In Situ TeX changes are under GNU AGPL version 3. The upstream code
retains its original notices. These programs come without warranty.

- TeXpresso, Tectonic portions and QOI carry MIT notices.
- XeTeX and Jérôme Laurens’s SyncTeX carry the permission notices reproduced
  in [NOTICES.txt](engine-licenses/NOTICES.txt), along with the MT19937
  redistribution terms and additional copyright credits.
- The engines include dvipdfmx code under the GNU GPL version 2 or later
  and Libgcrypt portions under the GNU LGPL version 2.1 or later. For SIL
  International’s TECkit the GNU LGPL option applies. The
  [engine licenses](engine-licenses/) directory includes the GPL and LGPL
  texts. See the release’s separate notices for MuPDF and other libraries.

## Get the source

Download the engine source archive and the application source for the same
version from [In Situ TeX releases](https://github.com/tmartine68/InSituTeX/releases).
The engine archive includes the full upstream tree, the exact In Situ TeX
patches and build instructions. Use the matching application source for the
release build scripts and library versions. You can modify and rebuild the
engine, including its LGPL components, and relink it with modified libraries.
