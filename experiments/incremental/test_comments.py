import unittest

import pymupdf

from comments import Comment, comment_command, scan_comments
from equations import units
from project import render_project
from prose import PROSE, tagged_files


class CommentRanges(unittest.TestCase):
    def test_alias_only_maps_package_notes_across_the_project(self):
        copy = r'\NewCommandCopy{\InSituTodo}{\todo}'
        alias = copy+'\r\n'+r'\let\todo\InSituOriginalTodo'
        self.assertEqual(comment_command(copy),r'\todo')
        self.assertEqual(comment_command('% '+alias+'\r\n\\begin{document}'+alias),r'\todo')
        root = ('\\documentclass{article}\r\n\\usepackage{todonotes}\r\n'+alias+
                '\r\n\\begin{document}\\input{parts/a}\\input{parts/b}\\end{document}')
        old = r'\todo[key]{Old}'
        files = {'main.tex':root.encode(), 'parts/a.tex':old.encode(),
                 'parts/b.tex':('% 🧪\r\n'+r'\InSituTodo[inline]{New}').encode()}
        tagged,records = tagged_files('main.tex',files)
        self.assertEqual(tagged['parts/a.tex'],files['parts/a.tex'])
        self.assertNotEqual(tagged['parts/b.tex'],files['parts/b.tex'])
        self.assertEqual(len(records),1)
        for nested in (old,r'\InSituTodo{nested}'):
            text = r'\InSituTodo{Outer '+nested+'}'
            self.assertFalse(list(scan_comments(text,False,command=comment_command(root))))

    def test_nested_body_options_whitespace_and_comments(self):
        prefix = ('% 🧪\r\n'+r'\begin{document}\todo % ]'+'\r\n'+
                  r' [inline,author={A ] B},color=blue!10] % ignored {'+'\r\n {')
        body = r'Check \textbf{nested \emph{text}} and $x^{2}$, \{braces\}, 5\% % }'+'\r\nnext'
        source = prefix+body+r'}\end{document}'
        self.assertEqual(list(scan_comments(source,True)),
                         [Comment(prefix.index(r'\todo'),len(prefix),len(prefix+body))])

    def test_reject_ambiguous_and_nonliteral_commands(self):
        source = r"""\todo{preamble}
\begin{document}
% \todo{comment}
\def\example{\todo{definition}}
\newcommand{\demo}[1][\todo{default}]{#1}
\custom[\todo{option}]{\todo{argument}}
\string\todo{quoted} \\todo{escaped} \todonotes{not the command}
\verb|\todo{verbatim}|
\begin{verbatim}
{ \todo{example}
\end{verbatim}
\iffalse \todo{branch}\else \todo{other branch}\fi
$\todo{math}$ \[\todo{display}\]
\todo{nested \todo{inner}} \todo\notliteral
\begin{itemize}\item \todo{item}\end{itemize}
\todo{first}\todo[inline]{second}
\end{document}
\todo{after}"""
        self.assertEqual([source[f.start:f.end] for f in scan_comments(source,True,PROSE)],
                         ['item','first','second'])
        for text in (r'\todo{oops',r'\todo[inline{body}',r'\todo\foo',r'\todo[author={oops]{body}'):
            self.assertFalse(list(scan_comments(text,False)))


class CommentRendering(unittest.TestCase):
    def test_margin_and_inline_duplicates_and_clean_frames(self):
        body = r'Review \emph{this}.'
        note = r'\todo{'+body+'}'
        inline = r'\todo[inline,author={Ada},color=green!10]{'+body+'}'
        main = (r'\documentclass{article}\usepackage{todonotes}'+'\r\n% 🧪\r\n'
                r'\begin{document}\listoftodos\par Before '+note+r' after.'
                r'\clearpage\input{part}\end{document}')
        part = '% 🧪\r\n'+inline+'\r\nSecond page.'
        project = dict(root='main.tex',active='part.tex',files={'main.tex':main,'part.tex':part})
        pages = render_project(project,part)['pages']
        self.assertEqual(len(pages),2)
        with pymupdf.open(stream=render_project(project,part,pdf=True)) as doc:
            for i,(file,source,command) in enumerate([('main.tex',main,note),('part.tex',part,inline)]):
                page = pages[i]
                self.assertEqual(len(page['comments']),1)
                box = page['comments'][0]
                start = units(source[:source.index(body)])
                command_start = units(source[:source.index(command)])
                self.assertEqual([box[0],*box[5:]],
                                 [start,start+units(body),file,command_start,command_start+units(command)])
                # The map covers the painted note itself, including whitespace,
                # and never the generated entry in the list of todos.
                frames = [[round(x,2) for x in r] for kind,r in doc[i].get_bboxlog() if kind=='fill-path']
                self.assertIn(box[1:5],frames)
                self.assertFalse(any(command_start<=hit[0]<box[8] for hit in page['hits']))
        offsets = {h[0] for h in pages[0]['hits']}
        for word in ('Before','after'):
            self.assertIn(units(main[:main.index(word)]),offsets)
        project['previous'] = [dict(pixels=p['pixels'],mapping=p['mapping']) for p in pages]
        shifted = render_project(project,'% 😀\r\n'+part)['pages']
        self.assertNotIn('comments',shifted[0])
        self.assertNotIn('image',shifted[1])
        self.assertEqual(shifted[1]['comments'][0][7],pages[1]['comments'][0][7]+units('% 😀\r\n'))

    def test_hidden_notes_repeated_expansion_and_empty_frame(self):
        main = r"""\documentclass{article}
\usepackage{todonotes}
\begin{document}
\input{part}
\input{part}
Hidden \todo[disable]{Not visible.}
Empty \todo[inline]{}
\end{document}"""
        project = dict(root='main.tex',active='main.tex',
                       files={'main.tex':main,'part.tex':r'\todo[inline]{Repeated.}'})
        boxes = [b for p in render_project(project,main)['pages'] for b in p['comments']]
        start = main.index(r'\todo[inline]')
        self.assertEqual([(b[6],b[7],b[8]) for b in boxes],
                         [('main.tex',start,start+len(r'\todo[inline]{}'))])

    def test_unrelated_macros_are_not_notes(self):
        for preamble in (r'\newcommand{\todo}[1]{\fbox{#1}}',
                         r'\usepackage{todonotes}\renewcommand{\todo}[1]{#1}'):
            main = (r'\documentclass{article}'+preamble+
                    r'\begin{document}Before \todo{Review} after.\end{document}')
            project = dict(root='main.tex',active='main.tex',files={'main.tex':main})
            page = render_project(project,main)['pages'][0]
            self.assertEqual(page['comments'],[])
            self.assertTrue(page['hits'])
