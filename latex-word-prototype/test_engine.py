import unittest, time, statistics
from pathlib import Path
from engine import render, regions
S=Path(__file__).with_name('sample.tex').read_text()
class TestEngine(unittest.TestCase):
    def test_real_render_and_mapping(self):
        r=render(S,images=False); self.assertNotIn('error',r); self.assertGreater(r['mapped'],400); self.assertTrue(r['pdf']);
        hits=[g for p in r['pages'] for g in p['glyphs']]; i=S.index('molecule'); self.assertTrue(any(g['offset']==i for g in hits))
    def test_local_mutation(self):
        i=S.index('molecule'); updated=S[:i]+'system'+S[i+8:]; r=render(updated,images=False); self.assertNotIn('error',r); self.assertTrue(any(g['offset']==i for p in r['pages'] for g in p['glyphs'])); self.assertIn(r'\newcommand{\Ham}{\hat{H}}',updated); self.assertEqual(updated[:i],S[:i]); self.assertEqual(updated[i+6:],S[i+8:]);
    def test_ambiguous_prose_not_mapped(self):
        line='The same text repeats.'; source=S.replace(r'\end{document}',line+'\n\n'+line+'\n'+r'\end{document}'); r=render(source,images=False); self.assertNotIn('error',r); start=source.index(line); self.assertFalse(any(g['offset']>=start for p in r['pages'] for g in p['glyphs']))
    def test_compile_error(self):
        r=render(S.replace(r'\maketitle',r'\undefinedcontrolsequence'),images=False); self.assertIn('error',r)
if __name__=='__main__':unittest.main()
