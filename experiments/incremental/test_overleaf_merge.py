"""Offline source fidelity and conflict checks. No editor, Git or TeX needed."""
import unittest

from overleaf_merge import Conflict, merge


class FileMerge(unittest.TestCase):
    def combines(self, base, mine, theirs, expected, *, text=True):
        for a, b in ((mine, theirs), (theirs, mine)):
            self.assertEqual(merge(base, a, b, text=text), expected)

    def review(self, base, mine, theirs, *, text=True):
        for a, b in ((mine, theirs), (theirs, mine)):
            with self.assertRaisesRegex(Conflict, r".+"):
                merge(base, a, b, text=text)

    def test_one_sided_and_identical_bytes_skip_decoding(self):
        for text in (True, False):
            self.combines(None, b"", None, b"", text=text)
            self.combines(None, b"", b"", b"", text=text)
            self.combines(b"x", None, None, None, text=text)
            self.combines(b"", b"", None, None, text=text)
            self.combines(b"", b"\xff", b"\xff", b"\xff", text=text)
            self.combines(b"\xff", b"\xff", b"\x00", b"\x00", text=text)

    def test_add_add_delete_edit_and_binary(self):
        self.review(None, b"", b"new")
        self.review(b"", None, b"new")
        self.review(b"text", b"changed", None)
        self.review(b"one two", b"one 2", b"1 two", text=False)
        for invalid in (b"\x00", b"caf\xe9"):
            self.review(b"a b", invalid + b" b", b"a c")
            self.review(invalid, b"one", b"two")

    def test_paragraph_with_citation_and_no_final_newline(self):
        base = ("Café Δ: The student cites \\cite{smith2020} for this result. "
                "Separately, the professor describes a stable minimum.").encode()
        mine = base.replace(b"smith2020", b"jones2025")
        self.combines(base, mine, base.replace(b"stable", b"shallow"),
                      mine.replace(b"stable", b"shallow"))

    def test_long_single_line_with_repeated_phrases(self):
        middle = " ".join(f"Sentence {i} discusses one experimental parameter." for i in range(65))
        base = (r"\cite{smith2020} begins the discussion. " + middle
                + " We observe a stable minimum.").encode()
        mine = base.replace(b"smith2020", b"jones2025")
        self.combines(base, mine, base.replace(b"stable", b"shallow"),
                      mine.replace(b"stable", b"shallow"))

    def test_preamble_comment_and_unchanged_bytes(self):
        base = ("% e\u0301 🧪\r\n\\documentclass{article}\r\n\\begin{document}\r\n"
                "Question. More words.\r\n\\end{document}").encode()
        local = base.replace(b"\\begin", b"\\usepackage{setspace}\r\n\\doublespacing\r\n\\begin")
        note = b"Question.\\todo[inline]{Check this.}"
        self.combines(base, local, base.replace(b"Question.", note),
                      local.replace(b"Question.", note))

    def test_unicode_character_edits(self):
        self.combines("甲乙丙丁".encode(), "甲乙丙山".encode(), "海乙丙丁".encode(), "海乙丙山".encode())
        self.combines(b"latex", b"LaTeX", b"lAtex", b"LATeX")
        self.review("Cafe\u0301".encode(), "Cafa\u0301".encode(), "Cafe\u0300".encode())
        self.review("👩‍🔬".encode(), "👨‍🔬".encode(), "👩‍💻".encode())

    def test_appending_a_sentence_does_not_move_a_period(self):
        self.combines(b"Last word.", b"Final word.", b"Last word. A test.", b"Final word. A test.")
        self.combines(b"a\nb\n", b"a\nextra\nb\n", b"a\nB\n", b"a\nextra\nB\n")

    def test_overlapping_line_ranges_and_repeated_identical_edit(self):
        self.combines(b"a b\r\nfirst then last\r\nx y", b"A B\r\nFIRST then last\r\nx y",
                      b"a b\r\nfirst then LAST\r\nX Y", b"A B\r\nFIRST then LAST\r\nX Y")
        self.combines(b"one or two or three", b"1 or 2 or three", b"one or 2 or 3", b"1 or 2 or 3")
        self.combines(b"ABC\nDEF\n", b"ABC\nDEF", b"ABC\nchanged\n", b"ABC\nchanged")

    def test_numbers_and_macro_arguments_are_indivisible(self):
        cases = [
            ("12.34", "92.34", "12.35"),
            ("12.34 eV", "92.34 eV", "12.34 kJ"),
            ("$12.34$~eV", "$92.34$~eV", "$12.34$~kJ"),
            ("E3.5", "E2.5", "E3.9"),
            ("-1.2e-3", "+1.2e-3", "-1.2e-2"),
            (r"\cite{smith:paper-2020}", r"\cite{jones:paper-2020}", r"\cite{smith:paper-2025}"),
            (r"\citet[p. 3]{a.b}", r"\citet[p. 5]{a.b}", r"\citet[p. 3]{a.c}"),
            (r"\oldmacro{value}", r"\newmacro{value}", r"\oldmacro{other}"),
            (r"\energy", r"\Energy", r"\energY"),
            (r"\newcommand{\Ea}{12}", r"\newcommand{\Eb}{12}", r"\newcommand{\Ea}{21}"),
            (r"\def\Ea#1{12}", r"\edef\Ea#1{12}", r"\def\Ea#1{21}"),
            ("\\cite{a,\nb}", "\\cite{z,\nb}", "\\cite{a,\nz}"),
            ("\\cite% note\n{a:b}", "\\cite% note\n{z:b}", "\\cite% note\n{a:z}"),
            ("\\newcommand{\\A}% c\n{red}", "\\newcommand{\\B}% c\n{red}", "\\newcommand{\\A}% c\n{blue}"),
            ("@article{Author:2020,", "@article{Editor:2020,", "@article{Author:2025,"),
            ("- 12.34", "+ 12.34", "- 12.35"),
            (r"$12.34\times 10^{-3}$", r"$92.34\times 10^{-3}$", r"$12.34\times 10^{-5}$"),
            (r"\[12 \pm 0.1\]", r"\[13 \pm 0.1\]", r"\[12 \pm 0.2\]"),
        ]
        for case in cases:
            with self.subTest(case=case):
                self.review(*(s.encode() for s in case))

    def test_overlap_same_point_and_ambiguous_repetitions(self):
        self.review(b"the cat", b"a dog", b"the mouse")
        self.review(b"A B", b"A one B", b"A two B")
        self.review(b"word", b"words", b"word!")
        self.review(b"a\nb\n", b"a\n1\nb\n", b"a\n2\nb\n")
        self.review(b"word word", b"word", b"other word")
        self.review(b"same\nsame\n", b"same\n", b"new\nsame\n")
        self.review(b"abcabc", b"abc", b"abcxyz")
        self.review(b"abc", b"xyz", b"abcxyz")
        self.review(b"steady", b"ready", b"steads")
        self.review(b"cat", b"car", b"bat")
        self.review(b"a b c", b"", b"a b c x")

    def test_insertions_next_to_replacements(self):
        for base, mine, theirs in (
            (b"A\n", b"Before\nA\n", b"Before\nB\n"),
            (b"A\n", b"A\nAfter\n", b"B\nAfter\n"),
            (b"Text", br"Text\todo{Units}", br"Tests\todo{Units}"),
            (b"Energy $1$", b"Energy $1$ eV", b"Energy $2$ eV"),
        ):
            self.combines(base, mine, theirs, theirs)
        self.review(b"Energy $1$", b"Energy $1$ eV", b"Energy $2$ kJ")
        self.review(b"Sample text.", b"SampleY text.", b"Sample X text.")
        self.review(b"A B", b"C X B", b"A X D")
        self.review(b"A\nB\n", b"C\nX\nB\n", b"A\nY\nD\n")

    def test_bounded_repeated_input(self):
        base = b"again " * 5000
        self.review(base, b"before " + base, base + b" after")
