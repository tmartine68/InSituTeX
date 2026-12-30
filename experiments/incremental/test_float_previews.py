"""Check real placed floats, source-label ambiguity and preview invalidation."""
import base64
import unittest

import pymupdf

from captions import scan_captions
from checkpoint import ENGINE, Session
from float_previews import caption_label, float_frames
from project import render_project


def render(source, session=None, previous=(), **files):
    project = dict(root='main.tex',active='main.tex',files={'main.tex':source,**files},
                   previous=list(previous))
    return render_project(project,source,session=session)


class FloatPreviews(unittest.TestCase):
    def test_literal_labels_only(self):
        for command,key in (
                (r'\caption[Short]{Long \label{fig:1}}','fig:1'),
                ('\\caption{Title}% \\label{skip}\r\n\\label {t-2}','t-2'),
                (r'\caption*{Title}\label{skip}',None),
                (r'\caption{Title \label{a}}\label{b}',None),
                (r'\caption{Title}\label{a}\label{b}',None),
                (r'\caption{Title {\label{nested}}}',None),
                (r'\caption{Title} text \label{later}',None)):
            with self.subTest(command=command):
                src = r'\begin{figure}'+command+r'\end{figure}'
                caption, = scan_captions(src,False)
                self.assertEqual(caption_label(src,caption),key)

    def test_article_panels_and_table_same_page_cross_file(self):
        source = r"""\documentclass{article}
\usepackage{graphicx,hyperref}
\begin{document}
\section{Context}\label{intro}
\input{sections/text}
\clearpage
\input{sections/data}
\end{document}"""
        prose = r"""See \autoref{a}, Table~\ref{b} and Section~\ref{intro}."""
        data = r"""\begin{figure}[!ht]
\centering
\includegraphics[width=78bp]{plot.png}\qquad
\includegraphics[width=52bp]{plot.png}
\caption[Short]{Same title.\label{a}}
\end{figure}
\begin{table}[!ht]
\centering
\caption{Same title.} % \label{a}
\label{b}
\begin{tabular}{lr}
\hline Alpha & 1\\ Beta & 2\\ \hline
\end{tabular}
\par Small note below the last row.
\end{table}
Surrounding prose."""
        pix = pymupdf.Pixmap(pymupdf.csRGB,pymupdf.IRect(0,0,60,40))
        pix.clear_with(35)
        first,second = render(source,**{'sections/text.tex':prose,'sections/data.tex':data,
            'plot.png':base64.b64encode(pix.tobytes('png')).decode()})['pages']
        figure,table = first['references']
        self.assertEqual([(r[6],r[7],r[9]) for r in (figure,table)],
                         [('sections/text.tex','a','figure'),('sections/text.tex','b','table')])
        f,t = figure[8][0],table[8][0]
        self.assertEqual((f[0],t[0]),(1,1))
        self.assertLess(f[4],t[2])
        self.assertEqual(len(second['figures']),2)
        self.assertEqual(len(second['cells']),4)
        for kind,box,objects in [('figure',f,'figures'),('table',t,'cells')]:
            # Include the same 3pt padding as the displayed page crop.
            crop = pymupdf.Rect(box[1:])+(-3,-3,3,3)
            captions = [row for row in second['captions'] if row[7]==kind]
            self.assertTrue(captions)
            for item in second[objects]+captions:
                self.assertTrue(crop.contains(pymupdf.Rect(item[1:5])))
        note, = [line for line in second['search'] if 'Small note' in line[0]]
        self.assertLess(t[2],(note[1]+note[2])/2)
        self.assertGreater(t[4],(note[1]+note[2])/2)
        for _,_,top,_,bottom,_,body,*_ in second['hits']:
            if body:
                self.assertFalse(any(box[2]<(top+bottom)/2<box[4] for box in (f,t)))

    def test_clipped_pdf_does_not_capture_surrounding_page(self):
        source = r"""\documentclass{article}
\usepackage{graphicx}
\begin{document}
See Figure~\ref{panel}.
\begin{figure}[ht]
\centering
\includegraphics[width=145bp]{plot.pdf}
\caption{Title}\label{panel}
\end{figure}
Surrounding text.
\end{document}"""
        with pymupdf.open() as doc:
            panel = doc.new_page(width=145,height=100)
            panel.draw_rect(pymupdf.Rect(-500,-500,500,500),fill=(0,1,0))
            panel.insert_text((20,50),'A label')
            pdf = base64.b64encode(doc.tobytes()).decode()
        page, = render(source,**{'plot.pdf':pdf})['pages']
        _,left,top,right,bottom = page['references'][0][8][0]
        self.assertAlmostEqual(right-left,145,delta=.05)
        self.assertTrue(100<bottom-top<140)

    def test_fixed_position_ruled_table_and_duplicate_labels(self):
        source = r"""\documentclass{article}
\usepackage{float}
\floatstyle{ruled}
\restylefloat{table}
\begin{document}
See Table~\ref{data} and Figure~\ref{dup}.
\section{Introduction}\label{dup}
\begin{table}[H]
\centering
\caption{Measurements}\label{data}
\begin{tabular}{ll} First & One \\ Second & Two \end{tabular}
\end{table}
\begin{figure}[H]
\centering
\rule{120pt}{40pt}
\caption{Panel}\label{dup}
\end{figure}
\end{document}"""
        page, = render(source)['pages']
        row, = page['references']
        self.assertEqual((row[7],row[9]),('data','table'))
        _,left,top,right,bottom = row[8][0]
        self.assertGreater(right-left,330)  # full width of rules, beyond the text
        self.assertLess(top,min(c[2] for c in page['cells']))
        self.assertGreater(bottom,max(c[4] for c in page['cells']))

    def test_ignore_marker_collisions_missing_body_and_unmatched_graphics(self):
        begin,end = [('fill-path',(0,0,.193,h)) for h in (.381,.383)]
        title = ('fill-text',(2,1,9,3))
        plot = ('fill-image',(2,4,9,8))
        def frames(clean,tagged):
            return list(float_frames([(1,1,3,None,None)],clean,tagged,pymupdf.Rect(0,0,10,10),{1,3},{}))
        marker = ('fill-path',(0,0,.125,.25))
        good = [begin,marker,title,marker,plot,end]
        self.assertEqual(len(frames([title,plot],good)),1)
        self.assertFalse(frames([title],good))
        self.assertFalse(frames([title,plot,begin],good))
        self.assertFalse(frames([title,plot],good[:-1]))
        self.assertFalse(frames([title],good[:4]+[end]))

    @unittest.skipUnless(ENGINE.is_file(),'requires the checkpoint engine')
    def test_changed_destination_invalidates_unchanged_reference_page(self):
        source = r"""\documentclass{article}
\begin{document}
Read Table~\ref{data}.
\clearpage
\begin{table}[ht]
\centering
\caption{Results}\label{data}
\begin{tabular}{lr}
Alpha & 12\\
Beta & 34
\end{tabular}
\end{table}
\end{document}"""
        session = Session()
        self.addCleanup(session.close)
        pages = render(source,session)['pages']
        previous = [{k:p[k] for k in ('pixels','mapping')} for p in pages]
        changed = source.replace('Results','Results of the updated experiment')
        updated = render(changed,session,previous)
        self.assertIsNotNone(updated['checkpoint'])
        first = updated['pages'][0]
        self.assertNotIn('image',first)
        self.assertNotEqual(pages[0]['references'][0][8],first['references'][0][8])
        self.assertEqual(first['references'],render(changed)['pages'][0]['references'])
