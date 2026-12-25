"""The incremental response must reconstruct every fresh page exactly."""
import unittest

from project import render_project


class ProjectUpdates(unittest.TestCase):
    def test_clean_and_delta_agree_after_reflow(self):
        main = r"""\documentclass{article}
\begin{document}
First page.
\input{chapter}
\end{document}
"""
        chapter = '\\newpage\nA sentence.\n\\newpage\nLast page.'
        project = dict(root='main.tex',active='chapter.tex',
                       files={'main.tex':main,'chapter.tex':chapter})
        def render(source,previous=()):
            keys = [{key:p[key] for key in ('pixels','mapping')} for p in previous]
            return render_project(dict(project,previous=keys),source)['pages']

        original = render(chapter)
        self.assertEqual(len(original),3)
        longer = chapter.replace('A sentence.', 'New text.\n\\newpage\nA sentence.')
        expanded = render(longer)
        self.assertEqual(len(expanded),4)
        for before,source,fresh in ((original,longer,expanded),(expanded,chapter,original)):
            update = render(source,before)
            self.assertNotIn('image',update[0])
            self.assertNotIn('hits',update[0])
            self.assertNotIn('equations',update[0])
            self.assertNotIn('citations',update[0])
            self.assertNotIn('captions',update[0])
            self.assertNotIn('cells',update[0])
            self.assertNotIn('figures',update[0])
            self.assertNotIn('comments',update[0])
            self.assertIn('image',update[1])
            result = [{**(before[i] if i<len(before) else {}),**p}
                      for i,p in enumerate(update)]
            self.assertEqual(result,fresh)
