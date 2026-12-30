"""Compare incremental page payloads to independent, complete XeLaTeX renders."""
import base64
import unittest

import pymupdf

from checkpoint import ENGINE, Session
from equations import units
from project import TARGETS, render_project


ROOT = 'main.tex'
FIRST = 'chapters/part.tex'
LAST = 'appendix/part.tex'


@unittest.skipUnless(ENGINE.is_file(), 'build the checkpoint engine for this test')
class PageReuse(unittest.TestCase):
    def setUp(self):
        self.session = Session()
        self.addCleanup(self.session.close)

    def render(self, active, previous=(), *, resumed=True, require_reuse=False):
        project = dict(root=ROOT, active=active, files=self.files)
        hashes = [dict(pixels=p['pixels'], mapping=p['mapping']) for p in previous]
        source = self.files[active]
        result = render_project(dict(project, previous=hashes), source, session=self.session)
        if resumed:
            self.assertIsNotNone(result['checkpoint'], 'silently fell back to a stock render')
        if require_reuse:
            self.assertGreater(result['checkpoint']['reusedPages'], 0)
            self.assertGreater(result['checkpoint']['reusedTraces'], 0)
        self.assertTrue(self.session.tmp, 'no checkpoint established')
        stock = render_project(project, source)
        for key in ('hash', 'warnings', 'oversizedFloats'):
            self.assertEqual(result[key], stock[key], key)
        self.assertFalse(result['warnings'])
        self.assertEqual(len(result['pages']), len(stock['pages']))
        for i, (page, expected) in enumerate(zip(result['pages'], stock['pages'])):
            with self.subTest(page=i+1):
                old = previous[i] if i < len(previous) else {}
                # The renderer and the client may have different last revisions.
                # Only the client's two independent hashes permit omission.
                self.assertEqual('image' in page, old.get('pixels') != expected['pixels'])
                for key in TARGETS:
                    self.assertEqual(key in page, old.get('mapping') != expected['mapping'], key)
                complete = {**old, **page}
                self.assertEqual(complete.keys(), expected.keys())
                for key in ('width', 'height', 'pixels', *TARGETS, 'mapping', 'image'):
                    self.assertEqual(complete[key], expected[key], key)
        # Keep the independent client snapshot separate from mutable server data.
        return stock['pages']

    def test_repeated_pages_and_stale_client(self):
        line = 'Same words in office at 20\\%.\r\n'
        chapter = '% 🧪\r\n' + line + '\\newpage\r\n' + line
        self.files = {
            ROOT: r"""\documentclass{article}
\pagestyle{empty}
\begin{document}
\input{chapters/part}
\newpage
\input{common}
\newpage
\input{common}
\newpage
\input{appendix/part}
\end{document}
""",
            FIRST: chapter,
            LAST: chapter,
            'common.tex': line,
        }
        initial = self.render(FIRST, resumed=False)
        self.assertEqual(len(initial), 6)
        self.assertEqual(len({p['pixels'] for p in initial}), 1)
        # Identical but independent prose has one source per page. Both
        # expansions of a single literal input must remain uneditable.
        self.assertEqual(len({p['mapping'] for p in initial}), 5)
        for page, name in zip(initial, [FIRST, FIRST, None, None, LAST, LAST]):
            self.assertEqual({h[5] for h in page['hits']}, {name} if name else set())

        # Neither the glyph subset nor the diagnostic colors change.
        self.files[FIRST] = chapter.replace('Same words', 'Same  words', 1)
        shifted = self.render(FIRST, initial, require_reuse=True)
        self.assertEqual(shifted[1]['pixels'], initial[1]['pixels'])
        self.assertEqual(shifted[1]['hits'][0][0], units(self.files[FIRST].rsplit('Same', 1)[0]))
        # Both ends of atomic escapes must move, including after a ligature.
        escape = units(self.files[FIRST].rsplit(r'\%', 1)[0])
        self.assertIn((escape, escape+2), [(h[0], h[7]) for h in shifted[1]['hits'] if len(h)>7])
        self.assertNotEqual(shifted[1]['mapping'], initial[1]['mapping'])
        self.assertEqual(shifted[2:], initial[2:])

        self.files[LAST] = chapter.replace('Same', 'More', 1)
        self.render(LAST, shifted)
        # Discard the middle-page response before editing the last page.
        self.files[LAST] = self.files[LAST].replace('Same', 'Last')
        late = self.render(LAST, shifted)
        self.assertNotEqual(late[-2]['pixels'], shifted[-2]['pixels'])
        self.files[FIRST] = self.files[FIRST].replace('Same', 'New', 1)
        self.render(FIRST, late)

    def test_one_run_across_pages_and_repagination(self):
        # One physical source line has one diagnostic color. Its complete
        # glyph stream is required even if only the last page changes.
        body = 'Start here. ' + 'Blue sky and red sand. '*64 + 'Last words.'
        self.files = {
            ROOT: r"""\documentclass{article}
\pagestyle{empty}
\setlength{\textheight}{150pt}
\setlength{\textwidth}{240pt}
\begin{document}
\input{chapters/part}
\end{document}
""",
            FIRST: body,
        }
        initial = self.render(FIRST, resumed=False)
        self.assertGreaterEqual(len(initial), 3)
        self.assertTrue(all(p['hits'] for p in initial))
        self.files[FIRST] = body.replace('Last', 'Late')
        late = self.render(FIRST, initial)
        self.assertEqual(late[:-1], initial[:-1])
        self.assertNotEqual(late[-1]['pixels'], initial[-1]['pixels'])
        self.files[FIRST] = self.files[FIRST].replace('Start here', 'Start  here')
        shifted = self.render(FIRST, late, require_reuse=True)
        for before, after in zip(late, shifted):
            self.assertEqual(before['pixels'], after['pixels'])
            self.assertNotEqual(before['mapping'], after['mapping'])
        self.files[FIRST] = self.files[FIRST].replace('Blue', 'Blue and green', 1)
        reflow = self.render(FIRST, shifted)
        self.assertEqual(len(reflow), len(shifted))
        self.assertNotEqual(reflow[-1]['pixels'], shifted[-1]['pixels'])
        # Page-count changes can invalidate auxiliary references and re-prime.
        self.files[FIRST] = self.files[FIRST].replace('Start', 'Red clay. '*120 + 'Start')
        grown = self.render(FIRST, reflow, resumed=False)
        self.assertGreater(len(grown), len(shifted))
        self.files[FIRST] = body
        self.assertEqual(self.render(FIRST, grown, resumed=False), initial)
        self.files[FIRST] = body.replace('Last', 'Late')
        self.assertEqual(self.render(FIRST), late)

    def test_object_offsets_on_unchanged_page(self):
        pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 120, 60))
        pix.clear_with(48)
        self.files = {
            ROOT: r"""\documentclass{article}
\usepackage{graphicx,todonotes,setspace}
\onehalfspacing
\begin{document}
\input{chapters/part}
\clearpage
\input{appendix/part}
\bibliographystyle{plain}
\bibliography{refs}
\end{document}
""",
            FIRST: r"""Opening words.
\newpage
See the value $x+1$ in \cite{one} and Eq.~\ref{value}.
\todo[inline]{Check units.}
\begin{table}[ht]
\caption{Values}
\begin{tabular}{ll}
Blue & Red \\
Sand & Sky \\
\end{tabular}
\end{table}
\begin{figure}[ht]
\includegraphics[width=36bp]{images/plot.png}
\caption{The plot}
\end{figure}
""",
            LAST: r"""Closing words.
\begin{equation}
y=x+1\label{value}
\end{equation}
""",
            'images/plot.png': base64.b64encode(pix.tobytes('png')).decode(),
            'refs.bib': '@book{one,author={Smith},title={Data},publisher={Test},year={2020}}',
        }
        initial = self.render(FIRST, resumed=False)
        for key in TARGETS:
            # The reference points into the last chapter. That page
            # also holds the bibliography, independent of the citation.
            self.assertTrue(initial[-1 if key=='bibliography' else 1][key], key)
        self.files[FIRST] = self.files[FIRST].replace('Opening', 'Opening new')
        shifted = self.render(FIRST, initial, require_reuse=True)
        self.assertEqual(shifted[1]['pixels'], initial[1]['pixels'])
        for key in ('equations', 'references', 'citations', 'comments', 'captions', 'cells', 'figures'):
            for old, new in zip(initial[1][key], shifted[1][key], strict=True):
                self.assertEqual((new[0], new[6]), (old[0]+4, FIRST), key)
        # A paragraph split changes later diagnostic tag IDs even where
        # the printed page stays identical.
        self.files[FIRST] = self.files[FIRST].replace('Opening new', 'Opening\n\nnew')
        split = self.render(FIRST, shifted)
        self.assertEqual(split[1]['pixels'], shifted[1]['pixels'])
        self.assertNotEqual(split[1]['mapping'], shifted[1]['mapping'])
        self.files[LAST] = self.files[LAST].replace('Closing','Final')
        self.render(LAST, split)
