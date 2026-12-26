"""Trusted nested project inputs retain their paths through real XeLaTeX jobs."""
import base64
from io import BytesIO
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import pymupdf

from checkpoint import ENGINE, Session, prose_edit
from equations import units
from figures import graphics_paths, resolve_graphic
from project import archive, render_project, sync_boxes, unpack
from project_inputs import render_inputs


ROOT = 'source/journal.tex'
FIRST = 'chapters/a.tex'
LAST = 'appendix/a.tex'


class NestedInputs(unittest.TestCase):
    def test_reject_before_staging(self):
        for paths in [('../outside.tex',), ('/absolute.tex',), ('x//a.tex',),
                      ('x/./a.tex',), ('x\\a.tex',), ('x/.git/a.tex',),
                      ('x/a.tex','X/A.tex'), ('x/a.tex','x/a.tex/b.tex'),
                      ('é.tex','e\u0301.tex'), ('a/$(run).tex',), ('-jobname.tex',),
                      ('x/bad.exe',), ('Journal.pdf',), ('journal.pdf/sub.tex',)]:
            files = {ROOT:'A', **dict.fromkeys(paths,'')}
            project = dict(root=ROOT,active=ROOT,files=files)
            with self.subTest(paths=paths), patch('project.stock') as compile_job:
                with self.assertRaises(ValueError):
                    render_project(project,'A')
                compile_job.assert_not_called()
        with self.assertRaises(ValueError):
            archive({'../x':b''})

    def test_relative_synctex_paths_only(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp).resolve()
            trace = folder/'journal.synctex'
            trace.write_text(f'Input:1:./{FIRST}\nInput:2:{folder}/{LAST}\n'
                             f'Input:3:{folder.parent}/{LAST}\nInput:4:a.tex\n')
            self.assertEqual(sync_boxes(trace,{FIRST,LAST},[]),{1:FIRST,2:LAST})

    def test_manual_source_edits_validate_before_render_but_remain_exportable(self):
        project = dict(root=ROOT,active=FIRST,
                       files={ROOT:r'\input{chapters/a}',FIRST:'',LAST:''})
        for source in [r'\input{../escape}',r'\input{"../escape"}',r'\input "../escape"',
                       r'\input "parts\bad"',r'\includegraphics{/absolute/picture.pdf}',
                       r'\bibliography{.git/papers}',r'\graphicspath{{../pictures/}}']:
            with self.subTest(source=source), patch('project.stock') as compile_job:
                with self.assertRaises(ValueError):
                    render_project(project,source)
                compile_job.assert_not_called()
                _,raw = unpack(project,source)
                with ZipFile(BytesIO(archive(raw))) as z:
                    self.assertEqual(z.read(FIRST),source.encode())
                    self.assertEqual(z.read(LAST),b'')

    def test_ambiguous_graphics_not_editable(self):
        paths = graphics_paths(r'\graphicspath{{./figures/}{appendix/figures/}}')
        self.assertEqual(paths,('figures/','appendix/figures/'))
        files = {'figures/result.pdf','appendix/figures/result.pdf'}
        self.assertIsNone(resolve_graphic('result',files,paths))
        self.assertEqual(resolve_graphic('appendix/figures/result',files,paths),
                         'appendix/figures/result.pdf')

    def test_input_paths_are_not_prose_edits(self):
        for command in [br'\input chapters/a', br'\input "Some Folder/a.tex"',
                        br'\input{"Some Folder/a.tex"}']:
            with self.subTest(command=command):
                self.assertFalse(prose_edit(command,command.replace(b'/a',b'/b'),False))


class NestedRendering(unittest.TestCase):
    def setUp(self):
        self.session = Session()
        self.addCleanup(self.session.close)

    def test_unbraced_and_quoted_inputs_retain_full_source_paths(self):
        root = 'Main Paper/Article v1.tex'
        other = 'Extra Material/a.tex'
        final = 'Final Part/a.tex'
        main = r'''\documentclass{article}
\usepackage{setspace,todonotes}
\doublespacing
\begin{document}
\input chapters/a
Body after input.
\input{"./Final Part/a.tex"}
\end{document}
'''
        files = {root:main.encode(), FIRST:b'First paragraph.\r\n\\input "Extra Material/a"\r\n',
                 other:b'Second paragraph.\\todo[inline]{Check units.}\n',
                 final:b'Last paragraph.\n', 'a.tex':b'Unreferenced copy.'}
        inputs = render_inputs(files,root,root)
        self.assertEqual(set(inputs),{root,FIRST,other,final})
        project = dict(root=root,active=root,files={p:d.decode() for p,d in inputs.items()})
        page, = render_project(project,main)['pages']
        offsets = {(h[5],h[0]) for h in page['hits']}
        for path in (FIRST,other,final):
            self.assertIn((path,0),offsets)
        self.assertIn((root,main.index('Body')),offsets)
        self.assertEqual([c[6] for c in page['comments']],[other])

    def test_bibtex_include_graphic_comments_and_spacing(self):
        pix = pymupdf.Pixmap(pymupdf.csRGB,pymupdf.IRect(0,0,120,60))
        pix.clear_with(48)
        png = pix.tobytes('png')
        main = r"""\documentclass{styles/custom}
\usepackage{support/format}
\usepackage{setspace}
\doublespacing
\graphicspath{{images/results/}}
\begin{document}
\include{chapters/a}
\include{appendix/a}
\bibliographystyle{plain}
\bibliography{references/library,appendix/library}
\end{document}
""".replace('\n','\r\n')
        # Keep the picture on another line so its height cannot change the
        # measured baseline distance between the two text paragraphs.
        part = '% 🧪\r\nAlpha words.\r\n\r\nBeta words.\r\n\r\n'
        files = {
            ROOT:main,
            'styles/custom.cls':r'\LoadClass[12pt]{article}',
            'support/format.sty':r'\RequirePackage{todonotes,graphicx}',
            FIRST:part + r"""The first value $x+1$ appears in \cite{key}.
\todo[inline]{Review units.}
\includegraphics[width=36bp]{plot}
""",
            LAST:part + r"""The second value $y+2$ appears in \cite{other}.
\todo{Review units.}
\includegraphics[width=36bp]{./images/results/plot.png}
""",
            'images/results/plot.png':base64.b64encode(png).decode(),
            'references/library.bib':r'@book{key,author={Hall},title={First},publisher={Test},year={2001}}',
            'appendix/library.bib':r'@book{other,author={Smith},title={Second},publisher={Test},year={2002}}',
        }
        project = dict(root=ROOT,active=LAST,files=files)
        def check(gap):
            result = render_project(project,files[LAST],session=self.session)
            self.assertIsNone(self.session.tmp)
            self.assertFalse(result['warnings'])
            pages = result['pages']
            for page, name, formula in zip(pages,(FIRST,LAST),('x+1','y+2')):
                text = files[name]
                heights = {h[0]:h[2] for h in page['hits'] if h[5]==name}
                alpha,beta = (units(text[:text.index(w)]) for w in ('Alpha','Beta'))
                self.assertAlmostEqual(heights[beta]-heights[alpha],gap*72/72.27,delta=.1)
                note, = page['comments']
                self.assertEqual((note[0],note[6]),(units(text[:text.index('Review')]),name))
                self.assertEqual([c[6] for c in page['citations']],[name])
                self.assertEqual([box[6:] for box in page['figures']],[[name,'images/results/plot.png']])
                self.assertIn((units(text[:text.index(formula)]),name),
                              {(e[0],e[6]) for e in page['equations']})
            self.assertGreaterEqual(len(pages),2)
        check(24)
        files[ROOT] = main.replace(r'\doublespacing',r'\onehalfspacing')
        files[LAST] = files[LAST].replace('Review units.','Review limits.')
        check(18)
        _,raw = unpack(project,files[LAST])
        self.assertEqual(raw['images/results/plot.png'],png)
        with TemporaryDirectory() as tmp, ZipFile(BytesIO(archive(raw))) as z:
            self.assertEqual({n:z.read(n) for n in z.namelist()},raw)
            z.extractall(tmp)
            # Compile the export with ordinary tools, independent of the editor.
            tex = ['xelatex','-no-shell-escape','-halt-on-error','-interaction=batchmode',ROOT]
            for command in [tex,['bibtex','journal.aux'],tex,tex]:
                subprocess.run(command,cwd=tmp,stdout=subprocess.PIPE,check=True,timeout=35)
            clean = render_project(project,files[LAST],pdf=True)
            with pymupdf.open(Path(tmp)/'journal.pdf') as expected, pymupdf.open(stream=clean) as actual:
                self.assertEqual(len(expected),len(actual))
                for a,b in zip(expected,actual):
                    self.assertEqual(a.get_pixmap().samples,b.get_pixmap().samples)
                output = ' '.join(' '.join(p.get_text() for p in actual).split())
                for text in ('2001','2002','Review limits.','Review units.'):
                    self.assertIn(text,output)

    def test_same_pixels_different_folder_invalidates_mapping(self):
        main = r'\documentclass{article}\begin{document}\input{chapters/a}\end{document}'
        text = 'Identical chapter text.'
        project = dict(root='main.tex',active='main.tex',
                       files={'main.tex':main,FIRST:text,LAST:text})
        page, = render_project(project,main,session=self.session)['pages']
        self.assertEqual({h[5] for h in page['hits']},{FIRST})
        project['previous'] = [dict(pixels=page['pixels'],mapping=page['mapping'])]
        changed = main.replace('chapters','appendix')
        moved, = render_project(project,changed,session=self.session)['pages']
        self.assertNotIn('image',moved)
        self.assertEqual({h[5] for h in moved['hits']},{LAST})

    @unittest.skipUnless(ENGINE.is_file(),'build the checkpoint engine for this test')
    def test_static_nested_inputs_verify_resumed_prose(self):
        main = r"""\documentclass{article}
\usepackage{setspace}
\usepackage{todonotes}
\onehalfspacing
\begin{document}
\input{chapters/a}
\clearpage
\input{appendix/a}
\end{document}
"""
        repeated = 'The same words.\n\\newpage\n'*2
        first = repeated+'First phrase.\\todo[inline]{Review units.}\n'
        text = repeated+'Late phrase.\n'
        project = dict(root='main.tex',active=LAST,
                       files={'main.tex':main,FIRST:first,LAST:text})
        original = render_project(project,text,session=self.session)
        self.assertEqual(original['pages'][2]['comments'][0][6],FIRST)
        changed = text.replace('Late','New')
        update = render_project(project,changed,session=self.session)
        self.assertIsNotNone(update['checkpoint'])
        self.assertGreater(update['checkpoint']['prefix'],0)
        self.assertEqual(update['pages'],render_project(project,changed)['pages'])
