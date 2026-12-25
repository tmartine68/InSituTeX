"""Real XeLaTeX and BibTeX, including checkpoint invalidation."""
from io import BytesIO
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import pymupdf

from checkpoint import ENGINE, Session
from project import archive, render_project, unpack

MAIN = r"""\documentclass{article}
\begin{document}
Opening sentence.
\input{chapter}
\bibliographystyle{plain}
\bibliography{refs,more}
\end{document}
"""
CHAPTER = r"""The first result \cite{test}.
"""
REFS = r"""@article{test, author={Curie, Marie}, title={First result},
 journal={Research}, year={1903}}
"""
MORE = r"""@book{other, author={Bell, Jane}, title={Second result},
 publisher={House}, year={2021}}
"""


class Bibliography(unittest.TestCase):
    def setUp(self):
        self.project = dict(root='paper.tex',active='paper.tex',
                            files={'paper.tex':MAIN,'chapter.tex':CHAPTER,
                                   'refs.bib':REFS,'more.bib':MORE})
        self.files = self.project['files']

    def pdf_text(self):
        with pymupdf.open(stream=render_project(self.project,self.files['paper.tex'],pdf=True),
                          filetype='pdf') as pdf:
            return ' '.join(' '.join(page.get_text() for page in pdf).split())

    def test_citations_and_archive(self):
        text = self.pdf_text()
        self.assertIn('result [1]',text)
        self.assertIn('1903',text)
        self.assertNotIn('2021',text)
        self.files['chapter.tex'] += r'\nocite{*}'
        self.assertIn('2021',self.pdf_text())
        _,raw = unpack(self.project,MAIN)
        with ZipFile(BytesIO(archive(raw))) as z:
            self.assertEqual({k:z.read(k).decode() for k in z.namelist()},self.files)

    def test_include_local_style_and_natbib(self):
        self.files['paper.tex'] = (MAIN.replace(r'\begin{document}',r'\usepackage{natbib}\begin{document}')
                                      .replace('input{chapter}','include{chapter}')
                                      .replace('{plain}','{journal}'))
        self.files['journal.bst'] = Path(subprocess.check_output(
            ['kpsewhich','plainnat.bst'],text=True).strip()).read_text()
        self.files['chapter.tex'] = r'A result \citep{test} and \citet{other}.'
        text = self.pdf_text()
        self.assertIn('Curie',text)
        self.assertIn('Bell',text)
        self.assertNotIn('?',text)

    def test_wrapped_citation_and_ambiguous_expansion(self):
        main = MAIN.replace(r'\begin{document}', r"""\usepackage[colorlinks]{hyperref}
\setlength{\textwidth}{150pt}
\begin{document}""").replace(r'\input{chapter}', r"""\input{chapter}
\input{chapter}
\par First \cite[an example with a long note that spans multiple lines]{test,other}.
Again \cite{test}.""")
        pages = render_project(self.project,main)['pages']
        citations = [box for p in pages for box in p['citations']]
        # The same chapter command was expanded twice. Neither copy is safe.
        self.assertEqual({b[6] for b in citations},{'paper.tex'})
        self.assertEqual({b[0] for b in citations},{main.index(r'\cite'),main.rindex(r'\cite')})
        wrapped = [b for b in citations if b[0]==main.index(r'\cite')]
        self.assertGreater(len({b[2] for b in wrapped}),1)
        for a,x,y,right,bottom,end,name in wrapped:
            self.assertTrue(right>x and bottom>y)
            self.assertTrue(main[a:end].endswith('{test,other}'))
        # A source-only shift still invalidates cached click targets.
        self.project['previous'] = [dict(pixels=p['pixels'],mapping=p['mapping']) for p in pages]
        shifted = render_project(self.project,'% 😀\r\n'+main)['pages']
        self.assertTrue(all('image' not in p for p in shifted))
        self.assertEqual([b[0] for p in shifted for b in p.get('citations',[])],
                         [b[0]+6 for b in citations])

    def test_diagnostics(self):
        self.files['chapter.tex'] = CHAPTER.replace('test','absent')
        result = render_project(self.project,MAIN)
        self.assertIn('absent',' '.join(result['warnings']))
        self.files['chapter.tex'] = CHAPTER
        self.files['refs.bib'] += REFS
        with self.assertRaisesRegex(ValueError,'BibTeX failed'):
            render_project(self.project,MAIN)
        del self.files['refs.bib']
        with self.assertRaisesRegex(ValueError,'refs.bib'):
            render_project(self.project,MAIN)

    def test_empty_library_and_manual_bibliography(self):
        self.files['chapter.tex'] = 'No citations yet.'
        with patch('bibliography.subprocess.run',wraps=subprocess.run) as run:
            self.assertNotIn('1903',self.pdf_text())
            self.files['paper.tex'] = MAIN[:MAIN.index(r'\bibliographystyle')]+r"""
\begin{thebibliography}{1}
\bibitem{test} Example.
\end{thebibliography}
\end{document}
"""
            self.files['chapter.tex'] = CHAPTER
            self.assertIn('result [1]',self.pdf_text())
            self.assertTrue(all(c.args[0][0]!='bibtex' for c in run.call_args_list))

    @unittest.skipUnless(ENGINE.is_file(),'build the checkpoint engine for this test')
    def test_edit_and_resume(self):
        session = Session()
        self.addCleanup(session.close)
        initial = render_project(self.project,MAIN,session=session)
        self.assertTrue(session.tmp)
        edited = MAIN.replace('Opening','Revised opening')
        with patch('bibliography.prepare',side_effect=AssertionError('unneeded full build')):
            warm = render_project(self.project,edited,session=session)
        self.assertTrue(warm['checkpoint'])
        self.assertEqual(warm['pages'],render_project(self.project,edited)['pages'])
        self.files['paper.tex'] = edited
        self.project['active'] = 'refs.bib'
        changed = REFS.replace('1903','1911')
        result = render_project(self.project,changed,session=session)
        self.assertIsNone(result['checkpoint'])
        self.assertNotEqual(warm['pages'][0]['pixels'],result['pages'][0]['pixels'])
        self.files['refs.bib'] = changed
        self.project['active'] = 'chapter.tex'
        chapter = CHAPTER.replace('test','other')
        updated = render_project(self.project,chapter,session=session)
        self.assertEqual(updated['checkpoint']['passes'],3)
        self.assertEqual(updated['pages'],render_project(self.project,chapter)['pages'])

    @unittest.skipUnless(ENGINE.is_file(),'build the checkpoint engine for this test')
    def test_sorted_bibliography_renumbers_prior_page(self):
        session = Session()
        self.addCleanup(session.close)
        self.files['paper.tex'] = MAIN.replace('Opening sentence.',r'Opening \cite{test}.')
        self.project['active'] = 'chapter.tex'
        intro = '\\newpage\nIntervening words.\n'*4
        def render(text):
            return render_project(self.project,intro+text,session=session)
        original = render(CHAPTER)
        revised = CHAPTER.replace('{test}','{test,other}')
        with patch('project.stock',side_effect=AssertionError('unexpected stock compile')):
            changed = render(revised)
            # "Bell" sorts before "Curie" even though added at the end.
            self.assertEqual(changed['checkpoint']['passes'],3)
            self.assertNotEqual(original['pages'][0]['pixels'],changed['pages'][0]['pixels'])
            again = render(revised)
            self.assertEqual(again['checkpoint']['passes'],0)
            self.assertEqual(again['pages'],changed['pages'])
            same_bbl = render(revised.replace('{test,other}','{other}'))
            self.assertEqual(same_bbl['checkpoint']['passes'],1)
            self.assertGreater(same_bbl['checkpoint']['prefix'],0)
            self.assertEqual(render(CHAPTER)['pages'],original['pages'])
        self.assertEqual(changed['pages'],render_project(self.project,intro+revised)['pages'])

    @unittest.skipUnless(ENGINE.is_file(),'build the checkpoint engine for this test')
    def test_canceled_picker_then_another_file(self):
        session = Session()
        self.addCleanup(session.close)
        self.project['active'] = 'chapter.tex'
        render_project(self.project,CHAPTER,session=session)
        # Two successive choices in an open picker. Neither is committed.
        for keys in ('test,other','other'):
            draft = CHAPTER.replace('{test}','{'+keys+'}')
            result = render_project(self.project,draft,session=session)
            self.assertTrue(result['checkpoint'])
        self.project['active'] = 'paper.tex'
        changed = MAIN.replace('Opening','Revised')
        with patch('project.stock',side_effect=AssertionError('unnecessary restart after Cancel')):
            result = render_project(self.project,changed,session=session)
        self.assertEqual(result['pages'],render_project(self.project,changed)['pages'])
        self.assertIsNone(session.before_picker)

    @unittest.skipUnless(ENGINE.is_file(),'build the checkpoint engine for this test')
    def test_last_entry_and_reinsertion(self):
        session = Session()
        self.addCleanup(session.close)
        self.project['active'] = 'chapter.tex'
        initial = render_project(self.project,CHAPTER,session=session)
        empty = CHAPTER.replace(r' \cite{test}','')
        removed = render_project(self.project,empty,session=session)
        self.assertEqual(removed['checkpoint']['passes'],3)
        self.assertNotIn('paper.bbl',session.seed)
        self.assertEqual(removed['pages'],render_project(self.project,empty)['pages'])
        restored = render_project(self.project,CHAPTER,session=session)
        self.assertEqual(restored['checkpoint']['passes'],3)
        self.assertEqual(restored['pages'],initial['pages'])
        missing = render_project(self.project,CHAPTER.replace('test','missing'),session=session)
        self.assertIsNone(missing['checkpoint'])
        self.assertIn('missing',' '.join(missing['warnings']))

    @unittest.skipUnless(ENGINE.is_file(),'build the checkpoint engine for this test')
    def test_manual_list_and_following_prose(self):
        session = Session()
        self.addCleanup(session.close)
        self.files['paper.tex'] = MAIN[:MAIN.index(r'\bibliographystyle')]+r"""
\begin{thebibliography}{2}
\bibitem{test} Example.
\bibitem{other} Second example.
\end{thebibliography}
\end{document}
"""
        self.project['active'] = 'chapter.tex'
        intro = '\\newpage\nEvidence.\n'*5
        start = intro+CHAPTER
        render_project(self.project,start,session=session)
        added = start.replace('{test}','{test,other}')
        for source in (added,added.replace('first','second'),added,start):
            with patch('project.stock',side_effect=AssertionError('unexpected stock compile')):
                result = render_project(self.project,source,session=session)
            self.assertGreater(result['checkpoint']['prefix'],0)
            self.assertEqual(result['checkpoint']['passes'],1)
            self.assertEqual(result['pages'],render_project(self.project,source)['pages'])
        missing = render_project(self.project,start.replace('test','missing'),session=session)
        self.assertIsNone(missing['checkpoint'])
        self.assertTrue(missing['warnings'])
