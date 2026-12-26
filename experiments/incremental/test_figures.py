import base64
import unittest

import pymupdf

from checkpoint import ENGINE, Session
from equations import units
from figures import Figure, resolve_graphic, scan_figures
from project import render_project


class FigureRanges(unittest.TestCase):
    def paths(self,source,main=False):
        return [source[f.start:f.end] for f in scan_figures(source,main)]

    def test_python_offsets_and_literal_command(self):
        prefix = ('% 😀\r\n'+r'\begin{document}\begin{figure*}[tb]\centering'+'\r\n'
                  r'\includegraphics* % [ignore]{this}'+'\r\n'
                  r'[width={.45\linewidth},trim={1 2 3 4},clip % ]'+'\r\n'
                  r'] % {ignore}'+'\r\n  {')
        name = './Panel 1.v2.png'
        suffix = r'}\caption{Figure}\label{fig:1}\end{figure*}\end{document}'
        source = prefix+name+suffix
        self.assertEqual(list(scan_figures(source,True)),
                         [Figure(prefix.index(r'\includegraphics'),len(prefix),len(prefix+name))])

    def test_same_line_multiple_images_and_wrappers(self):
        source = r"""\includegraphics{body.pdf}
\begin{figure}[ht]
\begin{center}\begin{minipage}{.5\linewidth}
\includegraphics * [scale=.5] {one}\includegraphics{one}\hfill\includegraphics[height=2cm]{two.jpg}
\end{minipage}\end{center}\end{figure}
\includegraphics{after.png}"""
        self.assertEqual(self.paths(source),['body.pdf','one','one','two.jpg','after.png'])
        self.assertEqual([g.command for g in scan_figures(source,False)],
                         [i for i in range(len(source)) if source.startswith(r'\includegraphics',i)])
        self.assertEqual(self.paths(source,True),[])

    def test_only_body_graphics(self):
        source = r"""\includegraphics{before}
\begin{document}
% \includegraphics{comment}
\verb|\includegraphics{verb}|
\begin{verbatim}
{ \includegraphics{verbatim}
\end{verbatim}
\def\myimage{\includegraphics{definition}}
\newcommand{\view}[1][\includegraphics{default}]{#1}
\unknown % after a macro
  [\includegraphics{option}]{\includegraphics{argument}}
\iffalse\iftrue \includegraphics{conditional}\fi\else \includegraphics{else}\fi
\\includegraphics{escaped}
\string\includegraphics{example}
\custom\includegraphics{unbraced}
\begin{figure}
\includegraphics{literal}
\caption{Some \includegraphics{caption}}
\end{figure}
\begin{table}\includegraphics{table}\end{table}
$\includegraphics{math}$ \[\includegraphics{display}\]
\end{document}
\includegraphics{after}"""
        self.assertEqual(self.paths(source,True),['literal'])

    def test_unknown_branches_and_following_image(self):
        source = r"""\newif\ifdraft
\begin{document}
\ifdraft \includegraphics{draft}\else \includegraphics{final}\fi
\includegraphics{visible}
\end{document}"""
        self.assertEqual(self.paths(source,True),['visible'])

    def test_unsupported_syntax_and_unclosed_float(self):
        for source in (r'\includegraphics{\name.png}',r'\includegraphics{../image.pdf}',
                       r'\includegraphics{dir/../image.pdf}',r'\includegraphics{/image.pdf}',
                       r'\includegraphics{{name}.png}',r'\includegraphics[width=2cm{image}',
                       r'\includegraphics[0,0][2,2]{image}',r'\includegraphics{image',
                       r'\includegraphics[foo={\includegraphics{x}}]{image}',
                       r'\includegraphics{}',r'\includegraphics\computed',
                       r'\begin{figure}\includegraphics{image}',
                       r'\begin{figure}\includegraphics{image}\end{figure*}',
                       r'\begin{figure}\begin{subfigure}\includegraphics{image}\end{subfigure}\end{figure}',
                       r'\endinput\includegraphics{after}'):
            with self.subTest(source=source):
                self.assertEqual(self.paths(source),[])

    def test_only_resolve_unique_project_images(self):
        files = {'one.pdf','one.png','two.jpg','three.jpeg','main.tex','other.eps','dir/a.png'}
        for path,name in [('./one.pdf','one.pdf'),('one.png','one.png'),('./two','two.jpg'),
                          ('three','three.jpeg'),('three.jpeg','three.jpeg'),
                          ('dir/a.png','dir/a.png'),('./dir/a','dir/a.png')]:
            with self.subTest(path=path):
                self.assertEqual(resolve_graphic(path,files),name)
        for path in ('one','./one','Two','one.jpeg','missing','main.tex','other.eps',
                     'a.png','dir/../one.png','../one.png','././one.png',r'\name'):
            with self.subTest(path=path):
                self.assertIsNone(resolve_graphic(path,files))


class FigureRendering(unittest.TestCase):
    def setUp(self):
        image = pymupdf.Pixmap(pymupdf.csRGB,pymupdf.IRect(0,0,120,60))
        image.clear_with(32)
        self.png = base64.b64encode(image.tobytes('png')).decode()
        self.main = r"""\documentclass{article}
\usepackage{graphicx}
\begin{document}
Text before the float.
\input{child}
\end{document}
"""
        self.child = "% 🧪\r\n"+r"""\begin{figure}[p]
\centering
\includegraphics*[width=72bp]{./sample}\quad
\includegraphics[width=72bp,angle=90]{sample.png} % preserve this space
\caption{Measured signal.}\label{fig:test}
\end{figure}
"""
        self.project = dict(root='main.tex',active='child.tex',files={
            'main.tex':self.main,'child.tex':self.child,'sample.png':self.png})

    def test_rotated_and_extensionless_same_image_in_float(self):
        self.project['files']['main.tex'] = self.main.replace(r'\input{child}',r'\input{./child}')
        pages = render_project(self.project,self.child)['pages']
        self.assertEqual(len(pages),2)
        self.assertFalse(pages[0]['figures'])
        boxes = pages[1]['figures']
        self.assertEqual(len(boxes),2)
        with pymupdf.open(stream=render_project(self.project,self.child,pdf=True)) as clean:
            images = clean[1].get_image_info()
            self.assertEqual(len(images),2)
            for box,image,name in zip(boxes,images,['./sample','sample.png']):
                start = units(self.child[:self.child.index(name)])
                self.assertEqual([box[0],*box[5:]],[start,start+len(name),'child.tex','sample.png'])
                for value,expected in zip(box[1:5],image['bbox']):
                    self.assertAlmostEqual(value,expected,delta=.03)
                self.assertLess(box[4],pages[1]['captions'][0][2])
        self.assertLess(boxes[0][3],boxes[1][1])

    def test_repeated_inclusion_has_no_edit_target(self):
        self.project['files']['main.tex'] = self.main.replace(r'\input{child}',r'\input{child}\input{child}')
        pages = render_project(self.project,self.child)['pages']
        self.assertFalse(any(page['figures'] for page in pages))

    def test_insertion_keeps_both_sides_of_styled_paragraph_editable(self):
        style = (r'\newenvironment{PageTeXBody}{\par\vspace{0pt}\rmfamily'
                 r'\fontsize{10pt}{12pt}\selectfont}{\par\vspace{0pt}}% Body')
        self.project['files']['main.tex'] = self.main.replace(
            r'\begin{document}',style+'\n'+r'\begin{document}')
        child = r"""\begin{PageTeXBody}
The measured
\begin{figure}[htbp]
\centering
\includegraphics[width=\linewidth,height=.6\textheight,keepaspectratio]{sample.png}
\caption{Data for $x$.}
\label{fig:data}
\end{figure}
signal is stable.
\end{PageTeXBody}
"""
        pages = render_project(self.project,child)['pages']
        offsets = {b[0] for p in pages for b in p['hits'] if b[5]=='child.tex' and b[6]}
        for word in ('measured','signal'):
            self.assertTrue(set(range(child.index(word),child.index(word)+len(word)))<=offsets)
        self.assertEqual([b[0] for p in pages for b in p['figures']],[child.index('sample.png')])
        self.assertEqual({b[0] for p in pages for b in p['captions']},{child.index('Data for')})

    @unittest.skipUnless(ENGINE.is_file(),'build the checkpoint engine for this test')
    def test_renaming_identical_bytes_updates_mapping_then_incremental_edit(self):
        session = Session()
        self.addCleanup(session.close)
        pages = render_project(self.project,self.child,session=session)['pages']
        self.project['previous'] = [dict(pixels=p['pixels'],mapping=p['mapping']) for p in pages]
        self.project['files']['copy.png'] = self.png
        renamed = self.child.replace('sample.png','copy.png')
        result = render_project(self.project,renamed,session=session)
        self.assertIsNone(result['checkpoint'])
        self.assertNotIn('figures',result['pages'][0])
        self.assertNotIn('image',result['pages'][1])
        self.assertEqual([f[7] for f in result['pages'][1]['figures']],['sample.png','copy.png'])
        del self.project['previous']
        edited = renamed.replace('Measured','Updated')
        update = render_project(self.project,edited,session=session)
        self.assertIsNotNone(update['checkpoint'])
        self.assertEqual(update['pages'],render_project(self.project,edited)['pages'])
