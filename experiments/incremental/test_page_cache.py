"""Only identical PDF dependencies may share page extraction and glyph traces."""
import unittest

import pymupdf

from checkpoint import Session
from page_cache import PageKeys, Revision
from prose import TextRun, run_hits, verified_hits


class Dependencies(unittest.TestCase):
    def setUp(self):
        self.doc = pymupdf.open()
        self.addCleanup(self.doc.close)
        self.doc.new_page().insert_text((100,100),'Same words')
        self.doc.new_page().insert_text((100,100),'Same words')
        self.page = self.doc[0]
        self.content = self.page.read_contents()

    def key(self):
        result = PageKeys(self.doc).key(self.page)
        self.assertIsNotNone(result)
        return result

    def test_new_font_mapping_invalidates_identical_page_stream(self):
        font = self.page.get_fonts()[0][0]
        cmap = self.doc.get_new_xref()
        self.doc.update_object(cmap,'<<>>')
        self.doc.update_stream(cmap,b'first')
        self.doc.xref_set_key(font,'ToUnicode',f'{cmap} 0 R')
        before = self.key()
        self.doc.update_stream(cmap,b'other')
        self.assertEqual(self.page.read_contents(),self.content)
        self.assertNotEqual(before,self.key())

    def test_inherited_boxes_and_unrelated_siblings(self):
        before = self.key()
        self.doc[1].insert_text((100,200),'Other page')
        self.assertEqual(before,self.key())
        parent = int(self.doc.xref_get_key(self.page.xref,'Parent')[1].split()[0])
        self.doc.xref_set_key(parent,'CropBox','[0 0 100 200]')
        self.assertNotEqual(before,self.key())

    def test_image_stream_and_rotation(self):
        pix = pymupdf.Pixmap(pymupdf.csRGB,pymupdf.IRect(0,0,20,40))
        pix.clear_with(40)
        image = self.page.insert_image((100,200,120,240),pixmap=pix)
        first = self.key()
        pix.clear_with(80)
        self.doc.update_stream(image,pix.samples)
        second = self.key()
        self.assertNotEqual(first,second)
        self.page.set_rotation(180)
        self.assertNotEqual(second,self.key())

    def test_optional_layers_disable_reuse(self):
        self.doc.add_ocg('Optional')
        self.assertIsNone(PageKeys(self.doc).key(self.page))


class Binding(unittest.TestCase):
    def test_recheck_full_run_and_both_edges(self):
        key = (137,100,103)
        old = TextRun('chapters/a.tex',7,'office',True)
        trace = [(0,'o',(1,1,2,2)),(0,'ffi',(2,1,4,2)),
                 (1,'c',(1,1,2,2)),(1,'e',(2,1,3,2))]
        cache = Revision()
        first = run_hits(key,old,trace,cache,Revision())
        self.assertEqual(first[1][1][7],11)
        new = TextRun('appendix/a.tex',99,'office',False)
        for record,glyphs in [(new,trace),(new,trace[:-1]),(new,trace+trace),
                              (new._replace(text='offices'),trace)]:
            self.assertEqual(run_hits(key,record,glyphs,Revision(),cache),
                             verified_hits(record,glyphs))
        self.assertEqual(first,verified_hits(old,trace))

    def test_session_close_drops_page_state(self):
        session = Session()
        Revision().retain(session.page_cache)
        session.close()
        self.assertEqual(session.page_cache,[])

    def test_bounded_undo_history(self):
        history = []
        for n,expected in [(100,1),(101,2),(102,2),(100_000,1),(100,1),(210_000,0)]:
            revision = Revision(characters=n)
            revision.retain(history)
            self.assertEqual(len(history),expected)
            if history:
                self.assertIs(history[0],revision)


if __name__=='__main__':
    unittest.main()
