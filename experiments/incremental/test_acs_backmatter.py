"""ACS back matter is editable prose, including the first word after each heading."""
import shutil
import subprocess
import unittest

from checkpoint import ENGINE, Session, single_edit
from equations import units
from project import render_project
from prose import TextRun, tagged_files


MAIN = r"""\documentclass[
    journal=jctcce,manuscript=article,layout=onecolumn
]{achemso}
\title{Example}
\author{Test Author}
\affiliation{Example Lab}
\email{test@example.org}
\begin{document}
Our results.
\begin{acknowledgement}

First thanks.
More thanks.
\end{acknowledgement}
\input{end/notes}
\end{document}
"""
NOTES = r"""% 🧪 Preserve this comment
\begin{suppinfo}Data in Figures 1–3.

See the files in [Example Set].
\end{suppinfo}
Following prose.
""".replace('\n','\r\n')
ROOT, CHILD = 'main.tex', 'end/notes.tex'


def runs(main, child):
    _,records = tagged_files(ROOT,{ROOT:main.encode(), CHILD:child.encode()})
    return [r for r in records.values() if isinstance(r,TextRun)]


class ACSBackMatter(unittest.TestCase):
    def test_only_literal_prose_in_known_environments(self):
        example = r"""\begin{suppinfo}
First words \emph{emphasis} $hidden$ \unknown[option]{secret}.
% ignored
\begin{other}ignored\end{other}
\end{suppinfo}Following text."""
        records = runs(MAIN,example)
        body = [r.text for r in records if r.body]
        for expected in ('First thanks.', 'More thanks.', 'First words', 'Following text.'):
            self.assertIn(expected,body)
        self.assertIn('emphasis',[r.text for r in records if not r.body])
        for hidden in ('ignored','option','secret','hidden','suppinfo','acknowledgement'):
            self.assertNotIn(hidden,[r.text for r in records])
        for other in (MAIN.replace('{achemso}','{article}'),
                      MAIN.replace(r'\begin{document}',r'\renewenvironment{suppinfo}[1]{}{}\begin{document}')):
            self.assertNotIn('First words',[r.text for r in runs(other,example)])

    def test_checkpoint_scope(self):
        files = {ROOT:MAIN.encode(),CHILD:NOTES.encode()}
        for path,word in ((ROOT,b'First'),(CHILD,b'Data'),(CHILD,b'Example')):
            changed = {**files,path:files[path].replace(word,b'Edited')}
            self.assertEqual(single_edit(ROOT,files,changed),'prose')
        # A plain period after the closing bracket is part of the sentence.
        changed = {**files,CHILD:files[CHILD].replace(b'].',b']. More')}
        self.assertEqual(single_edit(ROOT,files,changed),'prose')
        self.assertEqual(single_edit(ROOT,changed,files),'prose')
        self.assertIsNone(single_edit(ROOT,files,{**files,CHILD:NOTES.replace('suppinfo','other').encode()}))

    def test_real_render_and_incremental_edits(self):
        if not ENGINE.is_file() or not shutil.which('kpsewhich') or subprocess.run(
                ['kpsewhich','achemso.cls'],stdout=subprocess.DEVNULL).returncode:
            self.skipTest('requires achemso and the checkpoint engine')
        files = {ROOT:MAIN,CHILD:NOTES}
        session = Session()
        self.addCleanup(session.close)
        project = dict(root=ROOT,active=ROOT,files=files)
        original = render_project(project,MAIN,session=session)['pages']
        # A ligature such as "fi" maps to both source letters in one box.
        hits = {(h[5],i) for p in original for h in p['hits'] if h[6]
                for i in range(h[0],h[7] if len(h)>7 else h[0]+1)}
        for path,line in ((ROOT,'First thanks.'),(ROOT,'More thanks.'),
                          (CHILD,'Data in Figures 1–3.'),(CHILD,'See the files in [Example Set].'),
                          (CHILD,'Following prose.')):
            s = files[path]
            a = units(s[:s.index(line)])
            for i,c in enumerate(line):
                if not c.isspace():
                    self.assertIn((path,a+i),hits,(line,i))
        for path,env in ((ROOT,'acknowledgement'),(CHILD,'suppinfo')):
            for token in ('\\begin{'+env+'}','\\end{'+env+'}'):
                a = units(files[path].partition(token)[0])
                self.assertTrue(all((path,a+i) not in hits for i in range(len(token))))
        for path,word,replacement in ((ROOT,'First','Edited'),(CHILD,'Data','Edited'),
                                      (CHILD,'Example','Edited'),(CHILD,'].',']. More')):
            project['active'] = path
            for text in (files[path].replace(word,replacement),files[path]):
                edited = render_project(project,text,session=session)
                self.assertIsNotNone(edited['checkpoint'])
                fresh = render_project(project,text)
                for field in ('pixels','hits'):
                    self.assertEqual([p[field] for p in edited['pages']],[p[field] for p in fresh['pages']])
                self.assertEqual(edited['pages'][0]['pixels']==original[0]['pixels'],text==files[path])
