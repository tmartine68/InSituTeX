"""The LaTeX in the document controls the page, its source map and PDF export."""
from hashlib import sha256
import unittest

import pymupdf

from checkpoint import ENGINE, Session
from equations import units
from live import Live, export_pdf
from project import render_project


class SpacingRendering(unittest.TestCase):
    # Exercise an author's existing package options and an editable note in
    # a child file. All offsets are measured in the actual UTF-16 strings.
    main = r"""\documentclass[12pt]{article}
\usepackage[doublespacing]{setspace}
\usepackage{todonotes}
% 🧪
\begin{document}
Alpha words.

Beta words.
\input{part}
\end{document}
""".replace('\n','\r\n')
    part = '% 🧪\r\nFirst words.\\todo[inline]{Check this.}\r\nMore words.'

    def render(self,main,part,session=None):
        files = {'main.tex':main,'part.tex':part}
        project = dict(root='main.tex',active='main.tex',files=files)
        result = render_project(project,main,session=session)
        self.assertEqual(result['hash'],sha256(main.encode()).hexdigest())
        self.assertEqual(files,{'main.tex':main,'part.tex':part})
        return result

    def check_gap(self,page,source,gap):
        tops = {h[0]:h[2] for h in page['hits'] if len(h)==5 or h[5] in (None,'main.tex')}
        a,b = [units(source[:source.index(w)]) for w in ('Alpha','Beta')]
        self.assertAlmostEqual(tops[b]-tops[a],gap*72/72.27,delta=.1)

    def test_single_file_preamble_edits_and_undo(self):
        # Keep one live TeXpresso session throughout package insertion, changes
        # and removal. An old spacing choice must never survive a source undo.
        engine = Live()
        self.addCleanup(engine.close)
        original = '\\documentclass[12pt]{article}\n\\begin{document}\nAlpha words.\n\nBeta words.\n\\end{document}\n'
        first, = engine.render(original)['pages']
        self.check_gap(first,original,14.5)
        for command,gap in [(r'\doublespacing',24),(r'\onehalfspacing',18),(r'\setstretch{1}',14.5)]:
            with self.subTest(command=command):
                preamble = '\\usepackage{setspace}\n'+command+'\n'
                source = original.replace(r'\begin',preamble+r'\begin')
                result = engine.render(source)
                self.assertEqual(result['hash'],sha256(source.encode()).hexdigest())
                page, = result['pages']
                self.check_gap(page,source,gap)
                with pymupdf.open(stream=export_pdf(source),filetype='pdf') as doc:
                    tops = {w[4]:w[1] for w in doc[0].get_text('words')}
                    self.assertAlmostEqual(tops['Beta']-tops['Alpha'],gap*72/72.27,delta=.1)
        self.assertEqual(engine.render(original)['pages'],[first])

    def test_spacing_and_comment_geometry(self):
        # A 12pt article uses 14.5 TeX points for single-spaced text.
        for command,gap in [('',24),(r'\setstretch{1}',14.5),(r'\onehalfspacing',18),(r'\doublespacing',24)]:
            with self.subTest(command=command):
                main = self.main.replace(r'\begin',command+'\r\n'+r'\begin') if command else self.main
                page, = self.render(main,self.part)['pages']
                self.check_gap(page,main,gap)
                box, = page['comments']
                note = 'Check this.'
                start = units(self.part[:self.part.index(note)])
                self.assertEqual([box[0],box[5],box[6]],[start,start+units(note),'part.tex'])

    @unittest.skipUnless(ENGINE.is_file(),'run experiments/incremental/checkpoint-build.sh first')
    def test_resume_after_spacing_command_edit(self):
        session = Session()
        self.addCleanup(session.close)
        single = self.main.replace(r'\begin','\\setstretch{1}\r\n\\begin')
        self.render(single,self.part,session)
        main = single.replace('Alpha','Alpha new')
        reflow = main.replace(r'\setstretch{1}',r'\onehalfspacing')
        part = self.part.replace('First','First new')
        # A preamble edit discards the old layout. Subsequent prose edits
        # can safely resume the new session, including in an input file.
        for root,child,resume in [(main,self.part,True),(reflow,self.part,False),(reflow,part,True)]:
            with self.subTest(reflow=root==reflow,resume=resume):
                result = self.render(root,child,session)
                self.assertEqual(result['checkpoint'] is not None,resume)
                fresh = self.render(root,child)
                for key in ('pixels','mapping'):
                    self.assertEqual([p[key] for p in result['pages']],
                                     [p[key] for p in fresh['pages']])
