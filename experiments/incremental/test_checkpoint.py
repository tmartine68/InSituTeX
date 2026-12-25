"""Exercise real copy-on-write XeTeX checkpoints against stock XeLaTeX."""
import unittest

from checkpoint import ENGINE, Session, citation_edit, prose_edit
from project import render_project


class Eligibility(unittest.TestCase):
    def test_citation_splices(self):
        for old,new in [(b'Text.',rb'Text \cite{a,b}.'),
                        (b'New words.',rb'New \citet{a} words.'),
                        (b'Text.',rb'Text~\cite{a}.'),
                        (rb'\citep*[see][p.~2]{a}',rb'\citep*[see][p.~2]{b,a}')]:
            self.assertTrue(citation_edit(old,new,False))
            self.assertTrue(citation_edit(new,old,False))
        for old,new in [(rb'% \cite{a}',rb'% \cite{b}'),
                        (rb'\cite{a}',rb'\cite{\macro}'),
                        (rb'\cite{a}',rb'\citep{b}'),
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

    def test_lost_engine_recovers(self):
        self.render()
        self.assertTrue(self.session.tmp)
        self.session.chains[0].close()
        self.compare('two.tex','Late','More',False)
