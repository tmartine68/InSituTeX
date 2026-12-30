import unittest

from prose import (MarkedRange, TextRun, align_page, body_files, citation_space, literals,
                   same_glyph, same_ligature_tail, tag, tagged_files, verified_hits)


class ProjectProse(unittest.TestCase):
    def test_unrelated_hyphen_keeps_only_verified_page_edges(self):
        def glyph(c,x,y=0):
            return ((0,0,0),ord(c),ord(c),x,y,(x,y,x+5,y+8),'font',(1,0),0)
        start = [glyph(c,i*5) for i,c in enumerate('Caption')]
        end = [glyph(c,i*5,10) for i,c in enumerate('after')]
        tagged = start+end
        clean = start+[glyph('-',35)]+end
        self.assertEqual(align_page(tagged,clean),start[:-1]+[None]*2+end[1:])
        self.assertEqual(align_page(clean,tagged),start[:-1]+[None]*3+end[1:])
        self.assertEqual(align_page(tagged,tagged+end),[None]*len(tagged))
        # Repeated text at different positions cannot rescue an intervening run.
        moved = [glyph(c,i*5,20) for i,c in enumerate('after')]
        self.assertEqual(align_page(tagged,start+[glyph('-',35)]+moved),
                         start[:-1]+[None]*(1+len(end)))

    def test_scope_and_offsets(self):
        main = ('\\input{setup}\r\n\\begin{document}\r\n% 😀 hidden\r\n'
                'Literal text $math$ \\cite{key} \\emph{words}\r\n'
                '\\input{child}\r\n\\end{document}\r\nIgnored')
        files = {'main.tex':main.encode(), 'setup.tex':b'Preamble',
                 'child.tex':b'Literal text\n\\input{main}'}
        runs = {}
        for name,source in body_files('main.tex',files):
            tag(source,name,name=='main.tex',runs)
        self.assertEqual(list(runs.values()),[
            TextRun('main.tex',main.index('Literal')+1,'Literal text',True),
            MarkedRange('citations','main.tex',main.index('\\cite')+1,main.index('\\cite')+11),
            TextRun('main.tex',main.index('words')+1,'words',False),
            TextRun('child.tex',0,'Literal text',True)])

    def test_equation_insertion_scope_and_following_prose(self):
        source = r"""\section{Heading}
\noindent Text \(x\) after inline.
\[
x
\]
After display.
\begin{equation}
x\label{eq:x}
\end{equation}
After numbered.
\begin{tabular}{l}Cell\\\end{tabular}
"""
        records = {}
        tag(source,'part.tex',False,records)
        self.assertEqual([(r.text,r.body) for r in records.values() if isinstance(r,TextRun)],[
            ('Heading',False),('Text',True),('after inline.',True),('After display.',True),
            ('After numbered.',True),('Cell',False)])

    def test_rejected_runs(self):
        for text in ['echoecho','ech','ehco','echoX']:
            glyphs = [(0,c,(0,0,2,5)) for c in text]
            self.assertFalse(verified_hits(TextRun('child.tex',12,'echo',True),glyphs))

    def test_first_words_after_multiline_displays(self):
        for env in ('align','align*','alignat','flalign*','gather','multline','displaymath'):
            source = '\\begin{'+env+'}\nHidden\n\\end{'+env+'}\r\nFirst words $x$ after.'
            records = {}
            tag(source,'part.tex',False,records)
            self.assertEqual([r.text for r in records.values()],['First words','after.'],env)
            self.assertEqual([source[a:b] for a,b in literals(source,False)],['First words','after.'])
        self.assertEqual(list(literals(r'\begin{custom}Hidden\end{custom}Argument',False)),[])

    def test_only_literal_citations(self):
        source = (r'\newcommand{\mycite}{\cite{hidden}}'+'\n'+
                  r'\nocite{all} % \cite{comment}'+'\n'+
                  r'\custom{\cite{unknown}} $\cite{math}$ \cite{\macro} '
                  r'\verb|\cite{example}|'+ '\r\n% 😀\r\n'+
                  r'\citep*[see][p.~3]{one, two} and \citet{three}')
        runs = {}
        tag(source,'child.tex',False,runs)
        self.assertEqual([v for k,v in runs.items() if isinstance(k,int)],[
            MarkedRange('citations','child.tex',source.index(r'\citep')+1,source.index(' and ')+1),
            MarkedRange('citations','child.tex',source.index(r'\citet')+1,len(source)+1)])
        self.assertFalse(any(source[a:b].startswith('\\') for a,b in literals(source,False)))

    def test_citenum_takes_only_literal_keys(self):
        source = (r'\citenumber{extra} \citenum*{star} \citenum[see]{note} '
                  r'\citenum{\macro} % \citenum{hidden}'+'\n'+
                  r'Ref.~\citenum {one, two}, followed by text.')
        records = {}
        tagged = tag(source,'part.tex',False,records,natmove=True)
        command = r'\citenum {one, two}'
        at = source.index(command)
        self.assertEqual([v for v in records.values() if isinstance(v,MarkedRange)],
                         [MarkedRange('citations','part.tex',at,at+len(command))])
        self.assertIn('~'+command+r'\special',tagged)

    def test_generated_hyphen_and_ligature(self):
        glyphs = [(0,c,(0,0,2,5)) for c in 'of-']
        glyphs += [(0,c,(0,10,2,15)) for c in 'ﬁce']
        hits = verified_hits(TextRun('child.tex',12,'office',True),glyphs)
        self.assertEqual([(h[0],h[7:]) for _,h in hits],
                         [(12,[]),(13,[]),(14,[16]),(16,[]),(17,[])])
        self.assertFalse(verified_hits(TextRun('child.tex',12,'offlce',True),glyphs))

    def test_ligature_roundoff_is_only_for_zero_width_components(self):
        def component(x,gid=-1,width=0):
            return ((0,0,0),ord('i'),gid,x,1,(x,1,x+width,10),'font',(1,0),0)
        self.assertTrue(same_glyph(component(50.001),component(50)))
        self.assertFalse(same_glyph(component(50.01),component(50)))
        self.assertFalse(same_glyph(component(50.001,4),component(50,4)))
        self.assertFalse(same_glyph(component(50.001,width=1),component(50)))

    def test_ligature_tail_must_share_its_verified_ink_origin(self):
        def glyph(c,x,gid=-1,width=0,seq=1):
            return ((0,0,0),ord(c),gid,x,1,(x,1,x+width,10),'font',(1,0),seq)
        for head in ('f','ﬀ'):
            clean = [glyph(head,50,125,5),glyph('i',50)]
            probe = [glyph(head,50.011,125,5,4),glyph('i',50.011,seq=4)]
            self.assertFalse(same_glyph(probe[1],clean[1]))
            self.assertTrue(same_ligature_tail(probe,clean,1))
            for bad in ([None,clean[1]], [clean[0],glyph('i',50.001)],
                        [clean[0],glyph('i',50,seq=2)], [clean[0],glyph('i',50,width=1)],
                        [clean[0],glyph('l',50)], [glyph(head,50,126,5),clean[1]],
                        [glyph(head,51,125,5),glyph('i',51)]):
                self.assertFalse(same_ligature_tail(probe,bad,1))
        three = [glyph('f',50,123,5),glyph('f',50),glyph('i',50)]
        self.assertTrue(same_ligature_tail(three,three,2))
        unrelated = [glyph('x',50,123,5),glyph('i',50)]
        self.assertFalse(same_ligature_tail(unrelated,unrelated,1))

    def test_citation_markers_preserve_original_boundaries(self):
        root = rb'\documentclass{article}\input{pre}\begin{document}\input{part}\end{document}'
        source = '% 😀\r\nWord \r\n  \\cite{a}.,  Next.\\cite{b}:End'
        files = {'main.tex':root,'pre.tex':rb'\usepackage{natbib,natmove}','part.tex':source.encode()}
        tagged,records = tagged_files('main.tex',files)
        probe = tagged['part.tex'].decode()
        self.assertIn(' \r\n  \\cite{a}.,\\special',probe)
        self.assertIn(r'\cite{b}:\special',probe)
        for r in records.values():
            start = r.start-1
            if isinstance(r,TextRun):
                self.assertEqual(source[start:start+len(r.text)],r.text)
            else:
                self.assertIn(source[start:r.end-1],(r'\cite{a}',r'\cite{b}'))
        self.assertEqual([r.text for r in records.values() if isinstance(r,TextRun)],
                         ['Word','Next.','End'])
        self.assertEqual(files['part.tex'],source.encode())
        files['pre.tex'] = rb'% \usepackage{natmove}'
        _,regular = tagged_files('main.tex',files)
        self.assertIn('.,  Next.',[r.text for r in regular.values() if isinstance(r,TextRun)])
        for gap in ('% comment\r\n','\n\n','\r\n\r\n',r'\~'):
            self.assertEqual(citation_space(gap),len(gap))
