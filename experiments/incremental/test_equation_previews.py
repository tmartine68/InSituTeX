"""Exercise real reference glyphs, equation crops and checkpoint changes."""
import shutil
import subprocess
import unittest

from checkpoint import ENGINE, Session
from equations import units
from project import render_project


def render(source, session=None, **files):
    project = dict(root='main.tex',active='main.tex',files={'main.tex':source,**files})
    return render_project(project,source,session=session)


class EquationPreviews(unittest.TestCase):
    def test_cross_file_ams_rows_with_and_without_hyperref(self):
        source = r"""\documentclass{article}
\usepackage{amsmath}
\begin{document}
\section{Introduction}\label{eq:section}
\input{sections/text}
\newpage
\input{sections/math}
\end{document}"""
        prose = "% 🧪\r\n"+r"""See (\ref{energy}), \eqref{a} and \eqref{b}.
Section~\ref{eq:section} and page~\pageref{energy}. % \ref{energy}
"""
        math = "% 🧪\r\n"+r"""\begin{equation} % \label{energy}
E=mc^2\label{energy}
\end{equation}
\begin{align}
a&=b+c\label{a}\\
d&=e+f\label{b}
\end{align}
"""
        for package in ('', '\\usepackage{hyperref}\n'):
            with self.subTest(package=package):
                main = source.replace(r'\begin{document}',package+r'\begin{document}')
                pages = render(main,**{'sections/text.tex':prose,'sections/math.tex':math})['pages']
                energy,a,b = pages[0]['references']
                for row,command,key in ((energy,'ref','energy'),(a,'eqref','a'),(b,'eqref','b')):
                    token = '\\'+command+'{'+key+'}'
                    offset = units(prose[:prose.index(token)])
                    self.assertEqual((row[0],*row[5:8]),(offset,offset+len(token),'sections/text.tex',key))
                    crop, = row[8]
                    self.assertEqual(crop[0],1)
                    self.assertGreater(crop[3]-crop[1],30)
                # The two rows belong to a single editable display, but
                # hovering should reveal only the row with the given label.
                self.assertLess(energy[8][0][4],a[8][0][2])
                for row,letter in ((a,'a'),(b,'d')):
                    line = next(l for l in pages[1]['search'] if l[0].startswith(letter))
                    center = (line[1]+line[2])/2
                    for other in (a,b):
                        box = other[8][0]
                        self.assertEqual(box[2]<center<box[4],row is other)
                # Literal parentheses around \ref are still editable.
                hits = {h[0]:h for h in pages[0]['hits'] if h[5]=='sections/text.tex'}
                self.assertAlmostEqual(energy[1],hits[energy[0]-1][3],delta=.05)
                self.assertAlmostEqual(energy[3],hits[energy[5]][1],delta=.05)

    def test_ambiguous_and_unresolved_labels_are_not_links(self):
        source = r"""\documentclass{article}
\begin{document}
Some prose. See \ref{duplicate}, \ref{missing}, \ref{right}.
\begin{equation}
u=v\label{duplicate}
\end{equation}
\begin{equation}
p=q\label{right}
\end{equation}
\section{Section}\label{duplicate}
\end{document}"""
        page, = render(source)['pages']
        link, = page['references']
        self.assertEqual(link[7],'right')
        self.assertTrue(any(h[0]==source.index('Some prose') for h in page['hits']))

    def test_single_key_cleveref_and_autoref_leave_tokens_uneditable(self):
        if not shutil.which('kpsewhich') or subprocess.run(
                ['kpsewhich','cleveref.sty'],stdout=subprocess.DEVNULL).returncode:
            self.skipTest('requires cleveref')
        source = r"""\documentclass{article}
\usepackage{amsmath,hyperref,cleveref}
\begin{document}
See \autoref{x}, \cref{x}, \Cref{x}, \ref*{x}, and \cref{x,y}.
\begin{equation} x=1\label{x}\end{equation}
\begin{equation} y=2\label{y}\end{equation}
\end{document}"""
        page, = render(source)['pages']
        hits = {h[0] for h in page['hits']}
        commands = set()
        for row in page['references']:
            start,end = row[0],row[5]
            self.assertTrue(hits.isdisjoint(range(start,end)))
            commands.add(source[start:end])
        self.assertEqual(commands,{r'\autoref{x}',r'\cref{x}',r'\Cref{x}',r'\ref*{x}'})

    @unittest.skipUnless(ENGINE.is_file(),'requires the checkpoint engine')
    def test_prose_edit_moves_the_origin_and_matches_a_fresh_render(self):
        source = r"""\documentclass{article}
\begin{document}
A plain paragraph refers to (\ref{eq:mass}). More text.
\newpage
Before the formula.
\begin{equation}
E=mc^2\label{eq:mass}
\end{equation}
\end{document}"""
        session = Session()
        self.addCleanup(session.close)
        before = render(source,session)['pages'][0]['references'][0]
        source = source.replace('paragraph','sentence')
        updated = render(source,session)
        self.assertIsNotNone(updated['checkpoint'])
        after = updated['pages'][0]['references'][0]
        self.assertNotEqual(before[1],after[1])
        self.assertEqual(before[8],after[8])
        self.assertEqual([p['mapping'] for p in updated['pages']],
                         [p['mapping'] for p in render(source)['pages']])
        # Only the second page changes pixels. Its new equation location
        # must still invalidate the map of the reference on the first page.
        previous = [{k:p[k] for k in ('pixels','mapping')} for p in updated['pages']]
        longer = source.replace('Before the formula.', 'Before the formula. '*8)
        project = dict(root='main.tex',active='main.tex',files={'main.tex':longer},previous=previous)
        moved = render_project(project,longer,session=session)['pages'][0]
        self.assertNotIn('image',moved)
        self.assertNotEqual(after[8],moved['references'][0][8])
