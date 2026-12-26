"""Read-only Find geometry must follow the printed document across renders."""
from unicodedata import normalize
import unittest

from project import render_project, search_line


class FindLines(unittest.TestCase):
    def test_edge_pairs_follow_code_points_and_ligatures(self):
        self.assertIsNone(search_line([]))
        row = search_line([('🧪',1,2,5,12),('ﬀ',5,3,11.12,13),('i',11.12,3,11.12,13)])
        self.assertEqual(row,['🧪ﬀi',2,13,[1,5,5,11.1,5,11.1]])

    def test_printed_text_includes_nested_prose_and_bibtex_output(self):
        main = r"""\documentclass{article}
\begin{document}
\input{parts/body}
\newpage
\bibliographystyle{plain}
\bibliography{refs}
\end{document}
"""
        chapter = r'The office paid \$5 \textbf{yesterday}. See the \emph{rare} study \cite{one}.'
        refs = '@article{one,author={Marin, Elena},title={Methods},journal={Results},year={2001}}'
        project = dict(root='main.tex',active='parts/body.tex',
                       files={'main.tex':main,'parts/body.tex':chapter,'refs.bib':refs})
        body,bib = render_project(project,chapter)['pages']
        for page in (body,bib):
            for text,top,bottom,edges in page['search']:
                self.assertLess(top,bottom)
                self.assertEqual(len(edges),2*len(text))
                self.assertTrue(all(a<=b for a,b in zip(edges[::2],edges[1::2])))
        printed = normalize('NFKC',' '.join(row[0] for row in body['search']))
        self.assertIn('The office paid $5 yesterday. See the rare study [1].',printed)
        self.assertIn('Elena Marin',' '.join(row[0] for row in bib['search']))
        self.assertTrue(body['hits'])
        self.assertFalse(bib['hits'])

    def test_changed_generated_text_invalidates_only_its_page(self):
        source = r"""\documentclass{article}
\newcommand{\generated}{\texttt{AAAA}}
\begin{document}
First page.
\newpage
\generated
\end{document}
"""
        project = dict(root='main.tex',active='main.tex',files={'main.tex':source})
        pages = render_project(project,source)['pages']
        project['previous'] = [dict(pixels=p['pixels'],mapping=p['mapping']) for p in pages]
        same,changed = render_project(project,source.replace('AAAA','BBBB'))['pages']
        self.assertNotIn('search',same)
        self.assertNotIn('hits',same)
        self.assertNotEqual(changed['mapping'],pages[1]['mapping'])
        self.assertEqual(changed['hits'],pages[1]['hits'])
        self.assertEqual(changed['search'][0][1:],pages[1]['search'][0][1:])
        self.assertEqual(changed['search'][0][0],'BBBB')
