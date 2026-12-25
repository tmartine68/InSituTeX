"""Integration test requiring the pinned historical engine and TeX Live."""
import base64
from pathlib import Path
import subprocess
import tempfile
import unittest

import pymupdf
import tagged


@unittest.skipUnless((tagged.ROOT/'.local/xelatex.fmt').exists(), 'run bash experiments/prepare.sh')
class TestTagged(unittest.TestCase):
    def test_provenance_and_page(self):
        source = (tagged.ROOT/'experiments/mapping.tex').read_text()
        data = tagged.render(source)
        self.assertEqual(len(data['pages']), 1)
        hits = data['pages'][0]['glyphs']
        offsets = {g['byte'] for g in hits}
        raw = source.encode()
        for pos in (raw.index(b'Repeated'), raw.rindex(b'Repeated')):
            self.assertIn(pos, offsets)
        for word in (b'Generated', b'office', b'internationalization', b'x^2'):
            pos = raw.index(word)
            self.assertFalse(offsets.intersection(range(pos, pos+len(word))))
        for g in hits:
            prefix = raw[:g['byte']].decode()
            self.assertEqual(g['offset'], len(prefix.encode('utf-16-le'))//2)
            self.assertEqual(g['file'], 'main.tex')
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            (path/'main.tex').write_bytes(raw)
            subprocess.run(['xelatex','-no-shell-escape','-interaction=batchmode',
                            '-halt-on-error','main.tex'],cwd=tmp,check=True,timeout=40)
            with pymupdf.open(path/'main.pdf') as clean, pymupdf.open(
                    stream=base64.b64decode(data['pdf']), filetype='pdf') as tagged_pdf:
                self.assertEqual(len(clean), len(tagged_pdf))
                self.assertEqual(clean[0].get_pixmap().samples,tagged_pdf[0].get_pixmap().samples)
