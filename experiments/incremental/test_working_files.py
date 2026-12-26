"""Temporary folders only. No access to projects, credentials or network."""
from hashlib import sha256
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

import working_files as wf


ROOT = "source/paper.tex"
PAPER = {ROOT: b"\\documentclass{article}\r\n% keep bytes\r\n", "parts/a.tex": b"abc\n",
         "figures/a.pdf": b"\xff\0", "bib/library.bib": b"@article{example}"}


def hashes(files):
    return {p: sha256(data).hexdigest() for p, data in files.items()}


class WorkingFilesTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.folder = self.base / "My papers" / "Test paper"
        self.expected = hashes(PAPER)
        self.token = wf.create(self.folder, PAPER)

    def scan(self):
        return wf.scan(self.folder, self.expected, ROOT, folder_id=self.token)

    def apply(self, changes):
        wf.apply(self.folder, self.expected, changes, ROOT, folder_id=self.token)

    def test_plain_files_changes_and_move(self):
        self.assertEqual(self.token, wf.identity(self.folder))
        self.assertEqual(self.scan(), {})
        figure = self.folder / "figures/a.pdf"
        untouched = figure.stat()
        changes = {ROOT: PAPER[ROOT] + b"hello", "parts/a.tex": None, "new/b/file.txt": b""}
        self.apply(changes)
        self.assertEqual(self.scan(), changes)
        self.assertEqual(figure.stat().st_ino, untouched.st_ino)
        self.assertEqual(figure.stat().st_mtime_ns, untouched.st_mtime_ns)
        self.assertTrue((self.folder / "parts").is_dir())
        local = self.folder / ".DS_Store"
        local.write_bytes(b"preserve")
        moved = self.base / "new" / "Paper"
        self.assertEqual(wf.move(self.folder, moved, folder_id=self.token), self.token)
        self.assertFalse(self.folder.exists())
        self.assertEqual((moved / local.name).read_bytes(), b"preserve")
        self.folder = moved
        self.assertEqual(self.scan(), changes)

    def test_external_edits_include_new_files_and_deletions_without_build_noise(self):
        for path in ("paper.pdf", "source/paper.pdf", "source/paper.bbl", "paper.out",
                     "foo.aux", "parts/b.tex~", "#unsaved.tex#", "paper.synctex.gz", ".DS_Store",
                     "source/.#emacs.tex", "paper.fdb_latexmk", ".git/config", ".vscode/settings.json"):
            file = self.folder / path
            file.parent.mkdir(exist_ok=True)
            file.write_text("ignore")
        changed = self.folder / "parts/a.tex"
        before = changed.stat()
        self.assertEqual(self.scan(), {})
        changed.write_bytes(b"xyz\n")
        os.utime(changed, ns=(before.st_atime_ns, before.st_mtime_ns))
        (self.folder / "bib/library.bib").unlink()
        (self.folder / "figures/external.pdf").write_bytes(b"image")
        self.assertEqual(self.scan(), {"parts/a.tex": b"xyz\n", "bib/library.bib": None,
                                       "figures/external.pdf": b"image"})
        with self.assertRaises(wf.WorkingChanged):
            self.apply({ROOT: b"do not publish"})
        self.assertEqual((self.folder / ROOT).read_bytes(), PAPER[ROOT])

    def test_tracked_output_and_hidden_inputs_preserved(self):
        known = {"paper.bbl": b"tracked", ".prefs/source.tex": b"bytes", "source/paper.pdf": b"image"}
        self.apply(known)
        self.expected.update(hashes(known))
        self.assertEqual(self.scan(), {})
        for name in known:
            (self.folder / name).write_bytes(b"change")
        self.assertEqual(self.scan(), dict.fromkeys(known, b"change"))

    def test_no_following_links_or_overwriting_directories(self):
        external = self.base / "elsewhere"
        external.mkdir()
        target = external / "a.tex"
        target.write_bytes(b"private")
        alias = self.base / "alias"
        alias.symlink_to(external)
        with self.assertRaises(wf.WorkingError):
            wf.create(alias / "paper", PAPER)
        with self.assertRaises(wf.WorkingError):
            wf.move(self.folder, alias / "paper")
        for existing in (alias, external, target, self.folder):
            with self.assertRaises(wf.WorkingExists):
                wf.create(existing, PAPER)
        with self.assertRaises(wf.WorkingExists):
            wf.move(self.folder, external)
        with self.assertRaises(wf.WorkingError):
            wf.move(self.folder, self.folder / "myself")
        (self.folder / "parts").rename(self.folder / "saved")
        (self.folder / "parts").symlink_to(external)
        with self.assertRaises(wf.WorkingError):
            self.scan()
        with self.assertRaises(wf.WorkingError):
            self.apply({"parts/a.tex": b"blocked"})
        self.assertEqual(target.read_bytes(), b"private")
        self.assertFalse((external / "paper").exists())

    def test_refuses_replaced_root_and_unsafe_files(self):
        original = self.base / "original"
        self.folder.rename(original)
        wf.create(self.folder, PAPER)
        with self.assertRaises(wf.WorkingChanged):
            self.scan()
        with self.assertRaises(wf.WorkingChanged):
            self.apply({ROOT: b"edited"})
        self.token = wf.identity(self.folder)
        for bad in ("../outside", "chapters/../../outside", "A.tex\\x", "parts/a.tex/child"):
            with self.assertRaises(wf.WorkingError):
                self.apply({bad: b"do not publish"})
        for make in (lambda f: f.symlink_to(original / ROOT),
                     lambda f: os.link(original / ROOT, f), os.mkfifo):
            unexpected = self.folder / "incoming"
            make(unexpected)
            with self.assertRaises(wf.WorkingError):
                self.scan()
            unexpected.unlink()
        self.assertEqual((original / ROOT).read_bytes(), PAPER[ROOT])
        self.assertFalse((self.folder.parent / "outside").exists())

    def test_concurrent_write_or_creation_cannot_be_clobbered(self):
        for operation in ("replace", "delete", "add", "removed"):
            with self.subTest(operation=operation):
                name = ROOT if operation != "add" else "new.tex"
                file = self.folder / name
                original = wf._rename

                def race(*args, **kwargs):
                    if race.first:
                        race.first = False
                        if operation == "removed":
                            file.unlink()
                        else:
                            file.write_bytes(b"external")
                    return original(*args, **kwargs)

                race.first = True
                with patch.object(wf, "_rename", race), self.assertRaises(wf.WorkingChanged):
                    self.apply({name: None if operation == "delete" else b"ours"})
                if operation == "removed":
                    self.assertFalse(file.exists())
                else:
                    self.assertEqual(file.read_bytes(), b"external")
                if operation != "add":
                    file.write_bytes(PAPER[name])
                else:
                    file.unlink()
                self.assertEqual(self.scan(), {})
                self.assertEqual(list(self.folder.rglob(".insitutex-*")), [])

    def test_folder_creation_cannot_claim_late_arrival(self):
        other = self.base / "Late"
        rename = wf._rename

        def late_folder(*args, **kwargs):
            other.mkdir()
            (other / "external.tex").write_bytes(b"outside")
            return rename(*args, **kwargs)

        with patch.object(wf, "_rename", late_folder), self.assertRaises(wf.WorkingExists):
            wf.create(other, PAPER)
        self.assertEqual(list(other.iterdir()), [other / "external.tex"])
        if sys.version_info >= (3, 11):
            self.assertEqual(list(self.base.glob(".insitutex-*")), [])

    def test_unicode_filenames_keep_project_spelling_and_content(self):
        name = "résumé/chapitre.tex"
        files = {**PAPER, name: b"old"}
        path = self.base / "Unicode"
        wf.create(path, files)
        self.assertEqual(wf.scan(path, hashes(files), ROOT), {})
        (path / name).write_bytes(b"external")
        self.assertEqual(wf.scan(path, hashes(files), ROOT), {name: b"external"})
        files[name] = b"external"
        wf.apply(path, hashes(files), {name: b"new"}, ROOT)
        self.assertEqual((path / name).read_bytes(), b"new")

    def test_incremental_writes_reuse_unchanged_large_asset(self):
        asset = b"image bytes" * 900_000
        self.apply({"figures/a.pdf": asset})
        self.expected.update(hashes({"figures/a.pdf": asset}))
        with patch.object(wf, "_read", wraps=wf._read) as read:
            for index in range(4):
                text = PAPER[ROOT] + b"X" * (index + 1)
                self.apply({ROOT: text})
                self.expected.update(hashes({ROOT: text}))
        self.assertEqual(sum(call.args[1] == "a.pdf" for call in read.call_args_list), 1)
