"""Run the manual pilot script offline with synthetic inputs only."""
from pathlib import Path
import shutil
import stat
import subprocess
from tempfile import TemporaryDirectory
import unittest
import warnings
from zipfile import ZipFile, ZipInfo

from overleaf_exchange import Exchange, link
from overleaf_pilot_fixture import (CHAPTER, ROOT, compiler_report, expected_files,
                                    seed_files, verify_pdf, verify_zip, write_seed)
from overleaf_test_git import Fixture
from project_store import Store


class PilotFixture(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.archive = self.folder / "download.zip"

    def test_fresh_deterministic_zip_and_byte_exact_source(self):
        write_seed(self.archive)
        with self.assertRaises(FileExistsError):
            write_seed(self.archive)
        second = self.folder / "copy.zip"
        write_seed(second)
        self.assertEqual(self.archive.read_bytes(), second.read_bytes())
        self.assertEqual(verify_zip(self.archive, "seed")["exactBytes"], [CHAPTER, ROOT])
        with self.assertRaisesRegex(ValueError, CHAPTER):
            verify_zip(self.archive, "student")
        # A server can supply an explicit folder entry.
        with ZipFile(self.archive, "a") as archive:
            archive.writestr("chapters/", b"")
        verify_zip(self.archive, "seed")

    def test_reject_extra_missing_duplicate_link_and_changed_whitespace(self):
        files = list(seed_files().items())
        link = ZipInfo(CHAPTER)
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        bad = [
            files[:1], files + [files[-1]], files + [("../other", b"")],
            [files[0], (link, files[1][1])],
            [(ROOT, files[0][1].replace(b"  ", b" ")), files[1]],
            [files[0], (CHAPTER, files[1][1].rstrip())],
        ]
        for entries in bad:
            with self.subTest(names=[p for p, _ in entries]):
                with ZipFile(self.archive, "w") as archive, warnings.catch_warnings():
                    warnings.filterwarnings("ignore", "Duplicate name:", UserWarning)
                    for name, data in entries:
                        archive.writestr(name, data)
                with self.assertRaises(ValueError):
                    verify_zip(self.archive, "seed")

    def test_round_trip_same_line_review_restart_and_resolve(self):
        origin = Fixture(self.folder, "main", seed_files())
        # The identifier is only a label for the isolated file adapter.
        destination = "https://git.overleaf.com/" + "b" * 24
        client = origin.client
        client.destination = destination
        store = Store(self.folder / "store")
        project = link(store, client.fetch(), destination, ROOT, trusted=True)
        editor = Exchange(store, project)
        editor.configure(allowPush=True)

        def edit(stage):
            return store.save(project, store.read(project).version,
                              {CHAPTER: expected_files(stage)[CHAPTER]}, active=CHAPTER, draft=None)

        def converge(stage, count):
            proposal = editor.stage(client)
            if proposal["ticket"]:
                editor.apply(proposal["version"], proposal["ticket"], trusted=True)
            self.assertFalse(editor.status()["pending"])
            state = store.read(project)
            self.assertEqual(state.files, expected_files(stage))
            self.assertEqual(origin.tip().files, state.files)
            self.assertEqual(origin.count(), count)
            self.archive.write_bytes(store.archive(project, state.version))
            verify_zip(self.archive, stage)

        edit("outbound")
        converge("outbound", 2)
        origin.publish(seed_files())
        converge("seed", 3)
        edit("professor")
        origin.publish(expected_files("student"))
        converge("merged", 5)

        local = edit("mine")
        remote = origin.publish(expected_files("theirs"))
        status = editor.stage(client)
        self.assertTrue(status["reviewID"])
        self.assertIsNone(status["ticket"])
        self.assertEqual(origin.tip(), remote)
        self.assertEqual(store.read(project), local)

        store = Store(self.folder / "store")
        editor = Exchange(store, project)
        client = origin.reopen()
        client.destination = destination
        conflict, = editor.review()["conflicts"]
        for field, stage in (("base", "merged"), ("mine", "mine"), ("remote", "theirs")):
            self.assertEqual(conflict[field].encode(), expected_files(stage)[CHAPTER])
        editor.resolve(status["reviewID"], {CHAPTER: {"choice": "mine"}})
        converge("resolved", 7)
        converge("resolved", 7)  # A second sync should do nothing.

    @unittest.skipUnless(shutil.which("xelatex"), "The editor needs XeLaTeX")
    def test_edit_targets_and_comment_map_back_to_the_nested_source(self):
        from project import render_project

        for stage, target in (("seed", "preliminary"), ("merged", "12")):
            with self.subTest(stage=stage):
                files = {name: content.decode() for name, content in expected_files(stage).items()}
                source = files[CHAPTER]
                result = render_project(dict(root=ROOT, active=CHAPTER, files=files), source)
                self.assertEqual(result["warnings"], [])
                page, = result["pages"]
                offsets = {hit[0] for hit in page["hits"] if hit[5] == CHAPTER}
                start = source.index(target)
                self.assertTrue(set(range(start, start + len(target))) <= offsets)
                comment, = page["comments"]
                self.assertEqual(comment[6], CHAPTER)
                self.assertEqual(source[comment[0]:comment[5]], "Check the units.")

    def _compile(self, engine, files):
        for name, contents in files.items():
            target = self.folder / name
            target.parent.mkdir(exist_ok=True)
            target.write_bytes(contents)
        subprocess.run([engine, "-no-shell-escape", "-halt-on-error",
                        "-interaction=batchmode", ROOT],
                       cwd=self.folder, check=True, capture_output=True, timeout=30)
        return self.folder / "main.pdf"

    @unittest.skipUnless(shutil.which("pdflatex") and shutil.which("xelatex"),
                         "Local comparison needs both pdfLaTeX and XeLaTeX")
    def test_pdf_text_inline_note_spacing_and_separate_package_versions(self):
        for compiler, label in (("pdflatex", "pdfTeX"), ("xelatex", "XeTeX")):
            with self.subTest(engine=compiler):
                pdf = self._compile(compiler, expected_files("resolved"))
                result = verify_pdf(pdf, "resolved")
                self.assertAlmostEqual(result["lineGapPDFPoints"], 19.93, delta=0.1)
                with self.assertRaisesRegex(ValueError, "text"):
                    verify_pdf(pdf, "theirs")
                report = compiler_report(pdf.with_suffix(".log"))
                self.assertIn(label, report["engine"])
                self.assertEqual(set(report["packages"]),
                                 {"article.cls", "setspace.sty", "todonotes.sty"})
        files = seed_files()
        files[ROOT] = files[ROOT].replace(br"\doublespacing", br"\singlespacing")
        pdf = self._compile("pdflatex", files)
        with self.assertRaisesRegex(ValueError, "spacing"):
            verify_pdf(pdf, "seed")
        files = seed_files()
        files[CHAPTER] = files[CHAPTER].replace(br"\todo[inline]", b"")
        pdf = self._compile("pdflatex", files)
        with self.assertRaisesRegex(ValueError, "note box"):
            verify_pdf(pdf, "seed")
