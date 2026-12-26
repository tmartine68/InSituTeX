"""Exercise native exchange semantics against two temporary bare Git clients."""
import base64
from io import BytesIO
import multiprocessing
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from overleaf_exchange import Exchange, ExchangeError, find, link
from overleaf_test_git import Fixture
from overleaf_transport import TransportFailure
from project_store import Store


URL = "https://git.overleaf.com/" + "b" * 24
ROOT, A, B = "main.tex", "chapters/a.tex", "appendix/a.tex"
FIG = "assets/image.png"
PAPER = {
    ROOT: (b"\\documentclass{article}\r\n% A blank  here\r\n\\begin{document}\r\n"
           b"\\input{chapters/a}\r\n\\input{appendix/a}\r\n\\end{document}\r\n"),
    A: b"See \\cite{old}. Separately, water is clear.\r\n",
    B: b"Energy $E = 50$ kJ.\r\n",
    FIG: b"\x89PNG\x00\xff",
    "unused.sty": b"\xff\r\n",
    "empty.txt": b"",
}
MINE = PAPER[B].replace(b"50", b"51")
THEIRS = PAPER[B].replace(b"50", b"52")


def _exit_on_send(store, pid, client):
    push = client.push

    def interrupted(commit):
        push(commit)
        os._exit(73)

    client.push = interrupted
    Exchange(store, pid).stage(client)


class ManualExchange(unittest.TestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.git = Fixture(Path(root.name), "master", PAPER)
        self.client = self.git.client
        self.client.destination = URL
        self.store = Store(Path(root.name) / "projects")
        self.first = self.client.fetch()
        self.pid = link(self.store, self.first, URL, ROOT, trusted=True)
        self.editor = Exchange(self.store, self.pid)
        self.editor.configure(allowPush=True)

    def restart(self):
        self.store = Store(self.store.directory)
        self.editor = Exchange(self.store, self.pid)
        self.client = self.git.reopen()
        self.client.destination = URL
        return self.editor.status()

    def current(self):
        return self.store.read(self.pid)

    def edit(self, changes, active=A, draft=None):
        return self.store.save(self.pid, self.current().version, changes, active=active, draft=draft)

    def apply(self, proposal, trusted=True):
        return self.editor.apply(proposal["version"], proposal["ticket"], trusted=trusted)

    def sync(self):
        status = self.editor.stage(self.client)
        return self.apply(status) if status["ticket"] else status

    def assertError(self, code, operation, *args, **kwargs):
        with self.assertRaises(ExchangeError) as exc:
            operation(*args, **kwargs)
        self.assertEqual(exc.exception.code, code)

    def test_initial_review_warning_pending_edits_and_disconnect(self):
        self.assertEqual(find(self.store, URL), self.pid)
        self.assertError("trust", link, self.store, self.first, URL, ROOT, trusted=False)
        self.assertError("invalidHost", link, self.store, self.first, "https://user:pw@elsewhere/",
                         ROOT, trusted=True)
        self.assertError("busy", link, self.store, self.first, URL, ROOT, trusted=True)
        self.editor.configure(allowPush=False)
        status = self.restart()
        self.assertFalse(status["allowPush"])
        self.assertEqual(status["branch"], "master")
        self.assertFalse(status["pending"])
        self.assertTrue(status["lastSuccess"])
        self.edit({A: b"Unsent"})
        self.assertTrue(self.restart()["pending"])
        with patch.object(self.client, "prepare", side_effect=AssertionError):
            self.assertError("warning", self.sync)
        self.editor.configure(paused=True)
        self.assertTrue(self.restart()["paused"])
        with patch.object(self.client, "fetch", side_effect=AssertionError):
            self.assertError("paused", self.sync)
        self.editor.configure(disconnect=True)
        self.assertFalse(self.restart()["connected"])
        self.assertError("disconnected", self.sync)
        self.assertIsNone(find(self.store, URL))
        self.edit({B: b"New local edit"})
        self.assertEqual(self.current().files[A], b"Unsent")
        self.assertEqual(self.git.tip().files, PAPER)

    def test_staged_merge_same_line_spacing_todo_preserve_sources(self):
        root = PAPER[ROOT].replace(b"\\begin", b"\\usepackage{setspace}\r\n\\doublespacing\r\n"
                                  b"\\usepackage{todonotes}\r\n\\begin")
        todo = PAPER[B].replace(b"kJ.", b"kJ.\\todo[inline]{Check units.}")
        mine = PAPER[A].replace(b"clear", b"transparent")
        local = self.edit({ROOT: root, A: mine, B: todo})
        remote = self.git.publish({**PAPER, A: PAPER[A].replace(b"old", b"new")})
        staged = self.editor.stage(self.client)
        self.assertEqual(staged["changes"], [A])
        self.assertEqual(staged, self.restart())
        self.assertError("trust", self.apply, staged, trusted=False)
        self.assertEqual(self.current(), local)
        self.assertError("stale", self.apply, dict(staged, ticket="old"))
        applied = self.apply(staged)
        self.assertFalse(applied["pending"])
        self.assertError("stale", self.apply, staged)
        expected = {**remote.files, ROOT: root, A: mine.replace(b"old", b"new"), B: todo}
        self.assertEqual(self.current().files, expected)
        self.assertEqual(self.git.tip().files, expected)
        self.assertEqual(self.store.read(self.pid, local.version), local)
        self.assertFalse(self.current().pending)
        self.assertEqual(self.current().upstream["commit"], self.git.head())
        self.assertIsNone(self.sync()["ticket"])
        self.assertEqual(self.git.count(), 3)
        with ZipFile(BytesIO(self.store.archive(self.pid, applied["version"]))) as archive:
            self.assertEqual({p: archive.read(p) for p in archive.namelist()}, expected)

    def test_typing_during_fetch_and_send_and_exclusive_lock(self):
        self.edit({A: b"Version 1"})
        other = Exchange(Store(self.store.directory), self.pid)
        fetch, push = self.client.fetch, self.client.push
        attempts = []

        def fetching(branch):
            remote = fetch(branch)
            self.assertTrue(other.status()["pending"])
            self.assertError("busy", other.stage, self.client)
            if self.current().files[A] == b"Version 1":
                self.edit({A: b"Version 2"})
            return remote

        def sending(snapshot):
            attempts.append(snapshot.files[A])
            self.edit({A: b"Version 3"})
            push(snapshot)

        with patch.object(self.client, "fetch", fetching), patch.object(self.client, "push", sending):
            status = self.sync()
        self.assertEqual(attempts, [b"Version 2"])
        self.assertTrue(status["pending"])
        self.assertEqual(self.current().pending, (A,))
        self.assertEqual(self.current().files[A], b"Version 3")
        self.assertFalse(self.sync()["pending"])
        self.assertEqual(self.git.tip().files[A], b"Version 3")

    def test_acknowledged_send_cannot_be_recreated_after_a_rewind(self):
        self.edit({B: MINE})
        push = self.client.push

        def rewind(proposed):
            push(proposed)
            self.git.rewind(self.first.commit)

        with patch.object(self.client, "push", rewind):
            self.assertError("history", self.sync)
        self.assertTrue(self.restart()["paused"])
        self.editor.configure(paused=False)
        with patch.object(self.client, "push", side_effect=AssertionError):
            self.assertError("history", self.sync)
        self.assertEqual(self.git.head(), self.first.commit)
        self.assertEqual(self.current().files[B], MINE)

    def test_receipt_does_not_adopt_another_windows_newer_draft(self):
        self.edit({B: MINE})
        proposal = self.editor.stage(self.client)
        confirm = self.store.confirm

        def publish(*args, **kwargs):
            receipt = confirm(*args, **kwargs)
            self.edit({}, draft="Newer unpublished draft")
            return receipt

        with patch.object(self.store, "confirm", publish):
            self.assertError("reload", self.apply, proposal)
        self.assertEqual(self.current().draft, "Newer unpublished draft")
        self.assertIsNone(self.restart()["ticket"])

    def test_browser_wins_push_race_then_local_decision_must_be_reviewed_again(self):
        self.edit({B: MINE})
        self.git.publish({**PAPER, B: THEIRS})
        rid = self.sync()["reviewID"]
        self.editor.resolve(rid, {B: dict(choice="mine")})
        push = self.client.push

        def race(snapshot):
            self.git.publish({**PAPER, B: b"New result"})
            push(snapshot)

        with patch.object(self.client, "push", race):
            newer = self.sync()
        self.assertNotEqual(newer["reviewID"], rid)
        self.assertFalse(newer["ready"])
        self.assertEqual(self.git.tip().files[B], b"New result")
        self.assertEqual(self.current().files[B], MINE)
        self.assertEqual(self.git.count(), 3)

    def test_conflict_after_send_keeps_later_typing_and_all_three_versions(self):
        self.edit({B: MINE})
        push = self.client.push

        def simultaneous(snapshot):
            push(snapshot)
            self.edit({B: b"I kept typing"})
            self.git.publish({**PAPER, B: b"Edited online after the send"})

        with patch.object(self.client, "push", simultaneous):
            result = self.sync()
        self.assertTrue(result["reviewID"])
        self.assertEqual(result, self.restart())
        conflict = self.editor.review()["conflicts"][0]
        self.assertEqual(conflict["base"], MINE.decode())
        self.assertEqual(conflict["mine"], "I kept typing")
        self.assertEqual(conflict["remote"], "Edited online after the send")
        self.assertEqual(self.current().files[B], b"I kept typing")
        self.editor.resolve(result["reviewID"], {B: dict(choice="mine")})
        self.assertTrue(self.sync()["pending"])
        self.assertEqual(self.current().files[B], b"I kept typing")
        self.assertEqual(self.current().pending, (B,))
        self.assertEqual(self.git.count(), 3)
        self.assertFalse(self.sync()["pending"])
        self.assertEqual(self.git.tip().files[B], b"I kept typing")

    def test_send_followed_by_draft_and_local_undo(self):
        self.edit({A: b"About to send"})
        push = self.client.push

        def interrupted(snapshot):
            push(snapshot)
            self.edit({A: PAPER[A]}, draft="Draft arrived")

        with patch.object(self.client, "push", interrupted):
            self.assertError("draft", self.sync)
        self.assertTrue(self.restart()["pending"])
        self.assertTrue(self.current().draft)
        self.edit({})
        with patch.object(self.client, "push", side_effect=AssertionError):
            self.assertTrue(self.sync()["pending"])
        self.assertEqual(self.current().files, PAPER)
        self.assertEqual(self.current().pending, (A,))
        self.assertFalse(self.sync()["pending"])
        self.assertEqual(self.git.tip().files, PAPER)

    def test_draft_and_apply_version_guard_after_remote_only_fetch(self):
        draft = self.edit({}, draft="Unapplied")
        with patch.object(self.client, "fetch", side_effect=AssertionError):
            self.assertError("draft", self.sync)
        self.assertEqual(self.current(), draft)
        self.edit({})
        self.git.publish({**PAPER, B: THEIRS})
        staged = self.editor.stage(self.client)
        latest = self.edit({A: b"Later"})
        self.assertError("stale", self.apply, staged)
        self.assertEqual(self.current(), latest)
        self.assertFalse(self.sync()["pending"])
        self.assertEqual(self.git.tip().files, {**PAPER, A: b"Later", B: THEIRS})

    def test_recover_after_process_exit_during_send_and_publish(self):
        self.edit({A: b"Sent"})
        child = multiprocessing.get_context("spawn").Process(
            target=_exit_on_send, args=(self.store, self.pid, self.client))
        child.start()
        child.join(20)
        if child.is_alive():
            child.kill()
            child.join(5)
            self.fail("Exchange worker did not exit")
        self.assertEqual(child.exitcode, 73)
        self.assertTrue(self.restart()["pending"])
        self.edit({B: MINE})
        remote = self.git.publish({**PAPER, A: b"Remote edit after the send"})
        with patch.object(self.client, "push", side_effect=AssertionError):
            staged = self.editor.stage(self.client)
        with patch.object(self.store, "_publish", side_effect=OSError("interrupted")):
            with self.assertRaises(OSError):
                self.apply(staged)
        recovered = self.restart()
        self.assertIsNone(recovered["ticket"])
        self.assertTrue(recovered["pending"])
        self.assertEqual(self.current().files, {**remote.files, B: MINE})
        self.assertEqual(self.current().pending, (B,))
        self.assertFalse(self.sync()["pending"])
        self.assertEqual(self.git.count(), 4)

    def test_resolve_binary_and_text_incrementally_reopen_and_recheck(self):
        local = self.edit({FIG: b"\x00mine", B: MINE, "local.txt": b"Local"})
        tip = self.git.publish({**PAPER, B: THEIRS, FIG: b"remote\xff", "remote.txt": b"Remote"})
        status = self.sync()
        rid = status["reviewID"]
        self.assertTrue(rid)
        self.assertIsNone(status["ticket"])
        self.assertEqual(self.current(), local)
        self.assertEqual(self.git.tip(), tip)
        items = {item["path"]: item for item in self.editor.review()["conflicts"]}
        self.assertEqual(items[B]["base"], PAPER[B].decode())
        self.assertEqual(items[B]["mine"], MINE.decode())
        self.assertEqual(items[B]["remote"], THEIRS.decode())
        self.assertTrue(items[FIG]["binary"])
        self.assertEqual(base64.b64decode(items[FIG]["mine"]), b"\x00mine")
        self.assertEqual(base64.b64decode(items[FIG]["remote"]), b"remote\xff")
        self.assertError("review", self.editor.resolve, rid, {FIG: dict(choice="combined", text="x")})
        self.assertError("review", self.editor.resolve, rid, {ROOT: dict(choice="mine")})
        self.editor.resolve(rid, {FIG: dict(choice="mine")})
        self.assertFalse(self.restart()["ready"])
        self.assertEqual(self.sync()["reviewID"], rid)
        combined = "Energy $E = 51.4$ kJ.\r\n"
        self.editor.resolve(rid, {B: dict(choice="combined", text=combined)})
        self.assertTrue(self.restart()["ready"])
        self.assertEqual(self.editor.review()["conflicts"][0]["resolution"]["text"], combined)
        self.assertFalse(self.sync()["pending"])
        expected = {**tip.files, FIG: b"\x00mine", B: combined.encode(), "local.txt": b"Local"}
        self.assertEqual(self.git.tip().files, expected)
        self.assertEqual(self.current().files, expected)

    def test_local_or_browser_edits_invalidate_conflict_decision(self):
        self.edit({B: MINE})
        self.git.publish({**PAPER, B: THEIRS})
        rid = self.sync()["reviewID"]
        self.editor.resolve(rid, {B: dict(choice="mine")})
        self.edit({B: b"Updated local"})
        second = self.sync()["reviewID"]
        self.assertNotEqual(rid, second)
        self.assertError("stale", self.editor.resolve, rid, {B: dict(choice="mine")})
        self.editor.resolve(second, {B: dict(choice="mine")})
        self.git.publish({**PAPER, B: b"Updated browser"})
        third = self.sync()["reviewID"]
        self.assertNotEqual(second, third)
        self.assertEqual(self.git.count(), 3)
        self.editor.resolve(third, {B: dict(choice="remote")})
        self.assertFalse(self.sync()["pending"])
        self.assertEqual(self.current().files[B], b"Updated browser")
        self.assertEqual(self.git.count(), 3)

    def test_incoming_deletion_is_distinct_from_empty_and_relocates_active_source(self):
        self.edit({A: b""})
        remote = {**PAPER}
        del remote[A]
        self.git.publish(remote)
        rid = self.sync()["reviewID"]
        conflict = self.editor.review()["conflicts"][0]
        self.assertEqual(conflict["mine"], "")
        self.assertIsNone(conflict["remote"])
        self.editor.resolve(rid, {A: dict(choice="remote")})
        self.assertFalse(self.sync()["pending"])
        self.assertEqual(self.current().active, ROOT)
        self.assertEqual(self.current().files, remote)
        self.assertFalse(self.current().deleted)

    def test_divergent_renames_review_new_paths_as_well_as_original(self):
        mine, theirs = "assets/local.png", "assets/browser.png"
        self.edit({FIG: None, mine: PAPER[FIG]})
        remote = {**PAPER, theirs: PAPER[FIG]}
        del remote[FIG]
        self.git.publish(remote)
        rid = self.sync()["reviewID"]
        paths = {item["path"] for item in self.editor.review()["conflicts"]}
        self.assertEqual(paths, {FIG, mine, theirs})
        self.editor.resolve(rid, {path: {"choice": "remote"} for path in paths})
        self.assertFalse(self.sync()["pending"])
        self.assertEqual(self.current().files, remote)
        self.assertEqual(self.git.count(), 2)

    def test_pause_on_auth_permission_change_or_history_rewrite(self):
        local = self.edit({A: b"Pending"})
        for code, operation in [("auth", "fetch"), ("readOnly", "push"), ("offline", "fetch")]:
            with patch.object(self.client, operation, side_effect=TransportFailure(code)):
                with self.assertRaises(TransportFailure):
                    self.sync()
            self.assertEqual(self.restart()["paused"], code != "offline")
            self.editor.configure(paused=False)
        self.git.rewrite(PAPER)
        self.assertError("history", self.sync)
        self.assertTrue(self.restart()["paused"])
        self.assertEqual(self.current(), local)

    def test_rewind_of_reviewed_tip_to_prior_baseline_is_not_a_clean_merge(self):
        local = self.edit({B: MINE})
        self.git.publish({**PAPER, B: THEIRS})
        rid = self.sync()["reviewID"]
        self.editor.resolve(rid, {B: dict(choice="mine")})
        self.git.rewind(self.first.commit)
        self.assertError("history", self.sync)
        self.assertTrue(self.restart()["paused"])
        self.assertEqual(self.current(), local)
        self.assertEqual(self.editor.review()["reviewID"], rid)
        self.assertEqual(self.git.head(), self.first.commit)

    def test_incompatible_sources_missing_main_and_destination_guard(self):
        initial = self.current()
        self.client.destination = URL[:-1] + "a"
        with patch.object(self.client, "fetch", side_effect=AssertionError):
            self.assertError("invalidHost", self.sync)
        self.restart()
        for path in [ROOT, A]:
            self.git.publish({**PAPER, path: b"\xff"})
            self.editor.configure(paused=False)
            self.assertError("unsupported", self.sync)
        remote = dict(PAPER)
        del remote[ROOT]
        self.git.publish(remote)
        self.editor.configure(paused=False)
        self.assertError("mainFile", self.sync)
        self.assertTrue(self.restart()["paused"])
        self.assertEqual(initial, self.current())
