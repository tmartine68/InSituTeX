import unittest
from unittest.mock import patch

import prose
from cells import Cell, scan_cells
from checkpoint import ENGINE, Session, single_edit
from equations import units
from project import render_project


def contents(source,main=False):
    return [(c.table,c.row,c.column,source[c.start:c.end])
            for c in scan_cells(source,main)]


class CellRanges(unittest.TestCase):
    def test_booktabs_paragraphs_and_exact_splice(self):
        source = r"""% 🧪
\begin{table*}[ht]
\caption{Heading}\label{tab:first}
\begin{tabular}[c]{@{}p{.327\linewidth}@{\hspace{.034\linewidth}}p{.635\linewidth}@{}}
\toprule[1pt]
 \textbf{Quantity} & \textbf{Value} \\
\midrule
 A \& B & % & ignore \\ \end{tabular}
   $x=\frac{1}{2}$   % } preserve
   \\[3pt]
 \addlinespace[.5em]
 95\% & Two lines
  with \ref{eq:x}.\\
\bottomrule
\end{tabular}
\end{table*}""".replace('\n','\r\n')
        self.assertEqual(contents(source),[
            (1,1,1,r'\textbf{Quantity}'),(1,1,2,r'\textbf{Value}'),
            (1,2,1,r'A \& B'),(1,2,2,r'$x=\frac{1}{2}$'),
            (1,3,1,r'95\%'),(1,3,2,'Two lines\r\n  with '+r'\ref{eq:x}.')])
        cell = list(scan_cells(source,False))[3]
        self.assertEqual(source[:cell.start]+'½'+source[cell.end:],
                         source.replace(r'$x=\frac{1}{2}$','½'))

    def test_rules_breaks_and_last_row(self):
        source = r"""\begin{document}
\begin{tabular*}{\linewidth}[b]{@{\extracolsep{\fill}}ll}
\hline\hline A&B\\*[1ex]\cline{1-2}
 2 & 2 \tabularnewline[2pt]
 \cmidrule[1pt](l{.3em}r){1-1}\cmidrule(lr){2-2}
 \emph{A} & \(1+1\) \tabularnewline
 \specialrule{.5pt}{2pt}{1pt}
 3 & 4
\end{tabular*}
\begin{center}\begin{tabular}{c}3\end{tabular}\end{center}
\end{document}"""
        self.assertEqual(contents(source,True),[
            (1,1,1,'A'),(1,1,2,'B'),(1,2,1,'2'),(1,2,2,'2'),
            (1,3,1,r'\emph{A}'),(1,3,2,r'\(1+1\)'),
            (1,4,1,'3'),(1,4,2,'4'),(2,1,1,'3')])

    def test_repeated_and_empty_cells(self):
        source = r'\begin{tabular}{ccc} & x &  \\ x && x \\ x&x&\end{tabular}'
        cells = list(scan_cells(source,False))
        self.assertEqual([(c.row,c.column,source[c.start:c.end]) for c in cells],
                         [(1,1,''),(1,2,'x'),(1,3,''),(2,1,'x'),(2,2,''),
                          (2,3,'x'),(3,1,'x'),(3,2,'x'),(3,3,'')])
        self.assertEqual(cells[0],Cell(source.index('&'),source.index('&'),1,1,1))
        self.assertEqual(len({c.start for c in cells}),9)
        self.assertEqual(cells[-1].end,source.index(r'\end'))

    def test_multicolumn_and_balanced_arguments(self):
        source = r"""\begin{tabular}{lcr}
 \multicolumn{2}{@{}p{3cm}}{  \textbf{A \& B} % saved
 } & 1 \\
 C & \multicolumn{2}{c}{\shortstack{two\\lines}}\\
\end{tabular}"""
        self.assertEqual(contents(source),[
            (1,1,1,r'\textbf{A \& B}'),(1,1,3,'1'),
            (1,2,1,'C'),(1,2,2,r'\shortstack{two\\lines}')])

    def test_keep_comments_and_recover_after_unsupported_table(self):
        source = r"""\begin{tabular}{c}\Rows{data}\end{tabular}
\begin{tabular}{cc}
\multicolumn{2}{c}{ % start
   First % inner & \\
   second % end
} % outer & \\
\\
\multicolumn{2}{c}{}\\
& % last
\end{tabular}"""
        self.assertEqual(contents(source),[
            (2,1,1,'First % inner & \\\\\n   second'),(2,2,1,''),
            (2,3,1,''),(2,3,2,'')])

    def test_skip_comments_examples_definitions_and_preamble(self):
        fake = r'\begin{tabular}{c}fake\end{tabular}'
        source = (fake+'\n% '+r'\begin{document}'+'\n'+fake+'\n'+
                  r'\begin{document}'+'\n% '+fake+'\n'+
                  r'\def\example{'+fake+'}\n'+r'\verb|'+fake+'|\n'+
                  r'\begin{verbatim}'+'\n{'+fake+'\n'+r'\end{verbatim}'+
                  r'\newcommand{\fake}[1]['+fake+']{#1}'+
                  r'\iffalse\iftrue '+fake+r'\fi\fi'+
                  r'\unknown{'+fake+'}'+r'\begin{example}'+fake+r'\end{example}'+
                  r'\begin{tabular}{c}real\end{tabular}\end{document}'+fake)
        self.assertEqual(contents(source,True),[(1,1,1,'real')])

    def test_reject_ambiguous_table_without_partial_results(self):
        for body in (r'\begin{tabular}{c}nested\end{tabular}',r'\input{rows}',
                     r'\multicolumn{\count}{c}{text}',r'\multicolumn{2}{c}{text} tail',
                     r'\iffalse skip & cell\fi',r'\def\row{X & Y \\}\row',
                     r'\noalign{\vskip1pt}',r'\multirow{2}{*}{x}',r'\span x',
                     r'\AArows{data}',r'\AA & \textsuperscript{\input{rows}}',
                     r'\customRows',r'\customRows{data}',r'\hline X \hline',
                     r'\textbf{unclosed',r'x \\[2pt',r'\X',r'$x & y$',
                     r'\multicolumn{2}{c}{\computed}'):
            with self.subTest(body=body):
                source = r'\begin{tabular}{lc}A&B\\'+body+r'\end{tabular}'
                self.assertEqual(contents(source),[])
        for source in (r'\begin{tabular}{c}x',r'\begin{tabular}{c}x\end{table}',
                       r'\begin{tabular}\columns x\end{tabular}'):
            with self.subTest(source=source):
                self.assertEqual(contents(source),[])


class CellRendering(unittest.TestCase):
    def test_blank_widths_follow_the_typeset_columns_and_spans(self):
        source = r"""\documentclass{article}
\usepackage{booktabs}
\begin{document}
\begin{tabular}{lcrp{3cm}}
\toprule
 & & & Last\\
\midrule
Left entry & Middle entry & Right entry & \\
\multicolumn{3}{c}{} & End\\
\bottomrule
\end{tabular}
\end{document}"""
        project = dict(root='main.tex',active='main.tex',files={'main.tex':source})
        page, = render_project(project,source)['pages']
        boxes = {tuple(b[8:]):b for b in page['cells']}
        self.assertEqual(len(boxes),10)
        for col in (1,2,3):
            empty,ink = boxes[1,col],boxes[2,col]
            self.assertEqual(empty[0],empty[5])
            self.assertAlmostEqual(empty[1],ink[1],delta=1)
            self.assertAlmostEqual(empty[3],ink[3],delta=1)
            self.assertLess(empty[3],boxes[1,col+1][1])
        self.assertAlmostEqual(boxes[2,4][3]-boxes[2,4][1],3*72/2.54,delta=1)
        self.assertAlmostEqual(boxes[3,1][1],boxes[2,1][1],delta=1)
        self.assertAlmostEqual(boxes[3,1][3],boxes[2,3][3],delta=1)

    def test_blank_requires_verified_row_when_another_glyph_moves(self):
        main = r"""\documentclass{article}
\begin{document}
\input{table}

Zebra.
\end{document}"""
        name = 'table.tex'
        child = '% 🧪'+'\r\n'+r"""\begin{tabular}[t]{lc}
 % Preserve this comment
 & Header\\
Long sample name & Value\\
\end{tabular}
\begin{tabular}[t]{c}Peer\\\end{tabular}"""
        project = dict(root='main.tex',active=name,files={'main.tex':main,name:child})
        same = prose.same_glyph
        def cells_with_mismatch(code):
            with patch.object(prose,'same_glyph',lambda g,h:g[1]!=ord(code) and same(g,h)):
                page, = render_project(project,child)['pages']
            return {tuple(b[8:]):b for b in page['cells'] if b[7]==1}
        cells = cells_with_mismatch('Z')
        pos = units(child[:child.index('&')])
        corner = cells[1,1]
        self.assertEqual((corner[0],*corner[5:]),(pos,pos,name,1,1,1))
        self.assertLess(corner[3],cells[1,2][1])
        self.assertLess(corner[4],cells[2,1][2])
        # Neither a partial match nor the other table on the same line can
        # verify this row when its only occupied cell has moved.
        self.assertNotIn((1,1),cells_with_mismatch('H'))
        project['files']['main.tex'] = main.replace(r'\input{table}',r'\input{table}\newpage\input{table}')
        self.assertFalse(any(p['cells'] for p in render_project(project,child)['pages']))

    def test_empty_markers_require_adjacent_forward_endpoints_on_one_line(self):
        records = {1:prose.MarkedRange('cells','data.tex',8,8,cell=(1,1,1))}
        for seq,end in [(3,(40,5)),(2,(40,6)),(2,(9,5))]:
            blanks = {}
            prose.marked_spans([(1,1,seq,(10,5),end)],records,blanks,{})
            self.assertFalse(blanks)

    def test_no_blank_target_over_displaced_ink(self):
        runs = {2:[(0,'X',(85,25,95,35))]}
        pairs = [(2,4,6,(85,32),(95,32))]
        ink = [(None,None,None,None,None,(15,25,25,35))]
        pending = prose.map_blank_cells(0,{1:(10,32,80)},pairs,runs,{},False,ink)
        self.assertFalse(pending)
        self.assertNotIn(1,runs)

    @unittest.skipUnless(ENGINE.is_file(),'build the checkpoint engine for this test')
    def test_empty_cell_fill_and_clear_match_fresh_builds(self):
        main = r"""\documentclass{article}
\begin{document}
First page.\clearpage
\input{data}
\end{document}"""
        child = r'\begin{tabular}{lr} & Result\\ First sample & 2\\ \end{tabular}'
        name = 'data.tex'
        project = dict(root='main.tex',active=name,files={'main.tex':main,name:child})
        session = Session()
        self.addCleanup(session.close)
        first = render_project(project,child,session=session)
        filled = child.replace('&','Item&',1)
        after = render_project(project,filled,session=session)
        self.assertEqual(after['checkpoint']['passes'],1)
        self.assertEqual(after['pages'],render_project(project,filled)['pages'])
        restored = render_project(project,child,session=session)
        self.assertEqual(restored['checkpoint']['passes'],1)
        self.assertEqual(restored['pages'],first['pages'])

    def test_angstrom_and_superscript_cells_keep_exact_source_ranges(self):
        source = r"""\documentclass{article}
\begin{document}
% 🧪
\begin{tabular}{lr}
 Distance (\AA) & 1.25~\AA{} \\
 Data\textsuperscript{\textit{a}} & 3.4\textsuperscript{b} % keep note
 \\
\end{tabular}
\end{document}"""
        self.assertEqual(contents(source,True),[
            (1,1,1,r'Distance (\AA)'),(1,1,2,r'1.25~\AA{}'),
            (1,2,1,r'Data\textsuperscript{\textit{a}}'),(1,2,2,r'3.4\textsuperscript{b}')])
        project = dict(root='main.tex',active='main.tex',files={'main.tex':source})
        page = render_project(project,source)['pages'][0]
        self.assertCountEqual([(box[0],*box[5:]) for box in page['cells']],
            [(units(source[:c.start]),units(source[:c.end]),'main.tex',*c[2:])
             for c in scan_cells(source,True)])

    def test_targets_include_blank_math_spanning_and_wrapped_cells(self):
        source = r"""\documentclass{article}
\begin{document}
% 🧪
\begin{tabular}{p{2cm}cr}
\multicolumn{2}{c}{\textbf{Heading}} & \cite{key}\\
Text that wraps onto two lines & & 42\\
 & $\frac{x}{2}$ & 42\\
\end{tabular}
\begin{thebibliography}{9}\bibitem{key} Reference.\end{thebibliography}
\end{document}"""
        project = dict(root='main.tex',active='main.tex',files={'main.tex':source})
        page = render_project(project,source)['pages'][0]
        expected = {(units(source[:c.start]),units(source[:c.end]),'main.tex',*c[2:])
                    for c in scan_cells(source,True)}
        self.assertEqual(len(expected),8)
        self.assertCountEqual([(b[0],*b[5:]) for b in page['cells']],expected)
        boxes = {tuple(b[8:]):b[1:5] for b in page['cells']}
        self.assertGreater(boxes[2,1][3]-boxes[2,1][1],15)
        self.assertTrue(all(x<r and y<b for x,y,r,b in boxes.values()))
        self.assertTrue(page['citations'])
        self.assertTrue(page['hits'])

    def test_repeated_inputs_blocked_and_offset_only_change_replaces_map(self):
        source = r"""\documentclass{article}
\begin{document}
\input{part}\input{part}
\begin{tabular*}{\linewidth}{@{\extracolsep{\fill}}lr}
1 & 2\\
\end{tabular*}
\end{document}"""
        child = r'\begin{tabular}{cc}1 & 2\\\end{tabular}'
        project = dict(root='main.tex',active='main.tex',files={'main.tex':source,'part.tex':child})
        first = render_project(project,source)['pages'][0]
        self.assertEqual([b[6] for b in first['cells']],['main.tex']*2)
        project['previous'] = [dict(pixels=first['pixels'],mapping=first['mapping'])]
        prefix = '% 🧪\r\n'
        second = render_project(project,prefix+source)['pages'][0]
        self.assertNotIn('image',second)
        self.assertNotEqual(first['mapping'],second['mapping'])
        self.assertEqual([b[0] for b in second['cells']],[b[0]+units(prefix) for b in first['cells']])

    @unittest.skipUnless(ENGINE.is_file(),'build the checkpoint engine for this test')
    def test_numeric_checkpoint_and_exact_rebuild(self):
        main = r"""\documentclass{article}
\begin{document}
Before.\clearpage
\input{data}
\end{document}"""
        child = r'\begin{tabular}{cr}$x^2$ & 123\\ $y^2$ & 123\\\end{tabular}'
        revised = child.replace('123','45.6',1)
        key = lambda s: single_edit('main.tex',{'data.tex':child.encode()},{'data.tex':s.encode()})
        self.assertEqual(key(revised),'cell')
        self.assertEqual(key(child.replace('$x^2$','$x^3$')),'cell')
        for change in ('4 & 5',r'\textbf{4}',r'4\\5'):
            self.assertIsNone(key(child.replace('123',change,1)))
        session = Session()
        self.addCleanup(session.close)
        project = dict(root='main.tex',active='data.tex',files={'main.tex':main,'data.tex':child})
        initial = render_project(project,child,session=session)
        edit = render_project(project,revised,session=session)
        self.assertEqual(edit['checkpoint']['passes'],1)
        self.assertEqual(edit['pages'],render_project(project,revised)['pages'])
        self.assertEqual(initial['pages'],render_project(project,child,session=session)['pages'])
