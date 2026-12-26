"""Synthetic two-file paper for the manual Overleaf pilot.

Generate a fresh upload with "seed FILE.zip". Check an export with
"verify STAGE --zip FILE.zip --pdf FILE.pdf [--log FILE.log]".
Never extract or compile downloaded files. Keep the seed available to the
private worker without importing the PDF renderer or any test adapters.
"""
import argparse
import json
from pathlib import Path
import re
import stat
import unicodedata
from zipfile import BadZipFile, ZipFile, ZipInfo


ROOT = "main.tex"
CHAPTER = "chapters/a.tex"
_MAIN = br"""\documentclass{article}
% Keep this  double space.
\listfiles
\usepackage{setspace}
\usepackage{todonotes}
\doublespacing
\pagestyle{empty}
\begin{document}
\section*{Synthetic energy study}
\input{chapters/a}
\end{document}
"""

# The first round trip changes the inline note locally and restores it
# online. Both authors then start their independent changes from the seed.
_CASES = {
    #             reference, conclusion, energy (eV), note
    "seed":       (1, "preliminary", 12, "units"),
    "outbound":   (1, "preliminary", 12, "energy"),
    "student":    (2, "preliminary", 12, "units"),
    "professor":  (1, "final",       12, "units"),
    "merged":     (2, "final",       12, "units"),
    "mine":       (2, "final",       14, "units"),
    "theirs":     (2, "final",       15, "units"),
    "resolved":   (2, "final",       14, "units"),
}
STAGES = tuple(_CASES)


def _content(stage):
    reference, conclusion, energy, note = _CASES[stage]
    paragraph = (f"Reference {reference} describes the model. The sample was held at room "
                 f"temperature. The energy is {energy} eV. The result is {conclusion}.")
    return paragraph, f"Check the {note}."


def expected_files(stage: str) -> dict[str, bytes]:
    paragraph, note = _content(stage)
    chapter = paragraph + "\n\n\\todo[inline]{" + note + "}\n"
    return {ROOT: _MAIN, CHAPTER: chapter.encode("ascii")}


def seed_files() -> dict[str, bytes]:
    return expected_files("seed")


def write_seed(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(path, "x") as archive:
        for name, content in seed_files().items():
            archive.writestr(ZipInfo(name), content)


def verify_zip(path: Path, stage: str):
    """Compare actual bytes including comments, blank lines and final LF."""
    expected = expected_files(stage)
    seen = set()
    with ZipFile(path) as archive:
        for entry in archive.infolist():
            name = entry.filename
            kind = stat.S_IFMT(entry.external_attr >> 16)
            if entry.orig_filename != name or name in seen:
                raise ValueError("Invalid or duplicate ZIP entry")
            seen.add(name)
            if name == "chapters/" and kind in (0, stat.S_IFDIR) and not entry.file_size:
                continue
            if name not in expected or kind not in (0, stat.S_IFREG) or entry.flag_bits & 1:
                raise ValueError("Unexpected file, link or encrypted ZIP entry")
            data = expected[name]
            if entry.file_size != len(data) or archive.read(entry) != data:
                raise ValueError(f"Source bytes differ in {name}")
    if expected.keys() - seen:
        raise ValueError("Missing pilot file")
    return {"exactBytes": sorted(expected)}


def verify_pdf(path: Path, stage: str):
    """Compare the printed words and layout without assuming matching engines."""
    import pymupdf

    paragraph, note = _content(stage)
    with pymupdf.open(path, filetype="pdf") as doc:
        if not doc.is_pdf or doc.needs_pass or len(doc) != 1:
            raise ValueError("Expected a single unencrypted PDF page")
        page = doc[0]
        words = page.get_text("words")
        # pdfTeX and XeTeX can encode the fi ligature differently.
        printed = unicodedata.normalize("NFKC", " ".join(w[4] for w in words))
        if printed != f"Synthetic energy study {paragraph} {note}":
            raise ValueError("Printed text differs from the expected stage")
        positions = {unicodedata.normalize("NFKC", w[4]): w for w in words}
        gap = positions["result"][1] - positions["Reference"][1]
        # The two body lines use 10pt article, double spaced with setspace.
        if abs(gap - 20 * 72 / 72.27) > 0.2:
            raise ValueError("Expected double spacing in the paragraph")
        box = pymupdf.Rect(*positions["Check"][:4])
        if not any(d["fill"] and d["rect"].contains(box) and d["rect"].width > 300
                   for d in page.get_drawings()):
            raise ValueError("Missing inline note box")
    return {"pages": 1, "text": "matched", "lineGapPDFPoints": round(gap, 2),
            "inlineNote": True}


def compiler_report(path: Path):
    """Report only engine and package versions from the separate LaTeX log."""
    log = path.read_text(errors="replace")
    engine = re.search(r"^This is ((?:XeTeX|pdfTeX|LuaHBTeX), Version [\d.-]+"
                       r"(?: \(TeX Live \d{4}\))?)", log, re.M)
    versions = dict(re.findall(
        r"^ *(article\.cls|setspace\.sty|todonotes\.sty) +"
        r"(\d{4}[-/]\d{2}[-/]\d{2}(?: v[\w.]+)?)", log, re.M))
    return {"engine": engine[1] if engine else None, "packages": versions}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    seed = commands.add_parser("seed")
    seed.add_argument("path", type=Path)
    verify = commands.add_parser("verify")
    verify.add_argument("stage", choices=STAGES)
    for option in ("zip", "pdf", "log"):
        verify.add_argument("--" + option, type=Path)
    args = parser.parse_args()
    if args.action == "seed":
        if args.path.exists():
            parser.error("Choose a new ZIP path to preserve the existing file")
        write_seed(args.path)
        return 0
    if not (args.zip or args.pdf):
        parser.error("Supply a source ZIP, a PDF or both")

    report = {"stage": args.stage}
    failed = False
    for key, path, check in (("source", args.zip, verify_zip), ("pdf", args.pdf, verify_pdf)):
        if path:
            try:
                report[key] = check(path, args.stage)
            except (ValueError, OSError, RuntimeError, BadZipFile) as exc:
                failed = True
                report[key] = {"error": str(exc)}
    if args.log:
        try:
            report["compiler"] = compiler_report(args.log)
        except OSError:
            failed = True
            report["compiler"] = {"error": "Could not read the compiler log"}
    print(json.dumps(report, indent=2))
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
