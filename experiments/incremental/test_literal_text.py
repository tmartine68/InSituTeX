"""Literal page typing must map visible symbols to complete source tokens."""
import unittest

from checkpoint import citation_edit, prose_edit
from equations import targets, units
from project import render_project
from prose import ESCAPES, TextRun, tag, verified_hits


class LiteralMapping(unittest.TestCase):
    def test_punctuation_edit_and_math_on_the_same_line(self):
        before = b'Measured signal.'
        self.assertTrue(prose_edit(before,b'Measured (ABC: not sure) signal.',False))
        self.assertFalse(prose_edit(before,rb'Measured \% signal.',False))
        source = r'Price \$5. Check $x+1$ and \(x+2\). Literal \$ and \(y\).'
        displays,inline = targets(source)
        self.assertFalse(displays)
        self.assertEqual([source[a:b] for a,b in inline[1]],['x+1','x+2','y'])

    def test_no_partial_or_generated_escape(self):
        record = TextRun('chapter.tex',12,r'\textbackslash{}',True)
        def glyph(c):
            return (0,c,(1,1,3,6))
        for output in ('',r'\\','?',r'\ '):
            self.assertFalse(verified_hits(record,[glyph(c) for c in output]))
        self.assertEqual(verified_hits(record,[glyph('\\')]),
                         [(0,[12,1,1,3,6,'chapter.tex',1,12+len(record.text)])])
        # An astral character occupies two UTF-16 units even inside a run.
        run = TextRun('chapter.tex',12,'A🧪é',True)
        hits = verified_hits(run,[glyph(c) for c in run.text])
        self.assertEqual([(h[0],h[7:]) for _,h in hits],[(12,[]),(13,[15]),(15,[])])
        # Fonts differ in their coverage. A missing glyph cannot suppress
        # the neighboring words, or shift their original UTF-16 indices.
        records = {}
        tag('Before 🧪 after','chapter.tex',False,records)
        before,symbol,after = records.values()
        self.assertEqual((before.text,after.text,after.start),('Before','after',10))
        self.assertFalse(verified_hits(symbol,[]))

    def test_escape_scope_and_checkpoint_classification(self):
        source = r"""% \# hidden
\newcommand{\hidden}{\%}
\unknown{\$}{\&} \verb|\&|
\(\%\) $\#$ \[\$\]
\begin{verbatim}
\%
\end{verbatim}
\texttt{a\_b@example.edu} and \%"""
        records = {}
        tag(source,'child.tex',False,records)
        self.assertEqual([(r.text,r.body) for r in records.values()],
                         [('a',False),(r'\_',False),('b@example.edu',False),
                          ('and',True),(r'\%',True)])
        for token in ESCAPES:
            self.assertFalse(citation_edit(b'New',b'New'+token.encode(),False))

    def test_nested_symbols_have_only_their_outer_edges(self):
        main = r'\documentclass{article}\begin{document}\input{parts/a}\end{document}'
        tokens = [*'(ABC: not sure) "café" Ada\'s +2 / @:; !? ',*ESCAPES,*' next.']
        prefix = '% 🧪\r\n'
        text = prefix+''.join(tokens)
        project = dict(root='main.tex',active='parts/a.tex',files={'main.tex':main,'parts/a.tex':text})
        hits = [h for p in render_project(project,text)['pages'] for h in p['hits']]
        expected = []
        at = units(prefix)
        for token in tokens:
            end = at+units(token)
            if token!=' ':
                expected.append((at,'parts/a.tex',1,[end] if end>at+1 else []))
            at = end
        self.assertEqual([(h[0],h[5],h[6],h[7:]) for h in hits],expected)

    def test_standalone_author_and_typewriter_fallback(self):
        source = r"""\documentclass{article}
\author{José \& Ada \\
\texttt{first\_lab@university.edu}
\and Second Author}
\title{(Results)}
\date{}
\begin{document}
\maketitle
()
\end{document}"""
        project = dict(root='main.tex',active='main.tex',files={'main.tex':source})
        hits = [h for p in render_project(project,source)['pages'] for h in p['hits']]
        found = {h[0]:(h[7] if len(h)>7 else h[0]+1,h[6]) for h in hits}
        expected = {}
        for name in ('José',r'\&','Ada','first',r'\_','lab@university.edu',
                     'Second Author','(Results)','()'):
            start = source.index(name)
            if name in ESCAPES:
                expected[start] = (start+len(name),0)
            else:
                for i,c in enumerate(name,start):
                    if c!=' ':
                        expected[i] = (i+1,int(name=='()'))
        self.assertEqual(found,expected)
