"""The fast checkpoint path must preserve source, mapping and RGB samples."""
from hashlib import sha256
from itertools import product
import json
from random import Random
import struct
import unittest

import pymupdf

from checkpoint import _splice
from page_cache import Revision
from project import TARGETS, mapping_digest, page_png


class Rendering(unittest.TestCase):
    def test_exact_png_color_size_and_resolution(self):
        source = Random(7)
        for width,height in ((1,1),(17,29),(980,1268)):
            pix = pymupdf.Pixmap(pymupdf.csRGB,width,height,
                                  source.randbytes(width*height*3),False)
            pix.set_dpi(96,144)
            png = page_png(pix)
            image = pymupdf.Pixmap(png)
            self.assertEqual((image.width,image.height),(width,height))
            # The decoder normalizes both axes to 96 dpi. Inspect the
            # PNG physical resolution directly, in pixels per metre.
            self.assertIn(struct.pack('>4sIIB',b'pHYs',3780,5669,1),png)
            self.assertEqual(image.samples,pix.samples)
        for space,alpha in ((pymupdf.csGRAY,False),(pymupdf.csRGB,True)):
            pix = pymupdf.Pixmap(space,pymupdf.IRect(0,0,9,11),alpha)
            pix.clear_with(110)
            self.assertEqual(page_png(pix),pix.tobytes('png'))

    def test_digest_uses_exact_ordered_hits_and_metadata(self):
        page = {key:[] for key in TARGETS}
        hits = [[0,4.,21.,7.,23.,'a.tex',1], [1,7.,21.,11.,23.,'a.tex',1,4]]
        page.update(width=616.,height=792.,hits=hits,search=[['A',18.,24.,[4.,7.]]])
        history = Revision()
        original = mapping_digest(page,0,history,[])
        same = Revision()
        self.assertEqual(mapping_digest(dict(page,hits=hits.copy()),0,same,[history]),original)
        self.assertIs(same.digests[0],history.digests[0])
        for new in [dict(width=616),dict(height=700.),dict(hits=hits[:1]),
                    dict(hits=hits[::-1]),dict(hits=[hits[0],[*hits[1][:-1],5]]),
                    dict(search=[['B',18.,24.,[4.,7.]]]),dict(comments=[[10,20]]),
                    dict(equations=[[10,11,12]])]:
            changed = dict(page,**new)
            encoded = json.dumps([changed[k] for k in ('width','height',*TARGETS)],
                                 separators=(',',':')).encode()
            actual = mapping_digest(changed,0,Revision(),[history])
            self.assertEqual(actual,sha256(encoded).hexdigest())
            self.assertNotEqual(actual,original)

    def test_splice_matches_bytewise_reference(self):
        values = [bytes(p) for n in range(6) for p in product(b'a\n',repeat=n)]
        values.extend(['naïve'.encode(),'naïfs'.encode(),b'X\r\n',b'a'*511,b'a'*512])
        for before,after in product(values,repeat=2):
            a,b,c = 0,len(before),len(after)
            while a<min(b,c) and before[a]==after[a]:
                a += 1
            while a<min(b,c) and before[b-1]==after[c-1]:
                b -= 1
                c -= 1
            self.assertEqual(_splice(before,after),(a,b,c))


if __name__=='__main__':
    unittest.main()
