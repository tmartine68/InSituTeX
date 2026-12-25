"""Build the isolated target first. Run this file from the repository root."""
import re
import unittest
from bridge import MAIN, ROOT, fresh, session, resolve

FIXTURE = (ROOT/'experiments/mapping.tex').read_text()


def same(a,b):
    return a.digest==b.digest and a.records==b.records


class EngineTest(unittest.TestCase):
    def test_direct_glyphs_and_rollback(self):
        raw = FIXTURE.encode()
        with session(FIXTURE,geometry=True) as e:
            first = e.initial
            self.assertEqual(first.digest,fresh(FIXTURE,original=True).digest)
            hits = first.check({MAIN:raw})
            offsets = {g.byte for g in hits}
            for word in [b'Generated',b'office',b'internationalization',b'x^2']:
                pos = raw.index(word)
                self.assertFalse(offsets.intersection(range(pos,pos+len(word))))
            self.assertIn(raw.index(b'Repeated'),offsets)
            second = raw.rindex(b'Repeated')
            target = next(g for g in hits if g.byte==second)
            self.assertNotEqual(target.baseline,next(g for g in hits if g.byte==raw.index(b'Repeated')).baseline)
            with self.assertRaises(ValueError):
                target.splice('other.tex',raw,b'Z')
            with self.assertRaises(ValueError):
                target.splice(MAIN,b' '+raw,b'Z')
            changed = target.splice(MAIN,raw,b'Updated R')
            self.assertEqual(changed,raw[:second]+b'Updated '+raw[second:])
            ref = fresh(changed.decode())
            e.change(second,1,'Updated R')
            page = e.wait(0,lambda r:r.digest!=first.digest)
            self.assertTrue(same(page,ref))
            self.assertIn(second+8,{g.byte for g in page.check({MAIN:changed})})
            e.change(second,8,'')
            self.assertTrue(same(first,e.wait(0,lambda r:r.digest!=page.digest)))
            # Source line shift, identical visible page. A raster change is not a revision fence.
            prefix = b'% shift\n'
            shifted = raw[:second]+prefix+raw[second:]
            e.change(second,0,prefix.decode())
            page = e.wait(0,lambda r:r.records and r.records!=first.records)
            self.assertEqual(first.digest,page.digest)
            self.assertTrue(same(page,fresh(shifted.decode())))
            self.assertIn(second+len(prefix),{g.byte for g in page.check({MAIN:shifted})})
            self.assertFalse(resolve(first.records*2,first.files,{MAIN:raw}))

    def test_include_and_identical_prose(self):
        src=FIXTURE.replace('Repeated words.',r'\input{part.tex}',1)
        part='Repeated words.\n'
        with session(src,geometry=True,extras={'part.tex':part}) as e:
            data={MAIN:src.encode(),'part.tex':part.encode()}
            hits=e.initial.check(data)
            self.assertEqual({g.file for g in hits if g.value==ord('R')},{MAIN,'part.tex'})
            e.change(0,1,'Z',file='part.tex')
            page=e.wait(0,lambda r:r.digest!=e.initial.digest)
            edited='Z'+part[1:]
            self.assertTrue(same(page,fresh(src,extras={'part.tex':edited})))
            data['part.tex']=edited.encode()
            self.assertTrue(any(g.file=='part.tex' and g.byte==0 and g.value==90
                                for g in page.check(data)))

    def test_error_recovery(self):
        offset=FIXTURE.encode().rindex(b'Repeated')
        bad=r'\BadCommand{}'
        with session(FIXTURE) as e:
            e.change(offset,1,bad)
            e.wait(0,diagnostic=True)
            e.change(offset,len(bad),'R')
            self.assertTrue(same(e.initial,e.wait(0,lambda p:same(p,e.initial))))

    def test_earlier_page_invalidates_later_origins(self):
        src = ('\\documentclass{article}\n\\begin{document}\nFirst paragraph.\n'
               '\\newpage\nSecond paragraph.\n\\end{document}\n')
        pos = src.index('First')
        edited = src[:pos]+'% shift\n'+src[pos:]
        with session(src,page=1,geometry=True) as e:
            e.change(pos,0,'% shift\n')
            page = e.wait(1,lambda r:r.records and r.records!=e.initial.records)
            self.assertEqual(page.digest,e.initial.digest)
            self.assertTrue(same(page,fresh(edited,page=1)))
            hits = page.check({MAIN:edited.encode()})
            self.assertEqual(hits[0].byte,edited.index('Second'))

    def test_heading_tokens(self):
        src = (ROOT/'latex-word-prototype/sample.tex').read_text().replace(
            r'\section{Results}', r'''\section{Results}
\subsection*{Results}
\subsubsection[Short]{More Words} % keep
\section{A \textit{nested} heading}''')
        raw = src.encode()
        with session(src,geometry=True) as engine:
            page = engine.initial
            self.assertEqual(page.digest,fresh(src,original=True).digest)
            offsets = {g.byte for g in page.check({MAIN:raw})}
            for text in [b'Machine Learned Hamiltonians',b'A demonstration manuscript',b'Introduction',b'Results',b'More Words']:
                for match in re.finditer(text,raw):
                    a,b = match.span()
                    self.assertTrue(all(i in offsets for i in range(a,b) if raw[i]!=32))
                    self.assertFalse({a-1,b} & offsets)
            for text in [b'Short',b'nested',b'heading',b'author',b'section']:
                a = raw.index(text)
                self.assertFalse(offsets.intersection(range(a,a+len(text))))
            for word in [b'Machine',b'demonstration',b'Results']:
                a = raw.rindex(word)
                raw = raw[:a]+b'New '+raw[a:]
                engine.change(a,0,'New ')
                page = engine.wait(0,lambda p:p.digest!=page.digest)
                self.assertTrue(same(page,fresh(raw.decode())))
                self.assertTrue(set(range(a,a+3)) <= {g.byte for g in page.check({MAIN:raw})})

    def test_author_boundaries(self):
        source = (ROOT/'latex-word-prototype/sample.tex').read_text()
        for name,editable in [('Jane A. Doe',True),(r'Jane Doe\thanks{Note}',False)]:
            raw = source.replace('A demonstration manuscript',name).encode()
            page = fresh(raw.decode(),geometry=True)
            offsets = {g.byte for g in page.check({MAIN:raw})}
            a = raw.index(name.encode())
            expected = {a+i for i,c in enumerate(name) if c!=' '} if editable else set()
            self.assertEqual(offsets.intersection(range(a-1,a+len(name)+1)),expected)

    def test_multiline_authors(self):
        fixture = (ROOT/'experiments/incremental/authors.tex').read_text()
        for indent in ['  ', '\u00a0 ']:
            src = fixture.replace('  ',indent)
            raw = src.encode()
            with session(src,geometry=True) as engine:
                page = engine.initial
                self.assertEqual(page.digest,fresh(src,original=True).digest)
                offsets = {g.byte for g in page.check({MAIN:raw})}
                a,b = raw.index(rb'\author'),raw.index(rb'\date')
                expected = set()
                for label in [b'First Author', b'Second Author', b'Department of Chemistry',
                              b'Department of Physics', b'University A', b'University B',
                              b'first@university.edu', b'second@university.edu']:
                    expected.update(raw.index(label)+i for i,c in enumerate(label) if c!=32)
                self.assertEqual(offsets.intersection(range(a,b)),expected)
                for old,new in [(b'first@university.edu','a.b+lab@uni-test.edu'),
                                (b'second@university.edu','new@lab.edu'),
                                (b'Second Author','Bea Doe'),(b'First Author','Alex Doe')]:
                    at = raw.index(old)
                    engine.change(at,len(old),new)
                    raw = raw.replace(old,new.encode())
                    page = engine.wait(0,lambda p:p.digest!=page.digest)
                    self.assertTrue(same(page,fresh(raw.decode())))
                    self.assertIn(at,{g.byte for g in page.check({MAIN:raw})})

        # Replayed text from arbitrary macros is never direct prose.
        src = fixture.replace('Body text.',r'''\newcommand{\generated}{
Generated words
}
\generated''')
        offsets = {g.byte for g in fresh(src).check({MAIN:src.encode()})}
        self.assertNotIn(src.index('Generated'),offsets)

    def test_inline_typewriter(self):
        raw = (ROOT/'experiments/incremental/authors.tex').read_bytes().replace(
            b'Body text.',rb'''Contact \texttt{a+b@uni-test.edu} and \texttt{plain text}.
\texttt{a\_b@example.edu}
\texttt{A \emph{nested} command}
''')
        page = fresh(raw.decode(),geometry=True)
        offsets = {g.byte for g in page.check({MAIN:raw})}
        start = raw.index(b'Contact')
        expected = {raw.index(label)+i for label in [b'a+b@uni-test.edu',b'plain text']
                    for i,c in enumerate(label) if c!=32}
        self.assertEqual({i for i in offsets if i>=start},expected)

    def test_reflow(self):
        src=(ROOT/'latex-word-prototype/sample.tex').read_text()
        offset=src.encode().index(b'molecule')
        insert='particularly complex '*5
        changed=src.replace('molecule',insert+'molecule',1)
        with session(src,geometry=True) as e:
            hits=e.initial.check({MAIN:src.encode()})
            self.assertIn(offset,{g.byte for g in hits})
            e.change(offset,0,insert)
            page=e.wait(0,lambda r:r.digest!=e.initial.digest)
            self.assertTrue(same(page,fresh(changed)))
            self.assertEqual(page.digest,fresh(changed,original=True).digest)
            self.assertIn(offset+len(insert),{g.byte for g in page.check({MAIN:changed.encode()})})


if __name__=='__main__':
    unittest.main(verbosity=2)
