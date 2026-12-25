import unittest

from prose import MarkedRange, TextRun, align_page, body_files, literals, tag, verified_hits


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

    def test_generated_hyphen_and_ligature(self):
        glyphs = [(0,c,(0,0,2,5)) for c in 'of-']
        glyphs += [(0,c,(0,10,2,15)) for c in 'ﬁce']
        hits = verified_hits(TextRun('child.tex',12,'office',True),glyphs)
        self.assertEqual([h[0] for _,h in hits],[12,13,16,17])
