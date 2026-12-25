"""Project style definitions must expose editable text in included files."""
import unittest

from checkpoint import ENGINE, Session, single_edit
from equations import units
from project import render_project
from prose import TextRun, tagged_files


STYLE = (r'\newenvironment{PageTeXBodytext}{\par\vspace{12pt}\sffamily'
         r'\fontsize{12.5pt}{15pt}\selectfont\raggedleft}{\par\vspace{8pt}}% Body text')
MAIN = r"""\documentclass{article}
""" + STYLE + r"""
\begin{document}
\begin{PageTeXBodytext}
Main text.
\end{PageTeXBodytext}
\input{chapter}
\begin{thebibliography}{9}
\bibitem{one} First book.
\bibitem{two} Second book.
\end{thebibliography}
\end{document}
"""
CHILD = r"""% 🧪
\begin{PageTeXBodytext}
Chapter prose with \(x\) and \cite{one}.
\end{PageTeXBodytext}
Following text.
""".replace('\n','\r\n')


class ProjectStyles(unittest.TestCase):
    def test_only_generated_preamble_definitions(self):
        files = {'main.tex':MAIN.encode(),'chapter.tex':CHILD.encode()}
        _,records = tagged_files('main.tex',files)
        runs = [run.text for run in records.values() if isinstance(run,TextRun) and run.body]
        for text in ['Main text.','Chapter prose with','Following text.']:
            self.assertIn(text,runs)
        for revised in (MAIN.replace(STYLE,''), MAIN.replace(STYLE,'% '+STYLE),
                        MAIN.replace('Body text','Other'), MAIN.replace('15pt','18pt'),
                        MAIN.replace(r'\raggedleft',r'\custom'),
                        MAIN.replace(STYLE+'\n'+r'\begin{document}',r'\begin{document}'+'\n'+STYLE)):
            raw = {**files,'main.tex':revised.encode()}
            _,records = tagged_files('main.tex',raw)
            self.assertNotIn('Chapter prose with',[r.text for r in records.values() if isinstance(r,TextRun)])
            edited = {**raw,'chapter.tex':CHILD.replace('prose','text').encode()}
            self.assertIsNone(single_edit('main.tex',raw,edited))

    @unittest.skipUnless(ENGINE.is_file(),'build the checkpoint engine for this test')
    def test_edit_styled_prose_and_citation(self):
        project = dict(root='main.tex',active='chapter.tex',
                       files={'main.tex':MAIN,'chapter.tex':CHILD})
        session = Session()
        self.addCleanup(session.close)
        page = render_project(project,CHILD,session=session)['pages'][0]
        hits = {(h[5],h[0]) for h in page['hits'] if h[6]}
        self.assertIn(('main.tex',MAIN.index('Main')),hits)
        for word in ('Chapter','Following'):
            self.assertIn(('chapter.tex',units(CHILD[:CHILD.index(word)])),hits)
        for key in ('citations','equations'):
            self.assertEqual({b[6] for b in page[key]},{'chapter.tex'})
        revised = CHILD.replace('Chapter','Later')
        for text in (revised,revised.replace('{one}','{two}')):
            result = render_project(project,text,session=session)
            self.assertIsNotNone(result['checkpoint'])
            self.assertEqual(result['pages'],render_project(project,text)['pages'])
