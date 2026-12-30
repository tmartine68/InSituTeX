"""The incremental response must reconstruct every fresh page exactly."""
import unittest

from project import render_project


class ProjectUpdates(unittest.TestCase):
    def test_run_in_heading_break_does_not_shift_previous_page(self):
        # The second run-in heading falls on page two. A vertical special
        # before its body used to change the glue on page one, blocking
        # both the preceding heading and the paragraphs below it.
        source = r"""\documentclass{article}
\setlength{\textheight}{250pt}
\flushbottom
\begin{document}
Index 180. \par
\vspace*{180pt}
\paragraph{First paragraph.} Here is some short text.

Another line of text with no trouble.

\paragraph{Next heading.} Text is quite long, so this section will span
several lines. Here is more text for the paragraph. This is more text
than we need to fit on the next page.
\end{document}
"""
        project = dict(root='main.tex',active='main.tex',files={'main.tex':source})
        pages = render_project(project,source)['pages']
        self.assertEqual(len(pages),2)
        for page,word,body in ((0,'First',0),(0,'Here is some',1),(0,'Another',1),
                               (1,'Next heading',0),(1,'Text is quite',1)):
            targets = {(h[0],h[6]) for h in pages[page]['hits']}
            self.assertTrue((source.index(word),body) in targets,word)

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
