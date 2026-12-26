"""Check stock and prestarted xdvipdfmx against the same real XDV."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import pymupdf

from checkpoint import Chain


@unittest.skipUnless(shutil.which('xelatex') and shutil.which('xdvipdfmx'), 'requires XeLaTeX')
class CheckpointPDF(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)/'clean'
        with patch.dict(os.environ, SOURCE_DATE_EPOCH='1700000000'):
            self.chain = Chain(self.folder,'main.tex',{})
        self.addCleanup(self.chain.close)
        self.assertEqual(self.chain.pdf_epoch,'1700000000')

    def typeset(self,text):
        (self.folder/'main.tex').write_text(r"""\documentclass{article}
\usepackage{color}
\begin{document}
""" + text + r"""
\newpage
\textcolor{blue}{Next page with $\sum_{k=1}^n k$.}
\end{document}
""",encoding='utf-8')
        subprocess.run(['xelatex','-no-shell-escape','-no-pdf','-halt-on-error','main.tex'],
                       cwd=self.folder, stdout=subprocess.PIPE, check=True, timeout=20)
        subprocess.run(['xdvipdfmx','-q','-z','0','-o','stock.pdf','main.xdv'],
                       cwd=self.folder, stdout=subprocess.PIPE, check=True, timeout=20,
                       env=dict(os.environ,SOURCE_DATE_EPOCH=self.chain.pdf_epoch))

    def check_pdf(self):
        with (pymupdf.open(self.folder/'stock.pdf') as stock,
              pymupdf.open(self.folder/'main.pdf') as got):
            self.assertEqual(len(stock),2)
            self.assertEqual(len(got),len(stock))
            for a,b in zip(got,stock):
                self.assertEqual(a.read_contents(),b.read_contents())
                self.assertEqual(a.get_texttrace(),b.get_texttrace())
                self.assertEqual(a.get_pixmap().digest,b.get_pixmap().digest)

    def test_next_converter_consumes_next_input_and_closes_on_idle(self):
        standby = None
        for text in ['Earlier.',r'New \textit{words} and café.']:
            self.typeset(text)
            waiting = self.chain.converter
            with patch('checkpoint.subprocess.run',side_effect=AssertionError('unexpected fallback')):
                self.chain.convert()
            self.check_pdf()
            if waiting is not None:
                self.assertEqual(waiting.returncode,0)
                self.assertIs(self.chain.converter,standby)
            self.assertIsNotNone(self.chain.converter)
            self.assertIsNone(self.chain.converter.poll())
            standby,other_pdf = self.chain.standby
            self.assertIsNone(standby.poll())
            self.assertNotEqual(self.chain.pending_pdf,other_pdf)
        waiting = self.chain.converter
        self.chain.close()
        self.assertIsNotNone(waiting.returncode)
        self.assertTrue(waiting.stdin.closed and waiting.stderr.closed)
        self.assertFalse(self.chain.pending_pdf.exists())
        self.assertIsNotNone(standby.returncode)
        self.assertTrue(standby.stdin.closed and standby.stderr.closed)
        self.assertFalse(other_pdf.exists())
        self.assertIsNone(self.chain.standby)

    def test_lost_converter_falls_back_without_reusing_stale_output(self):
        self.typeset('New input.')
        (self.folder/'main.pdf').write_bytes(b'stale')
        self.chain._start_converter()
        lost = self.chain.converter
        lost.kill()
        lost.wait(timeout=5)
        self.chain.convert()
        self.check_pdf()
        self.assertIsNot(self.chain.converter,lost)

    def test_timeout_discards_partial_output_and_reaps_process(self):
        (self.folder/'main.xdv').write_bytes(b'input')
        self.chain._start_converter()
        proc = self.chain.converter
        timeout = subprocess.TimeoutExpired('xdvipdfmx',20)
        with (patch.object(proc,'communicate',side_effect=timeout),
              self.assertRaises(subprocess.TimeoutExpired)):
            self.chain.convert()
        self.assertIsNotNone(proc.returncode)
        self.assertFalse(self.chain.pending_pdf.exists())
        self.assertFalse((self.folder/'main.pdf').exists())
