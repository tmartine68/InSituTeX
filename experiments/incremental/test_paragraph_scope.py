"""Standalone paragraph shortcuts require an actual body glyph on the current page."""
import shutil
import subprocess
import unittest

from bridge import prose_row
from equations import units
from live import Live
from project import render_project


class ParagraphScope(unittest.TestCase):
    def setUp(self):
        self.engine = Live()
        self.addCleanup(self.engine.close)

    def hits(self, source):
        return {h[0]: h for p in self.engine.render(source)['pages'] for h in p['hits']}

    def test_body_flag_excludes_editable_fields_and_references(self):
        source = r"""\documentclass{article}
% 🧪
\title{Example Paper}
\author{Jane Author}
\date{}
\begin{document}
\maketitle
\section{Heading}
Alpha words.

\texttt{Field}
\begin{table}
\centering
Inside
\end{table}
\begin{thebibliography}{1}
\bibitem{a}
Record words.
\end{thebibliography}
\end{document}
""".replace('\n', '\r\n')
        hits = self.hits(source)
        for word in ['Example', 'Jane', 'Heading', 'Alpha', 'Field', 'Inside', 'Record']:
            at = units(source[:source.index(word)])
            self.assertEqual(hits[at][5:], [None, 1] if word == 'Alpha' else [], word)

    def test_incremental_split_break_and_join_keep_both_edges(self):
        for nl in ['\n', '\r\n']:
            start = nl.join([r'\documentclass{article}', '% 🧪', r'\begin{document}', 'Alpha.'])
            for gap in [' ', nl + nl, r'\\{}' + nl, ' ']:
                with self.subTest(nl=nl, gap=gap):
                    source = start + gap + 'Beta.' + nl + r'\end{document}' + nl
                    hits = self.hits(source)
                    a, b = units(start), units(start + gap)
                    # The command and whitespace are never editable glyphs.
                    self.assertEqual(sorted(hits), [*range(a-6, a), *range(b, b+5)])
                    self.assertTrue(all(h[5:] == [None, 1] for h in hits.values()))
                    if gap == ' ':
                        self.assertAlmostEqual(hits[a-1][2], hits[b][2], delta=1)
                    else:
                        self.assertGreater(hits[b][2], hits[a-1][2] + 5)

    def test_only_a_terminal_forced_break_is_masked(self):
        for suffix in [br'\\', br'\\{}', br'\\{}  ']:
            self.assertEqual(prose_row(b'Alpha.' + suffix), b'Alpha.')
        for suffix in [br'\\*', br'\\[1pt]', br'\\{}Beta.', br'\\{text}', br'\macro\\{}']:
            self.assertIsNone(prose_row(b'Alpha.' + suffix))

    def test_first_acs_paragraph_after_spacing_change(self):
        if not shutil.which('kpsewhich') or subprocess.run(
                ['kpsewhich','achemso.cls'],stdout=subprocess.DEVNULL).returncode:
            self.skipTest('requires the achemso class')
        source = r"""\documentclass[journal=jctcce]{achemso}
\title{Example}
\author{Test}
\affiliation{Lab}
\email{lab@example.org}
\begin{document}
PRESET
Alpha words.
\end{document}
"""
        for preset in [r'\setstretch{1}', r'\onehalfspacing', r'\doublespacing', r'\singlespacing']:
            with self.subTest(preset=preset):
                text = source.replace('PRESET', preset)
                start = text.index('Alpha')
                expected = {start+i for i,c in enumerate('Alpha words.') if c != ' '}
                standalone = self.hits(text)
                project = dict(root='main.tex', active='main.tex', files={'main.tex': text})
                pages = render_project(project, text)['pages']
                self.assertEqual({i for i,h in standalone.items() if h[5:] == [None, 1]}, expected)
                self.assertEqual({h[0] for p in pages for h in p['hits'] if h[6]}, expected)
