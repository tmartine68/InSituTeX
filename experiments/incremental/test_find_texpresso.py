"""Find uses printed glyphs even where TeXpresso has no editable range."""
import unittest
from unicodedata import normalize

from live import Live, printed_lines


class FindTeXpresso(unittest.TestCase):
    def test_legacy_or_incomplete_frames_fall_back_to_edit_map(self):
        frame = dict(geometry=[[12,20,14,22,18],[18,20,14,22,25]])
        self.assertFalse(printed_lines(frame))
        self.assertFalse(printed_lines(dict(frame,search=[[65]])))
        self.assertFalse(printed_lines(dict(frame,search=[[0,0]])))
        self.assertEqual(printed_lines(dict(frame,search=[[65,66]])),
                         [['AB',14,22,[12,18,18,25]]])

    def test_printed_text_tracks_incremental_revisions(self):
        source = r"""\documentclass{article}
\newcommand{\phrase}{Visible expansion}
\begin{document}
% Hidden comment
\section{Find this}
The first office.
\newpage
\phrase{} appears twice. \phrase{}
\end{document}
"""
        engine = Live()
        self.addCleanup(engine.close)
        def text(page):
            for line,top,bottom,edges in page['search']:
                self.assertLess(top,bottom)
                self.assertEqual(len(edges),len(line)*2)
            return normalize('NFKC',' '.join(row[0] for row in page['search']))
        first,second = engine.render(source)['pages']
        self.assertIn('Find this',text(first))
        self.assertIn('The first office.',text(first))
        self.assertNotIn('Hidden comment',text(first))
        self.assertEqual(text(second).count('Visible expansion'),2)
        self.assertNotIn('phrase',text(second))
        self.assertFalse(any(hit[0]<source.index(r'\begin') for hit in second['hits']))
        updated = engine.render(source.replace('Visible','Updated'))['pages']
        self.assertEqual(text(first),text(updated[0]))
        self.assertEqual(text(updated[1]).count('Updated expansion'),2)
        self.assertNotIn('Visible expansion',text(updated[1]))
