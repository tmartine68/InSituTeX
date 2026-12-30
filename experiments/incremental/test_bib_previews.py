"""Real XeLaTeX bibliography crops, including the incremental BibTeX path."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import pymupdf

from bibliography import prepare, tex_pass
from bib_previews import bibliography_page, bibliography_regions, tag_bibliography
from checkpoint import ENGINE, Session
from page_cache import PageKeys
from project import render_project
from prose import same_glyph, trace


REFS = br"""@article{a:1, author={Curie, Marie}, title={First result},
 journal={Research}, year={1903}}
@book{other, author={Bell, Jane}, title={Second result},
 publisher={House}, year={2021}}
"""
ARTICLE = br"""\documentclass{article}
\begin{document}
One result \cite{a:1,other}.
\bibliographystyle{plain}
\bibliography{refs}
\end{document}
"""


class BibPreviews(unittest.TestCase):
    def compile(self, source, probe=None):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name)
        files = {'paper.tex':source,'refs.bib':REFS}
        for name,raw in files.items():
            (folder/name).write_bytes(raw)
        prepare(folder,'paper.tex',files)
        tex_pass(folder,'paper.tex',pdf=True)
        (folder/'paper.pdf').rename(folder/'clean.pdf')
        (folder/'paper.tex').write_bytes(tag_bibliography(probe or source))
        tex_pass(folder,'paper.tex',pdf=True)
        clean = pymupdf.open(folder/'clean.pdf')
        tagged = pymupdf.open(folder/'paper.pdf')
        self.addCleanup(clean.close)
        self.addCleanup(tagged.close)
        self.assertNotIn(b'InSituTeXBib',clean[-1].read_contents())
        if not probe:
            self.assertEqual(len(clean),len(tagged))
            for a,b in zip(clean,tagged):
                # Inserting a diagnostic path restarts the PDF text matrix.
                # Compare glyph positions before antialiasing rounds them.
                original,actual = list(trace(a)),list(trace(b))
                self.assertEqual(len(original),len(actual))
                self.assertTrue(all(same_glyph(g,h) for g,h in zip(actual,original)))
        return clean,tagged

    def text(self, pdf, regions, key):
        [(page,x,y,right,bottom)] = regions[key]
        return pdf[page].get_text(clip=(x-1,y-1,right+1,bottom+1))

    def test_manual_hyperref_and_repeated_content(self):
        src = br"""\documentclass{article}
% \begin{document}
\usepackage{hyperref}
\begin{document}
Cited \cite{a:1,b_2}.
\newpage
\begin{thebibliography}{2}
\bibitem[One]{a:1} Shared text and \emph{journal}.
\bibitem[Two]{b_2} Shared text and \emph{journal}.
\end{thebibliography}
Trailing paragraph.
\end{document}
"""
        clean,tagged = self.compile(src)
        crops = bibliography_regions(clean,tagged)
        self.assertEqual(set(crops),{'a:1','b_2'})
        for key,label in [('a:1','One'),('b_2','Two')]:
            self.assertEqual(crops[key][0][0],1)
            self.assertEqual(self.text(clean,crops,key).strip(),'['+label+'] Shared text and journal.')
        with patch.object(pymupdf.Page,'read_contents',side_effect=AssertionError('no markers')):
            self.assertEqual(bibliography_page(tagged[0],[],[],tagged[0].get_bboxlog()),[])

    def test_split_across_pages_and_columns(self):
        for mode in (b'',b'twocolumn'):
            source = br"""\documentclass["""+mode+br"""]{article}
\usepackage{hyperref}
\pagestyle{myheadings}
\markboth{Excluded Header}{Excluded Header}
\setlength{\textheight}{130pt}
\begin{document}
One \cite{foo,bar,baz} sentence.\footnote{Excluded Footnote}
\begin{thebibliography}{3}
\bibitem{foo} Neighboring entry.
\bibitem{bar} SPLIT. """+b'More words to check for a long paragraph of bibliography lines. '*9+br"""TO END.
\bibitem{baz} Last reference.
\end{thebibliography}
\end{document}
"""
            clean,tagged = self.compile(source)
            pieces = bibliography_regions(clean,tagged)['bar']
            self.assertEqual([box[0] for box in pieces],[0,0 if mode else 1])
            text = ' '.join(self.text(clean,{'bar':[box]},'bar') for box in pieces)
            self.assertIn('SPLIT.',text)
            self.assertIn('TO END.',text)
            self.assertNotRegex(text,r'Excluded|Neighboring|Last reference')

    def test_plain_and_natbib_sort_order(self):
        natbib = ARTICLE.replace(br'\begin{document}',br'\usepackage{natbib}\usepackage{hyperref}\begin{document}')
        for src in (ARTICLE,natbib.replace(b'{plain}',b'{plainnat}')):
            clean,tagged = self.compile(src)
            crops = bibliography_regions(clean,tagged)
            self.assertEqual(set(crops),{'a:1','other'})
            self.assertLess(crops['other'][0][2],crops['a:1'][0][2])
            self.assertIn('Curie',self.text(clean,crops,'a:1'))
            self.assertIn('Bell',self.text(clean,crops,'other'))

    def check_citenum(self, preamble, style=''):
        # No regular \cite commands. A bare \citenum must enable the
        # bibliography pass on its own, including in a nested source file.
        prior = ['key'+str(i) for i in range(28)]
        refs = REFS.decode()+''.join(
            '@book{%s,author={Writer},title={Example},publisher={House},year={%s}}\n'%(key,1950+i)
            for i,key in enumerate(prior))
        root = '\n'.join([preamble,r'\begin{document}',
            r'\nocite{'+','.join(prior+['a:1','other'])+'}',
            r'Opening.\newpage Second.\newpage Third.\newpage',
            r'\input{sections/results}',r'\newpage',style,r'\bibliography{refs}',r'\end{document}'])
        name = 'sections/results.tex'
        source = '% 🧪\r\n'+r'See Ref.~\citenum{a:1}. Further results.'
        project = dict(root='paper.tex',active=name,files={'paper.tex':root,name:source,'refs.bib':refs})
        session = Session()
        self.addCleanup(session.close)

        def printed(page,box):
            # Use the clean page's search geometry as an independent check
            # of which printed characters actually lie inside a hover box.
            x,y,right,bottom = box
            return ''.join(c for text,top,base,edges in page['search'] if y<(top+base)/2<bottom
                           for c,a,b in zip(text,edges[::2],edges[1::2]) if x<(a+b)/2<right)

        for key,number,author in [('a:1','29','Curie'),('other','30','Bell')]:
            part = source.replace('a:1',key)
            result = render_project(project,part,session=session)
            if key=='other' and ENGINE.is_file():
                self.assertTrue(result['checkpoint']['citation'])
                self.assertEqual(result['checkpoint']['passes'],1)
            page = result['pages'][3]
            target, = page['citations']
            start = part.index(r'\citenum')+1  # Supplementary character counts twice in UTF-16.
            stop = start+len(r'\citenum{'+key+'}')
            self.assertEqual((target[0],target[5],target[6]),(start,stop,name))
            self.assertEqual(printed(page,target[1:5]),number)
            hits = {h[0] for h in page['hits'] if h[5]==name}
            self.assertTrue(hits.isdisjoint(range(start,stop)))
            self.assertIn(stop,hits)  # The following period remains ordinary, editable text.
            crop, = [printed(p,box) for p in result['pages'] for k,*box in p['bibliography'] if k==key]
            self.assertIn(number,crop)
            self.assertIn(author,crop)

    def test_natbib_citenum_in_included_source(self):
        self.check_citenum(r'\documentclass{article}\usepackage[numbers]{natbib}\usepackage{hyperref}',
                           r'\bibliographystyle{unsrtnat}')

    def test_acs_citenum_in_included_source(self):
        if not shutil.which('kpsewhich') or subprocess.run(
                ['kpsewhich','achemso.cls'],stdout=subprocess.DEVNULL).returncode:
            self.skipTest('requires the achemso class')
        self.check_citenum(r"""\documentclass[journal=jctcce,manuscript=article,layout=onecolumn]{achemso}
\title{Synthetic Test}
\author{Academic Author}
\affiliation{Example Laboratory}
\email{test@example.org}""")

    def test_failed_preview_probe_keeps_editing_and_citation_picker(self):
        # A document command collides with a private diagnostic definition.
        source = ARTICLE.decode().replace(r'\begin{document}',
            r'\newcommand{\ISXBibKey}{occupied}\begin{document}')
        project = dict(root='paper.tex',active='paper.tex',
                       files={'paper.tex':source,'refs.bib':REFS.decode()})
        page, = render_project(project,source)['pages']
        self.assertTrue(any(h[0]==source.index('One result') for h in page['hits']))
        self.assertEqual(page['citations'][0][0],source.index(r'\cite'))
        self.assertFalse(page['bibliography'])

    def test_acs_mcitethebibliography(self):
        if not shutil.which('kpsewhich') or subprocess.run(
                ['kpsewhich','achemso.cls'],stdout=subprocess.DEVNULL).returncode:
            self.skipTest('requires the achemso class')
        clean,tagged = self.compile(br"""\documentclass[journal=jacsat]{achemso}
\title{Synthetic Test}
\author{Academic Author}
\affiliation{Example Laboratory}
\email{test@example.org}
\begin{document}
One result \cite{a:1,other}.
\bibliography{refs}
\end{document}
""")
        crops = bibliography_regions(clean,tagged)
        self.assertIn('(1) Curie',self.text(clean,crops,'a:1'))
        self.assertIn('(2) Bell',self.text(clean,crops,'other'))

    def test_duplicate_keys_stale_glyphs_and_changed_key_cache(self):
        src = br"""\documentclass{article}
\begin{document}
\begin{thebibliography}{2}
\bibitem{one} Example.
\bibitem{two} Another.
\end{thebibliography}
\end{document}
"""
        clean,tagged = self.compile(src)
        renamed = src.replace(b'{two}',b'{one}')
        same,dup = self.compile(renamed)
        self.assertEqual(clean[0].get_pixmap().samples,same[0].get_pixmap().samples)
        self.assertNotEqual(PageKeys(tagged).key(tagged[0]),PageKeys(dup).key(dup[0]))
        self.assertFalse(bibliography_regions(same,dup))
        clean,stale = self.compile(src,src.replace(b'Example',b'Changed'))
        self.assertNotIn('one',bibliography_regions(clean,stale))
        self.assertFalse(bibliography_regions(clean,clean))

    @unittest.skipUnless(ENGINE.is_file(),'build the checkpoint engine for this test')
    def test_first_citation_then_sorted_bbl_refresh(self):
        session = Session()
        self.addCleanup(session.close)
        project = dict(root='paper.tex',active='paper.tex',
                       files={'paper.tex':ARTICLE.decode(),'refs.bib':REFS.decode()})
        template = ARTICLE.decode()
        empty = template.replace(r' \cite{a:1,other}','')
        render_project(project,empty,session=session)
        with patch('project.stock',side_effect=AssertionError('unexpected stock compile')):
            for src,keys in [(template.replace(',other',''),{'a:1'}),
                             (template,{'a:1','other'}),(empty,set())]:
                result = render_project(project,src,session=session)
                self.assertEqual(result['checkpoint']['passes'],3)
                boxes = [row for p in result['pages'] for row in p['bibliography']]
                self.assertEqual({row[0] for row in boxes},keys)
                self.assertTrue(all(x<right and y<bottom for _,x,y,right,bottom in boxes))
