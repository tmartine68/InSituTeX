"""Exercise real copy-on-write XeTeX checkpoints against stock XeLaTeX."""
import unittest

from checkpoint import ENGINE, Session, citation_edit, prose_edit
from project import render_project


class Eligibility(unittest.TestCase):
    def test_page_breaks_use_only_literal_body_edges_in_both_revisions(self):
        for nl in (b'\n',b'\r\n',b'\r'):
            for gap in (b'', b' ', b'   ', b' \t'+nl+b' '):
                for br in (nl+nl,br'\\{}'+nl):
                    with self.subTest(gap=gap,br=br):
                        whole = b'Alpha'+gap+b'Beta.'
                        split = b'Alpha'+br+b'Beta.'
                        self.assertTrue(prose_edit(whole,split,False))
                        self.assertTrue(prose_edit(split,whole,False))
        main = b'\\documentclass{article}\n\\begin{document}\nAlpha Beta.\n\\end{document}\n'
        self.assertTrue(prose_edit(main,main.replace(b'Alpha Beta',b'Alpha\n\nBeta'),True))
        self.assertTrue(prose_edit(b'Alpha. \n\t\n  Beta.',b'Alpha. Beta.',False))
        self.assertTrue(prose_edit(b'Alpha.\n\nBeta.',b'Alpha.\n\n\n\nBeta.',False))

    def test_non_page_breaks_still_require_a_stock_build(self):
        for gap in (b'\n',b'\n\n\n',b'\r\n\n',b'\n\nOther ', b'\\par ',
                    b'\\\\\n',b'\\\\[3pt]\n',b'\\\\{hidden}\n',b'% note\n\n'):
            with self.subTest(gap=gap):
                changed = b'Alpha'+gap+b'Beta'
                self.assertFalse(prose_edit(b'Alpha Beta',changed,False))
                self.assertFalse(prose_edit(changed,b'Alpha Beta',False))
        for text in (b'% Alpha Beta',b'$Alpha Beta$',rb'\section{Alpha Beta}',
                     rb'\texttt{Alpha Beta}',rb'\custom{Alpha Beta}',rb'\todo{Alpha Beta}',
                     rb'\begin{tabular}{l}Alpha Beta\end{tabular}',
                     rb'\begin{thebibliography}{9}\bibitem{x} Alpha Beta\end{thebibliography}',
                     rb'\unknown Alpha Beta',b'Alpha Beta and Alpha Beta'):
            changed = text.replace(b'Alpha Beta', b'Alpha\n\nBeta')
            with self.subTest(text=text):
                self.assertFalse(prose_edit(text,changed,False))
                self.assertFalse(prose_edit(changed,text,False))
        for before,after in ((b'Alpha',b'Alpha\n\n'),(b'Beta',b'\n\nBeta'),
                             (rb'Alpha \cite{a}',b'Alpha\n\n\\cite{a}')):
            self.assertFalse(prose_edit(before,after,False))
        self.assertFalse(prose_edit(b'Alpha Beta',b'Alpha\n\nBeta',True))

    def test_citation_splices(self):
        for old,new in [(b'Text.',rb'Text \cite{a,b}.'),
                        (b'New words.',rb'New \citet{a} words.'),
                        (rb'Ref.~\citenum{a}.',rb'Ref.~\citenum{other}.'),
                        (b'Text.',rb'Text~\cite{a}.'),
                        (rb'\citep*[see][p.~2]{a}',rb'\citep*[see][p.~2]{b,a}')]:
            self.assertTrue(citation_edit(old,new,False))
            self.assertTrue(citation_edit(new,old,False))
        for old,new in [(rb'% \cite{a}',rb'% \cite{b}'),
                        (rb'\cite{a}',rb'\cite{\macro}'),
                        (rb'\cite{a}',rb'\citep{b}'),
                        (rb'\citenum{a}',rb'\cite{b}'),
                        (rb'\citenum{a}',rb'\citenum{\macro}'),
                        (rb'\cite{a} \cite{a}',rb'\cite{b} \cite{b}'),
                        (b'Text.',rb'Text \cite[\input{more}]{a}.'),
                        (rb'\custom{\cite{a}}',rb'\custom{\cite{b}}')]:
            self.assertFalse(citation_edit(old,new,False))

    def test_no_structural_changes(self):
        for old,new in [(b'Text', b'Test'),(b'Text', b'New Text')]:
            self.assertTrue(prose_edit(old,new,False))
        for old,new in [(b'$a$',b'$b$'),(b'Text',b'Text\\par'),
                        (b'\\ref{label}',b'\\ref{new}'),(b'% comment',b'% comments')]:
            self.assertFalse(prose_edit(old,new,False))


@unittest.skipUnless(ENGINE.is_file(),'run experiments/incremental/checkpoint-build.sh first')
class ProjectCheckpoints(unittest.TestCase):
    def setUp(self):
        self.session = Session()
        self.addCleanup(self.session.close)
        self.files = {
            'main.tex':r"""\documentclass{article}
\begin{document}
Opening text. See page \pageref{last}.
\input{one}
\input{two}
\end{document}
""",
            'one.tex':'\\newpage\nEarly sentence.\n'*3,
            'two.tex':'\\newpage\nRepeated text.\n'*3+
                      '\\newpage\nLate words and $x+1$.\n\\label{last}\n'
        }

    def render(self,name='main.tex',fresh=False):
        project = dict(root='main.tex',active=name,files=self.files)
        return render_project(project,self.files[name],session=None if fresh else self.session)

    def compare(self,name,old,new,expected):
        self.files[name] = self.files[name].replace(old,new,1)
        result = self.render(name)
        self.assertEqual(result['checkpoint'] is not None,expected)
        fresh = self.render(name,True)
        self.assertEqual(len(result['pages']),len(fresh['pages']))
        for got,want in zip(result['pages'],fresh['pages']):
            for key in ('pixels','mapping'):
                self.assertEqual(got[key],want[key])
        return result['checkpoint']

    def test_forward_and_backward_resume(self):
        self.render()
        self.assertTrue(self.session.tmp)
        late = self.compare('two.tex','Late','Later',True)
        self.assertGreaterEqual(late['prefix'],4)
        early = self.compare('one.tex','Early','Early new',True)
        self.assertLess(early['prefix'],late['prefix'])
        self.compare('main.tex','Opening','Changed',True)
        self.compare('two.tex','Later','Late',True)
        self.compare('two.tex','Late','Long text. '*900,False)
        self.compare('main.tex','article','report',False)

    def test_nested_paragraph_and_forced_breaks_match_stock(self):
        child = 'chapters/late.tex'
        self.files['main.tex'] = self.files['main.tex'].replace('{two}', '{chapters/late}')
        self.files[child] = '% 🧪\r\n'+self.files.pop('two.tex').replace('\n','\r\n')
        self.render(child)
        for br in ('\r\n\r\n','\\\\{}\r\n'):
            split = 'Late'+br+'words'
            for old,new in [('Late words',split),(split,'Late words')]:
                stats = self.compare(child,old,new,True)
                self.assertGreater(stats['prefix'],0)
                self.assertEqual(stats['passes'],1)

    def test_lost_engine_recovers(self):
        self.render()
        self.assertTrue(self.session.tmp)
        self.session.chains[0].close()
        self.compare('two.tex','Late','More',False)
