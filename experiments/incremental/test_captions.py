import shutil
import subprocess
import unittest

from captions import caption_ranges, scan_captions
from checkpoint import ENGINE, Session, caption_edit, single_edit
from equations import units
from project import render_project


class CaptionRanges(unittest.TestCase):
    def test_checkpoint_scope(self):
        raw = rb'\begin{figure}\caption[Short]{Long $x$}\label{plot}\end{figure}'
        self.assertTrue(caption_edit(raw,raw.replace(b'Long',b'Wider view of'),False))
        for old,new in [(b'Short',b'Other'),(b'plot',b'change'),(b'Long',rb'\input{file}')]:
            self.assertFalse(caption_edit(raw,raw.replace(old,new),False))

    def test_multiline_short_and_long_arguments(self):
        body = (r'A \textbf{nested \emph{caption}} with $\frac{a}{b}$, '
                r'\{braces\}, 95\% and % } ignored'+'\r\n'+r'a \cite{key}.')
        prefix = ('% 😀\r\n'+r'\begin{document}\begin{figure*}[t]\centering'
                  r'\includegraphics[width=\linewidth]{example}'+'\r\n'
                  r'\caption % [fake]{ignored}'+'\r\n'+
                  r'[Short {title ]} % ]'+'\r\n'+r'with math $x^2$]  {')
        source = prefix+body+r'}\label{fig:one}\end{figure*}\end{document}'
        self.assertEqual(list(caption_ranges(source,True)),
                         [(prefix.index(r'\caption'),len(prefix),len(prefix+body))])

    def test_multiple_floats_and_identical_bodies(self):
        source = r"""\begin{figure}
\begin{center}\rule{10pt}{10pt}\caption{Same}\end{center}
\end{figure}
\begin{figure*}\begin{minipage}{.8\linewidth}
\caption*{Same}\end{minipage}\end{figure*}"""
        ranges = list(caption_ranges(source,False))
        self.assertEqual([(source[a:b],source[b:c]) for a,b,c in ranges],
                         [(r'\caption{','Same'),(r'\caption*{','Same')])
        self.assertEqual(ranges[1][1],source.rindex('Same'))

    def test_comments_examples_definitions_and_scope(self):
        fake = r'\begin{figure}\caption{Hidden}\end{figure}'
        source = (fake+'\n% '+r'\begin{document}'+'\n'+fake+'\n'+
                  r'\begin{document}'+'\n% '+fake+'\n'+
                  r'\newcommand{\foo}{'+fake+'}\n'+r'\verb|'+fake+'|\n'+
                  r'\begin{verbatim}'+'\n{'+fake+'\n'+r'\end{verbatim}'+r"""
\begin{table}\caption{Table}\end{table}
\begin{figure}
\def\fakecaption{\caption{Definition}}
\custom{\caption{Argument}} \\caption{Escaped}
\begin{subfigure}{.5\linewidth}\caption{Subfigure}\end{subfigure}
\captionof{table}{Other}
\caption{Visible}
\end{figure}\end{document}"""+fake)
        self.assertEqual([source[b:c] for _,b,c in caption_ranges(source,True)],['Table','Visible'])

    def test_table_scope_and_kind(self):
        source = r"""\begin{table*}[t]
\begin{center}
\caption[Short]{First \textbf{result}}\label{tab:a}
\begin{tabular}{ll} Value & Quantity \\ \end{tabular}
\end{center}
\end{table*}
\begin{table}
\begin{subtable}{.5\linewidth}\caption{Subtable}\end{subtable}
\caption*{Second}
\end{table}
\begin{figure}\caption{Second}\end{figure}"""
        fields = list(scan_captions(source,False))
        self.assertEqual([(f.kind,source[f.start:f.end]) for f in fields],
                         [('table',r'First \textbf{result}'),('table','Second'),('figure','Second')])
        raw = rb'\begin{table}\caption{Result}\label{tab:results}\end{table}'
        files = {'chapter.tex':raw}
        self.assertEqual(single_edit('main.tex',files,{'chapter.tex':raw.replace(b'Result',b'Data')}),'caption')
        self.assertFalse(caption_edit(raw,raw.replace(b'tab:results',b'tab:other'),False))

    def test_incomplete_or_ambiguous(self):
        for text in (r'\caption{Outside}',r'\begin{figure}\caption{Unclosed float}',
                     r'\begin{table}\caption{Text} [continuation]\end{table}',
                     r'\begin{figure}\caption{Unclosed body\end{figure}',
                     r'\begin{figure}\caption[Missing end{Body}\end{figure}',
                     r'\begin{figure}\caption{Wrong end}\end{table}',
                     r'\begin{figure}\caption{Outer \caption{Inner}}\end{figure}',
                     r'\begin{figure}\caption\computed\end{figure}'):
            with self.subTest(text=text):
                self.assertEqual(list(caption_ranges(text,False)),[])

    def test_optional_defaults_and_conditionals(self):
        source = r"""\begin{figure}[!tbp]
\newcommand{\fake}[1][\caption{Default}]{#1}
\unknown % comment between command and option
  [\caption{Option}]{x}
\iffalse\iftrue \caption{Example}\fi\fi
\caption[\caption{Nested}]{Ambiguous}
\caption{Actual}
\end{figure}"""
        self.assertEqual([source[b:c] for _,b,c in caption_ranges(source,False)],['Actual'])


class CaptionRendering(unittest.TestCase):
    def test_restyled_table_and_ordinary_float_dispatch(self):
        # [H] can allocate an empty caption box even on an ordinary table.
        # Only unstarred restyling should redirect the probes into that box.
        for style in ('', r'\restylefloat*{table}', r'\restylefloat{table}'):
            with self.subTest(style=style):
                main = r"""\documentclass{article}
\usepackage{float}
\floatstyle{plaintop}
""" + style + r"""
\begin{document}
\begin{table}[H]
\caption[Short]{Measurements}\label{tab:m}
\begin{tabular}{lr}Name & Value\\ \end{tabular}
\end{table}
See Table~\ref{tab:m}.
\end{document}"""
                project = dict(root='main.tex',active='main.tex',files={'main.tex':main})
                page = render_project(project,main)['pages'][0]
                a = main.index('Measurements')
                self.assertEqual({(b[0],*b[5:]) for b in page['captions']},
                                 {(a,a+len('Measurements'),'main.tex','table')})
                self.assertEqual(len(page['cells']),2)
                self.assertIn('See Table 1.', [line[0] for line in page['search']])
                # The caption is centered, while these cells are left aligned.
                # With no vertical skip the font boxes can overlap in y.
                for box in page['captions']:
                    for cell in page['cells']:
                        self.assertLess(box[2],cell[2])
                        self.assertTrue(box[4]<=cell[2] or box[1]>=cell[3] or box[3]<=cell[1])

    def test_acs_caption_maps_only_the_visible_long_body(self):
        if not shutil.which('kpsewhich') or subprocess.run(
                ['kpsewhich','achemso.cls'],stdout=subprocess.DEVNULL).returncode:
            self.skipTest('requires the achemso class')
        main = r"""\documentclass[journal=jctcce,layout=onecolumn]{achemso}
\title{Results}\author{A. Author}\affiliation{Lab}\email{a@example.org}
\begin{document}
See Table~\ref{tab:m}.
\input{tables/data}
\end{document}"""
        body = ('Measured distances for several different samples, with estimates of the '
                r'uncertainties in \AA{} given in parentheses. % preserve'+'\r\n')
        prefix = '% 🧪\r\n'+r'\begin{table}\centering\caption[Results]{'
        child = prefix+body+r"""}\label{tab:m}
\begin{tabular}{lr}Name & Length (\AA)\\ Sample\textsuperscript{a} & 12\\ \end{tabular}
\end{table}"""
        name = 'tables/data.tex'
        project = dict(root='main.tex',active=name,files={'main.tex':main,name:child})
        session = Session()
        self.addCleanup(session.close)
        for text in (child,child.replace('Measured','Experimentally observed')):
            pages = render_project(project,text,session=session)['pages']
            boxes = [b for p in pages for b in p['captions']]
            self.assertGreaterEqual(len(boxes),2)
            self.assertEqual({(b[0],*b[5:]) for b in boxes},
                             {(units(prefix),units(text[:text.index(r'}\label')]),name,'table')})
            self.assertEqual(sum(len(p['cells']) for p in pages),4)
            self.assertEqual(pages,render_project(project,text)['pages'])

    def test_repeated_restyled_table_is_ambiguous(self):
        main = r"""\documentclass{article}
\usepackage{float}
\restylefloat{table}
\begin{document}
\input{data}\input{data}
\end{document}"""
        child = r'\begin{table}\caption{Same}\end{table}'
        project = dict(root='main.tex',active='main.tex',files={'main.tex':main,'data.tex':child})
        self.assertFalse(any(p['captions'] for p in render_project(project,main)['pages']))

    def test_paragraph_table_and_wrapped_caption_have_disjoint_targets(self):
        main = r"""\documentclass{article}
\begin{document}
\begin{table}[p]
\centering
\caption{A long description of the measured results and their uncertainties
that continues across several lines in the table caption.}\label{tab:data}
\begin{tabular}{p{3cm}p{4cm}}
Column heading & Description \\
First sample & More than one line of text in the right hand column. \\
Second sample & Additional observations for this row. \\
\end{tabular}
\end{table}
\end{document}
"""
        project = dict(root='main.tex',active='main.tex',files={'main.tex':main})
        page = render_project(project,main)['pages'][0]
        boxes = page['captions']
        a,b = main.index('A long'),main.index(r'}\label')
        self.assertGreaterEqual(len(boxes),2)
        self.assertEqual({(box[0],*box[5:]) for box in boxes},{(a,b,'main.tex','table')})
        hits = page['hits']
        self.assertFalse(any(a<=hit[0]<b for hit in hits))
        cells = [hit for hit in hits if hit[0]>=main.index('Column heading')]
        self.assertTrue(cells)
        self.assertLess(max(box[4] for box in boxes), min(hit[2] for hit in cells))

    def test_repeated_expansion_and_offset_only_change(self):
        main = r"""\documentclass{article}
\usepackage{caption}
\begin{document}
\input{figure}
\input{figure}
\begin{figure*}
\centering\rule{3cm}{1cm}
\caption*{Unnumbered description}
\end{figure*}
\end{document}
"""
        child = r'\begin{figure}\caption{Repeated description}\end{figure}'
        project = dict(root='main.tex',active='main.tex',files={'main.tex':main,'figure.tex':child})
        first = render_project(project,main)['pages']
        project['previous'] = [dict(pixels=p['pixels'],mapping=p['mapping']) for p in first]
        changed = render_project(project,'% 🧪'+ '\r\n'+main)['pages']
        self.assertTrue(all('image' not in p for p in changed))
        a = main.index('Unnumbered')
        for pages,shift in ((first,0),(changed,units('% 🧪\r\n'))):
            spans = {(b[0],b[5],b[6]) for p in pages for b in p.get('captions',[])}
            self.assertEqual(spans,{(a+shift,a+len('Unnumbered description')+shift,'main.tex')})

    @unittest.skipUnless(ENGINE.is_file(),'build the checkpoint engine for this test')
    def test_nameref_tracks_revised_caption_on_earlier_page(self):
        main = r"""\documentclass{article}
\usepackage{hyperref}
\begin{document}
See \nameref{fig:sample}.
\clearpage
\input{figure}
\end{document}
"""
        child = r"""\begin{figure}[p]
\centering\rule{3cm}{1cm}
\caption{Original caption}\label{fig:sample}
\end{figure}
"""
        project = dict(root='main.tex',active='figure.tex',files={'main.tex':main,'figure.tex':child})
        session = Session()
        self.addCleanup(session.close)
        original = render_project(project,child,session=session)
        revised = child.replace('Original','Revised')
        result = render_project(project,revised,session=session)
        self.assertEqual(result['checkpoint']['passes'],2)
        self.assertNotEqual(result['pages'][0]['pixels'],original['pages'][0]['pixels'])
        self.assertFalse(result['pages'][0]['captions'])
        self.assertTrue(result['pages'][1]['captions'])
        self.assertEqual(result['pages'],render_project(project,revised)['pages'])
        self.assertEqual(original['pages'],render_project(project,child,session=session)['pages'])
