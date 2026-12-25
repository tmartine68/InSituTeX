"""Only the text of the displayed title and heading belongs to the editor."""
import unittest

from bridge import MAIN, fresh
from equations import units
from project import render_project
from prose import literal_ranges


HEADINGS = r"""\section[Short]{Long Heading}\label{sec:first}
\subsection [Brief] {Second Heading} \label{sec:sub-2} % keep
\section*{Another Heading}
"""


class HeadingMapping(unittest.TestCase):
    def test_preamble_scope(self):
        source = r"""\documentclass{article}
% \title{Comment}
\newcommand{\foo}{
  \title{Nested}
}
\def\title{Definition}
\author{Byline}
\hypersetup{pdftitle={Metadata}}
\title{Actual \emph{Title} with $x$}
\date{Date}
\begin{document}
\maketitle
""" + HEADINGS + r'\end{document}'
        self.assertEqual([(source[a:b],scope) for a,b,scope in literal_ranges(source,True,False)],[
            ('Actual','field'),('Title','field'),('with','field'),
            ('Long Heading','field'),('Second Heading','field'),('Another Heading','field')])

    def test_project_title_and_child_headings(self):
        source = r"""\documentclass{article}
\usepackage{titlesec,hyperref}
% 🧪
\title{Long Heading}
\author{Byline}
\date{}
\begin{document}
\maketitle
\input{chapter}
\end{document}
""".replace('\n','\r\n')
        child = '% 🧪\r\n'+HEADINGS.replace('\n','\r\n')
        files = {MAIN:source,'chapter.tex':child}
        project = dict(root=MAIN,active=MAIN,files=files)
        pages = render_project(project,source)['pages']
        expected = set()
        for name,words in [(MAIN,['Long Heading']),('chapter.tex',['Long Heading','Second Heading','Another Heading'])]:
            for word in words:
                start = units(files[name][:files[name].index(word)])
                expected.update((name,start+i,0) for i,c in enumerate(word) if c!=' ')
        self.assertEqual({(h[5],h[0],h[6]) for p in pages for h in p['hits']},expected)

    def test_standalone_trailing_labels(self):
        source = '\\documentclass{article}\n\\begin{document}\n'+HEADINGS+'\\end{document}\n'
        page = fresh(source,geometry=True)
        self.assertEqual(page.digest,fresh(source,original=True).digest)
        expected = {source.index(word)+i for word in ('Long Heading','Second Heading','Another Heading')
                    for i,c in enumerate(word) if c!=' '}
        self.assertEqual({h.byte for h in page.check({MAIN:source.encode()})},expected)
