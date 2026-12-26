"""Offline managed-project tests. No TeX execution or external services."""
from hashlib import sha256
from io import BytesIO
import json
import multiprocessing
import os
from pathlib import Path
import signal
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from project_paths import UnsafeProject
from project_store import RootChoice, StaleVersion, Store


MAIN = "main.tex"
CHAPTER = "chapters/a.tex"
APPENDIX = "appendix/a.tex"
PAPER = {
    MAIN: (b"\xef\xbb\xbf\\documentclass{article}\r\n% original\r\n\\begin{document}\r\n"
           b"\\input{chapters/a}\r\n\\input{appendix/a}\r\n\\end{document}\r\n"),
    CHAPTER: b"First sentence.\r\n",
    APPENDIX: b"Second sentence.",
    "nested/figure.pdf": b"%PDF-1.5\n\xfe\xff",
    "unused/styles.sty": b"opaque \xf1\r\n",
    "refs/library.bib": b"@article{paper, title = {Title}}\n",
    "empty": b"",
}
CHANGES = {
    MAIN: PAPER[MAIN].replace(b"\\begin", b"\\usepackage{setspace}\r\n\\doublespacing\r\n"
                            b"\\usepackage{todonotes}\r\n\\begin"),
    CHAPTER: b"First sentence.\\todo[inline]{Verify units.}\r\n",
}
DRAFT = "Draft 🧪\n\\begin{unfinished"


def _interrupted(directory, project_id, pipe):
    class Interrupted(Store):
        def _publish(self, folder, version, digest):
            pipe.send(version)  # Both source changes and the draft are on disk.
            signal.pause()

    Interrupted(directory).save(project_id, 1, CHANGES, active=CHAPTER, draft=DRAFT)


def _race(directory, project_id, text, start, results):
    store = Store(directory)
    before = store.read(project_id)
    start.wait(timeout=12)
    try:
        store.save(project_id, before.version, {CHAPTER: text}, active=CHAPTER, draft=None)
    except StaleVersion:
        results.put(None)
    else:
        results.put(text)


class ManagedProjects(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.directory = Path(folder.name)
        self.store = Store(self.directory / "workspace")

    def test_apply_explicit_changes_preserve_omissions_and_export_exact_version(self):
        upstream = {"branch": "master", "commit": "c" * 40, "tree": "a" * 40}
        first = self.store.create(PAPER, upstream=upstream, trusted=True)
        pid = first.project_id
        self.assertRegex(pid, r"^[0-9a-f]{32}$")
        self.assertEqual((first.version, first.generation, first.pending), (1, 0, ()))
        second = self.store.save(pid, 1, {**CHANGES, "empty": None, "assets/new.png": b""},
                                 active=CHAPTER, draft=DRAFT)
        expected = {**PAPER, **CHANGES, "assets/new.png": b""}
        del expected["empty"]
        self.assertEqual(second.files, expected)
        self.assertEqual(second.hashes, {p: sha256(data).hexdigest() for p, data in expected.items()})
        self.assertEqual(set(second.pending), {MAIN, CHAPTER, "empty", "assets/new.png"})
        self.assertEqual(second.deleted, ("empty",))
        self.assertTrue(second.trusted)
        self.assertEqual(second.upstream, upstream)
        self.assertEqual(second.generation, 1)
        self.assertEqual(self.store.save(pid, 2, CHANGES, active=CHAPTER, draft=DRAFT), second)
        # An empty draft differs from no draft, and neither enters the archive.
        third = self.store.save(pid, 2, {}, active=CHAPTER, draft="")
        self.assertEqual((third.version, third.generation, third.manifest), (3, 1, second.manifest))
        reopened = Store(self.store.directory)
        self.assertEqual(reopened.read(pid), third)
        self.assertEqual(reopened.read(pid, 1), first)
        self.assertEqual(reopened.read(pid, 2), second)
        for version, files in [(1, PAPER), (2, expected), (3, expected)]:
            with ZipFile(BytesIO(reopened.archive(pid, version))) as archive:
                self.assertEqual({p: archive.read(p) for p in archive.namelist()}, files)
        restored = reopened.save(pid, 3, {MAIN: PAPER[MAIN], CHAPTER: PAPER[CHAPTER],
                                          "assets/new.png": None, "empty": b""},
                                 active=MAIN, draft=None)
        self.assertFalse(restored.pending)
        self.assertEqual(restored.files, PAPER)
        self.assertEqual(restored.manifest, first.manifest)

    def test_kill_mid_save_replays_changes_and_draft_before_new_writes(self):
        first = self.store.create(PAPER, trusted=True)
        pid = first.project_id
        context = multiprocessing.get_context("spawn")
        recv, send = context.Pipe(duplex=False)
        task = context.Process(target=_interrupted, args=(self.store.directory, pid, send))
        task.start()
        send.close()
        try:
            self.assertTrue(recv.poll(15))
            self.assertEqual(recv.recv(), 2)
            self.assertEqual(json.loads((self.store.directory / pid / "HEAD").read_bytes())[0], 1)
        finally:
            recv.close()
            task.kill()
            task.join(10)
        self.assertEqual(task.exitcode, -signal.SIGKILL)
        reopened = Store(self.store.directory)
        with self.assertRaises(StaleVersion):
            reopened.save(pid, 1, {MAIN: b"stale"}, active=MAIN, draft=None)
        recovered = reopened.read(pid)
        self.assertEqual(recovered.files, {**PAPER, **CHANGES})
        self.assertEqual((recovered.version, recovered.active, recovered.draft), (2, CHAPTER, DRAFT))
        self.assertEqual(reopened.read(pid, 1), first)
        self.assertEqual(Store(self.store.directory).read(pid), recovered)

    def test_two_processes_cannot_overwrite_one_another(self):
        pid = self.store.create(PAPER).project_id
        context = multiprocessing.get_context("spawn")
        start, results = context.Barrier(2), context.Queue()
        self.addCleanup(results.close)
        tasks = [context.Process(target=_race, args=(self.store.directory, pid, text, start, results))
                 for text in (b"editor 1", b"editor 2")]
        for task in tasks:
            task.start()
        for task in tasks:
            task.join(20)
            if task.is_alive():
                task.kill()
                task.join(10)
            self.assertEqual(task.exitcode, 0)
        state = self.store.read(pid)
        self.assertEqual(state.version, 2)
        self.assertCountEqual([results.get(timeout=2), results.get(timeout=2)],
                              [None, state.files[CHAPTER]])

    def test_uncommitted_or_corrupted_snapshot_never_overwrites_last_good_copy(self):
        first = self.store.create(PAPER)
        pid = first.project_id
        with patch.object(self.store, "_publish", side_effect=OSError("interrupted")):
            with self.assertRaises(OSError):
                self.store.save(pid, 1, CHANGES, active=CHAPTER, draft=DRAFT)
        folder = self.store.directory / pid
        (folder / sha256(CHANGES[CHAPTER]).hexdigest()).write_bytes(b"damaged")
        with self.assertRaisesRegex(ValueError, "verification"):
            self.store.read(pid)
        self.assertEqual(self.store.read(pid, 1), first)
        self.assertEqual(json.loads((folder / "HEAD").read_bytes())[0], 1)

    def test_large_opaque_input_stored_once_and_recovered(self):
        data = b"\xff\x00" * (9 * 1024 * 1024)
        path = "unreferenced/very large.pdf"
        state = self.store.create({**PAPER, path: data, "second.pdf": data})
        pid = state.project_id
        import project_store
        with patch.object(project_store, "_read", wraps=project_store._read) as spy:
            for i in range(4):
                state = self.store.save(pid, state.version, {MAIN: str(i).encode()},
                                        active=MAIN, draft=DRAFT)
            current = self.store.read(pid)
            self.assertIn(path, current.files)
            self.assertEqual(current.files[MAIN], b"3")
            self.assertNotIn(state.hashes[path], [call.args[1] for call in spy.call_args_list])
        size = sum(p.stat().st_size for p in (self.store.directory / pid).iterdir())
        self.assertLess(size, len(data) + 100_000)
        self.assertEqual(Store(self.store.directory).read(pid).files[path], data)
        with ZipFile(BytesIO(self.store.archive(pid, state.version))) as archive:
            self.assertEqual(archive.read(path), data)
            self.assertEqual(archive.read("second.pdf"), data)

    def test_review_exact_version_and_invalidate_trust_on_incoming_edits(self):
        first = self.store.create(PAPER)
        pid = first.project_id
        self.assertFalse(first.trusted)
        trusted = self.store.trust(pid, first.version)
        self.assertTrue(trusted.trusted)
        incoming = self.store.save(pid, trusted.version, {"unused/styles.sty": b"new package"},
                                   active=MAIN, draft=None, external=True)
        self.assertFalse(incoming.trusted)
        with self.assertRaises(StaleVersion):
            self.store.trust(pid, trusted.version)
        self.assertEqual(self.store.read(pid), incoming)
        reviewed = self.store.trust(pid, incoming.version)
        self.assertTrue(reviewed.trusted)
        source = self.store.save(pid, reviewed.version, CHANGES, active=CHAPTER, draft=None, external=True)
        self.assertFalse(source.trusted)

    def test_ambiguous_roots_require_a_choice_preserved_through_reopen(self):
        files = {**PAPER, "supplement/paper.tex": PAPER[MAIN],
                 "extra.tex": b"% \\documentclass{not-another-root}"}
        with self.assertRaises(RootChoice) as error:
            self.store.create(files)
        self.assertEqual(error.exception.candidates, [MAIN, "supplement/paper.tex"])
        with self.assertRaises(RootChoice):
            self.store.create({"a.tex": b"only a chapter"})
        self.assertEqual(list(self.store.directory.iterdir()), [])
        second = self.store.create(files, root="supplement/paper.tex")
        self.assertEqual(self.store.read(second.project_id).root, "supplement/paper.tex")
        self.assertEqual(self.store.read(second.project_id).files, files)

    def test_folder_import_refuses_link_special_or_executable_and_excludes_build_products(self):
        folder = self.directory / "local"
        folder.mkdir()
        for name, data in {**PAPER, "main.aux": b"aux", "main.pdf": b"output",
                           "main.out": b"output", "main.bbl": b"generated", "main.run.xml": b"log",
                           "main.log": b"log", "main.tex~": b"backup", ".DS_Store": b"metadata"}.items():
            path = folder / name
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(data)
        self.assertEqual(self.store.import_folder(folder).files, PAPER)
        link = folder / "nested/link"
        for target in (folder / MAIN, self.store.directory):
            link.symlink_to(target)
            with self.assertRaisesRegex(UnsafeProject, "nested/link"):
                self.store.import_folder(folder)
            link.unlink()
        os.mkfifo(link)
        with self.assertRaisesRegex(UnsafeProject, "nested/link"):
            self.store.import_folder(folder)
        link.unlink()
        (folder / CHAPTER).chmod(0o755)
        with self.assertRaisesRegex(UnsafeProject, CHAPTER):
            self.store.import_folder(folder)

    def test_folder_import_checks_ancestors_and_never_includes_private_metadata(self):
        real = self.directory / "real"
        source = real / "paper"
        source.mkdir(parents=True)
        (source / MAIN).write_bytes(PAPER[MAIN])
        linked = self.directory / "alias"
        linked.symlink_to(real, target_is_directory=True)
        with self.assertRaisesRegex(UnsafeProject, "alias"):
            self.store.import_folder(linked / "paper")
        with self.assertRaisesRegex(UnsafeProject, "private project store"):
            self.store.import_folder(self.store.directory)
        store_inside = Store(source / "private")
        with self.assertRaisesRegex(UnsafeProject, "private project store"):
            store_inside.import_folder(source)

    def test_invalid_requests_and_unsafe_paths_never_advance_a_version(self):
        first = self.store.create(PAPER)
        pid = first.project_id
        for name in ("../escape", "/absolute", "unsafe/.git/config", "chapters/A.tex",
                     "chapters", "AUX/../../secret", "main.tex/x", "main.tex\\..\\x"):
            with self.subTest(name=name), self.assertRaises(UnsafeProject):
                self.store.save(pid, 1, {name: b"x"}, active=MAIN, draft=None)
        with self.assertRaises(UnsafeProject):
            self.store.create({**PAPER, "résumé.tex": b"", "re\u0301sume\u0301.tex": b""})
        with self.assertRaises(ValueError):
            self.store.save(pid, 1, {MAIN: None}, active=CHAPTER, draft=None)
        with self.assertRaises(ValueError):
            self.store.read("../escape")
        with self.assertRaises(ValueError):
            self.store.create(PAPER, upstream={"credentials": "unexpected field"})
        self.assertEqual(self.store.read(pid), first)
