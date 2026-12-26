"""Two offline clients. Assert remote history, journal recovery and exact bytes."""
import multiprocessing
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from overleaf_sync import Sync, TransportError, UnsafeProject, validate_paths
from overleaf_test_git import Fixture


ROOT = "paper.tex"
A, B = "chapters/a.tex", "chapters/b.tex"
FIG = "figures/plot.png"
INTRO = ("Café Δ: The student cites \\cite{smith2020} for this result. "
         "Separately, the professor describes a stable minimum.").encode()
PAPER = {
    ROOT: (b"\\documentclass{article}\r\n% keep  this comment\r\n\\begin{document}\r\n"
           b"\\input{chapters/a}\r\n\\input{chapters/b}\r\n\\end{document}\r\n"),
    A: INTRO,
    B: b"Energy $E = 12.34$ eV.\r\n\\includegraphics{figures/plot.png}\r\n",
    FIG: b"\x89PNG\r\n\x1a\n\x00\xff",
    "refs.bib": b"@article{smith2020, title={Original}}\n",
    "unused.sty": b"% retain original bytes \xe9\r\n",
    "appendix/a.tex": b"Unused chapter.\n",
    "supplement.pdf": b"%PDF-1.5\n\xff",
    "empty.txt": b"",
}


def crash_after_send(transport, path):
    """A real process exit without returning control to the worker."""
    send = transport.push

    def interrupted(snapshot):
        send(snapshot)
        os._exit(75)

    transport.push = interrupted
    Sync(transport, path).sync()


class Main(unittest.TestCase):
    branch = "main"

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "offline.db"
        self.git = Fixture(self.path.parent, self.branch, PAPER)
        self.client = self.git.client
        self.editor = Sync.link(self.client, self.path)
        self.start = self.editor.state
        self.assertEqual(self.start.confirmed.branch, self.branch)
        self.assertEqual(self.start.local, PAPER)
        self.assertFalse(self.start.pending)

    def restart(self):
        self.client = self.git.reopen()
        self.editor = Sync(self.client, self.path)
        return self.editor.state

    def converged(self, files, count, *, parent=None):
        tip = self.git.tip()
        self.assertEqual(tip.files, files)
        self.assertEqual(self.git.count(), count)
        if parent:
            history = self.git.origin.git("rev-list", "--parents", "-1", tip.commit)
            self.assertEqual(history.decode().split(), [tip.commit, parent])
        state = self.restart()
        self.assertEqual(state.local, files)
        self.assertEqual(state.confirmed, tip)
        self.assertFalse(state.pending)
        with patch.object(self.client, "prepare", side_effect=AssertionError("extra commit")), \
             patch.object(self.client, "push", side_effect=AssertionError("extra push")):
            self.assertEqual(self.editor.sync(), state)
        self.assertEqual(self.git.head(), tip.commit)
        self.assertEqual(self.editor.journal.read(self.start.version), self.start)

    def conflict(self, mine, theirs, paths):
        local = self.editor.edit(mine)
        tip = self.git.publish(theirs)
        with patch.object(self.client, "prepare", side_effect=AssertionError("partial send")):
            state = self.editor.sync()
        self.assertTrue(state.pending)
        self.assertEqual(state.local, local.local)
        self.assertEqual(state.confirmed, self.start.confirmed)
        self.assertEqual(state.review.base, PAPER)
        self.assertEqual(state.review.mine, local.local)
        self.assertEqual(state.review.remote, tip)
        self.assertEqual(set(state.review.conflicts), paths)
        self.assertEqual(self.restart(), state)
        self.assertEqual(self.editor.sync(), state)
        self.assertEqual(self.editor.journal.read(local.version), local)
        self.assertEqual(self.git.tip(), tip)
        self.assertEqual(self.git.count(), 2)

    def test_one_sided_identical_empty_and_deleted(self):
        self.assertEqual(self.editor.sync(), self.start)
        self.editor.edit({"empty.txt": None, "new.tex": b""})
        self.editor.sync()
        files = {**PAPER, "new.tex": b""}
        del files["empty.txt"]
        self.converged(files, 2, parent=self.start.confirmed.commit)
        del files["unused.sty"]
        files[FIG] = b"\x00\xfe"
        self.git.publish(files)
        self.editor.sync()
        self.converged(files, 3)
        self.editor.edit({"new.tex": None, A: b"Both", "extra": b""})
        del files["new.tex"]
        files.update({A: b"Both", "extra": b""})
        self.git.publish(files)
        self.editor.sync()
        self.converged(files, 4)

    def test_same_line_child_comment_and_root_spacing(self):
        main = PAPER[ROOT].replace(b"\\begin", b"\\usepackage{todonotes}\r\n"
                                   b"\\usepackage{setspace}\r\n\\doublespacing\r\n\\begin")
        child = PAPER[B].replace(b"eV.", b"eV.\\todo[inline]{Verify units.}")
        mine = INTRO.replace(b"stable", b"shallow")
        self.editor.edit({ROOT: main, A: mine, B: child})
        tip = self.git.publish({**PAPER, A: INTRO.replace(b"smith2020", b"jones2025"),
                                "refs.bib": b"@article{jones2025, title={New}}\n"})
        self.editor.sync()
        self.converged({**tip.files, ROOT: main, B: child,
                        A: mine.replace(b"smith2020", b"jones2025")}, 3, parent=tip.commit)

    def test_overlapping_scientific_edits_block_the_whole_exchange(self):
        self.conflict({A: INTRO.replace(b"smith2020", b"smith2021"),
                       B: PAPER[B].replace(b"12.34", b"92.34"), "only-mine": b"keep"},
                      {**PAPER, A: INTRO.replace(b"smith2020", b"jones2020"),
                       B: PAPER[B].replace(b"12.34", b"12.35"), "only-theirs": b"keep"},
                      {A, B})

    def test_insertions_repetitions_binary_add_and_delete_edit(self):
        base = {**PAPER, "repeat.tex": b"word word"}
        self.git.publish(base)
        self.editor.sync()
        mine = self.editor.edit({"repeat.tex": b"word", A: b"First " + INTRO, FIG: b"\x00",
                                 "empty.txt": None, "new.tex": b""})
        tip = self.git.publish({**base, "repeat.tex": b"other word", A: b"Second " + INTRO,
                                FIG: b"\xff", "empty.txt": b"filled", "new.tex": b"new"})
        state = self.editor.sync()
        self.assertEqual(set(state.review.conflicts), {"repeat.tex", A, FIG, "empty.txt", "new.tex"})
        self.assertEqual((state.review.base, state.review.mine, state.review.remote),
                         (base, mine.local, tip))
        self.assertEqual(self.restart().local, mine.local)
        self.assertEqual(self.git.tip(), tip)
        self.assertEqual(self.git.count(), 3)

    def test_rename_versus_edit(self):
        self.conflict({A: None, "renamed.tex": INTRO}, {**PAPER, A: b"Revision"}, {A})

    def test_independent_renames_of_the_same_file(self):
        theirs = {**PAPER, "new.tex": INTRO}
        del theirs[A]
        self.conflict({A: None, "moved.tex": INTRO}, theirs, {A})

    def test_local_changes_during_fetch_and_preparation(self):
        self.editor.edit({A: b"First"})
        fetch, prepare = self.client.fetch, self.client.prepare

        def fetching(branch):
            remote = fetch(branch)
            if self.editor.state.local[A] == b"First":
                self.editor.edit({A: b"Second"})
            return remote

        def preparing(parent, files):
            if files[A] == b"Second":
                self.editor.edit({A: b"Third"})
            return prepare(parent, files)

        with patch.object(self.client, "fetch", fetching), \
             patch.object(self.client, "prepare", preparing):
            self.editor.sync()
        self.converged({**PAPER, A: b"Third"}, 2, parent=self.start.confirmed.commit)

    def test_another_worker_cannot_sync_but_can_save(self):
        second = Sync(self.git.reopen(), self.path)
        fetch = self.client.fetch

        def overlap(branch):
            with self.assertRaisesRegex(TransportError, "already in progress"):
                second.sync()
            second.edit({B: b"Another edit"})
            return fetch(branch)

        with patch.object(self.client, "fetch", overlap):
            self.editor.sync()
        self.converged({**PAPER, B: b"Another edit"}, 2)

    def test_competing_push_refetches_and_reparents(self):
        self.editor.edit({B: b"Local"})
        push = self.client.push
        attempts = []

        def compete(snapshot):
            attempts.append(snapshot.commit)
            if len(attempts) == 1:
                self.winner = self.git.publish({**PAPER, A: b"Browser"})
            push(snapshot)

        with patch.object(self.client, "push", compete):
            self.editor.sync()
        self.assertEqual(len(attempts), 2)
        self.converged({**PAPER, A: b"Browser", B: b"Local"}, 3, parent=self.winner.commit)

    def test_push_race_can_turn_into_conflict(self):
        self.editor.edit({A: b"Mine"})
        push = self.client.push

        def compete(snapshot):
            self.winner = self.git.publish({**PAPER, A: b"Theirs"})
            push(snapshot)

        with patch.object(self.client, "push", compete):
            state = self.editor.sync()
        self.assertEqual(state.review.remote, self.winner)
        self.assertEqual(self.restart().local[A], b"Mine")
        self.assertEqual(self.git.tip(), self.winner)
        self.assertEqual(self.git.count(), 2)

    def test_retries_are_bounded(self):
        self.editor.edit({B: b"Local"})
        push = self.client.push

        def always_race(snapshot):
            self.git.publish({**PAPER, A: str(self.git.count()).encode()})
            push(snapshot)

        with patch.object(self.client, "push", always_race), self.assertRaises(TransportError):
            self.editor.sync(attempts=2)
        self.assertEqual(self.git.count(), 3)
        self.assertEqual(self.git.tip().files[B], PAPER[B])
        self.assertTrue(self.restart().pending)
        self.editor.sync()
        self.converged({**PAPER, A: b"2", B: b"Local"}, 4)

    def test_lost_ack_with_later_browser_commit(self):
        self.editor.edit({A: b"Sent"})
        push = self.client.push

        def lost(snapshot):
            push(snapshot)
            raise TransportError("Reply lost")

        with patch.object(self.client, "push", lost), self.assertRaises(TransportError):
            self.editor.sync()
        state = self.restart()
        self.assertTrue(state.pending)
        self.assertEqual(state.confirmed, self.start.confirmed)
        self.assertEqual(state.intent.proposed, self.git.tip())
        # Overwriting the sent line here must not trigger a spurious conflict
        # or re-send the older local version.
        tip = self.git.publish({**PAPER, A: b"Later browser edit"})
        with patch.object(self.client, "push", side_effect=AssertionError("duplicate send")):
            self.editor.sync()
        self.converged(tip.files, 3, parent=state.intent.proposed.commit)

    def test_process_exit_after_send_then_offline_edit(self):
        self.editor.edit({A: b"Sent"})
        task = multiprocessing.get_context("spawn").Process(
            target=crash_after_send, args=(self.client, self.path))
        task.start()
        task.join(30)
        if task.is_alive():
            task.terminate()
            task.join()
            self.fail("Interrupted fixture failed to exit")
        self.assertEqual(task.exitcode, 75)
        state = self.restart()
        self.assertTrue(state.pending)
        self.assertEqual(state.intent.proposed, self.git.tip())
        self.editor.edit({B: b"After restart"})
        with patch.object(self.client, "push", side_effect=AssertionError("duplicate send")):
            recovered = self.editor.sync()
        self.assertTrue(recovered.pending)
        self.assertIsNone(recovered.intent)
        self.assertEqual(recovered.confirmed, self.git.tip())
        self.assertEqual(recovered.local, {**PAPER, A: b"Sent", B: b"After restart"})
        self.editor.sync()
        self.converged(recovered.local, 3, parent=state.intent.proposed.commit)

    def test_typing_after_send_stays_pending(self):
        self.editor.edit({B: b"Sent"})
        tip = self.git.publish({**PAPER, A: INTRO.replace(b"smith2020", b"jones2025")})
        push = self.client.push

        def typing(snapshot):
            push(snapshot)
            self.editor.edit({A: INTRO.replace(b"stable", b"shallow")})

        with patch.object(self.client, "push", typing):
            self.editor.sync()
        state = self.restart()
        self.assertTrue(state.pending)
        self.assertIsNone(state.intent)
        self.assertIsNone(state.review)
        self.assertEqual(state.confirmed, self.git.tip())
        self.assertEqual(state.confirmed.files, {**tip.files, B: b"Sent"})
        self.assertEqual(state.local, {**tip.files, B: b"Sent",
                                      A: tip.files[A].replace(b"stable", b"shallow")})
        self.editor.sync()
        self.converged(state.local, 4, parent=state.confirmed.commit)

    def test_typing_during_send_conflicts_preserve_newer_local_version(self):
        self.editor.edit({B: b"Sent"})
        self.git.publish({**PAPER, A: b"Browser"})
        push = self.client.push

        def typing(snapshot):
            self.editor.edit({A: b"Newer local"})
            push(snapshot)

        with patch.object(self.client, "push", typing):
            self.editor.sync()
        state = self.restart()
        self.assertTrue(state.pending)
        self.assertEqual(state.local[A], b"Newer local")
        self.assertEqual(state.review.mine, state.local)
        self.assertEqual(state.review.base[A], INTRO)
        self.assertEqual(state.review.remote, self.git.tip())
        self.assertEqual(self.git.tip().files[A], b"Browser")
        self.assertEqual(self.git.count(), 3)

    def crash(self, stage, after):
        local = self.editor.edit({A: b"Saved before crash"})
        append = self.editor.journal.append

        def fault(state, **changes):
            if stage not in changes:
                return append(state, **changes)
            if after:
                append(state, **changes)
            raise OSError("simulated interruption")

        with patch.object(self.editor.journal, "append", fault), self.assertRaises(OSError):
            self.editor.sync()
        recovered = self.restart()
        sent = stage == "confirmed"
        self.assertEqual(self.git.count(), 2 if sent else 1)
        self.assertEqual(recovered.pending, not (after and sent))
        self.assertEqual(recovered.local, local.local)
        self.assertEqual(self.editor.journal.read(local.version), local)
        self.editor.sync()
        if recovered.intent:
            self.assertEqual(recovered.intent.proposed, self.git.tip())
        self.converged(local.local, 2, parent=self.start.confirmed.commit)

    def test_crash_before_intent(self):
        self.crash("intent", False)

    def test_crash_after_intent(self):
        self.crash("intent", True)

    def test_crash_before_confirmation(self):
        self.crash("confirmed", False)

    def test_crash_after_confirmation(self):
        self.crash("confirmed", True)

    def test_lost_branch(self):
        local = self.editor.edit({A: b"Unsent"})
        self.git.lose_branch()
        with self.assertRaises(TransportError):
            self.editor.sync()
        self.assertEqual(self.restart(), local)
        self.assertEqual(self.git.origin.git("for-each-ref", "refs/heads"), b"")

    def test_missing_baseline_destination_change_and_rewrite(self):
        with self.assertRaises(UnsafeProject):
            Sync(self.client, self.path.parent / "missing.db")
        local = self.editor.edit({A: b"Unsent"})
        with patch.object(self.client, "destination", "changed"), self.assertRaises(UnsafeProject):
            self.editor.sync()
        other = self.git.rewrite({A: b"Other history"})
        with self.assertRaises(UnsafeProject):
            self.editor.sync()
        self.assertEqual(self.restart(), local)
        self.assertEqual(self.git.tip(), other)

    def test_destination_switched_during_fetch(self):
        self.git.publish({**PAPER, B: b"Incoming"})
        fetch = self.client.fetch

        def switched(branch):
            remote = fetch(branch)
            self.client.destination = "other project"
            return remote

        with patch.object(self.client, "fetch", switched), self.assertRaises(UnsafeProject):
            self.editor.sync()
        self.assertEqual(self.restart(), self.start)

    def test_history_replaced_below_the_fetched_parent(self):
        self.editor.edit({B: b"Unsent"})
        first = self.git.publish({**PAPER, A: b"First"})
        push = self.client.push

        def replace_history(snapshot):
            self.git.rewind(self.start.confirmed.commit)
            self.replacement = self.git.publish({**PAPER, A: b"Replacement"})
            push(snapshot)

        with patch.object(self.client, "push", replace_history), self.assertRaises(UnsafeProject):
            self.editor.sync()
        state = self.restart()
        self.assertEqual(state.intent.parent, first.commit)
        self.assertEqual(state.local[B], b"Unsent")
        with self.assertRaises(UnsafeProject):
            self.editor.sync()
        self.assertEqual(self.git.tip(), self.replacement)
        self.assertEqual(self.git.count(), 2)

    def test_branch_removed_between_fetch_and_push(self):
        local = self.editor.edit({A: b"Unsent"})
        push = self.client.push

        def remove(snapshot):
            self.git.lose_branch()
            push(snapshot)

        with patch.object(self.client, "push", remove), self.assertRaises(TransportError):
            self.editor.sync()
        state = self.restart()
        self.assertTrue(state.pending)
        self.assertEqual(state.local, local.local)
        self.assertEqual(self.git.origin.git("for-each-ref", "refs/heads"), b"")

    def test_two_safe_trees_can_collide_after_merge(self):
        local = self.editor.edit({"images/Photo.png": b"mine"})
        remote = self.git.publish({**PAPER, "images/photo.png": b"theirs"})
        with self.assertRaises(UnsafeProject):
            self.editor.sync()
        self.assertEqual(self.restart(), local)
        self.assertEqual(self.git.tip(), remote)

    def test_unsafe_entry_never_reaches_disk_or_push(self):
        local = self.editor.edit({A: b"Unsent"})
        for path, mode in [("link", "120000"), ("vendor", "160000"), ("run", "100755"),
                           ("PAPER.tex", "100644"), ("../outside", "100644"),
                           (".git/config", "100644"), (b"bad-\xff.tex", "100644")]:
            with self.subTest(path=path):
                self.git.rewind(self.start.confirmed.commit)
                bad = self.git.unsafe(path, mode)
                with self.assertRaises(TransportError):
                    self.editor.sync()
                self.assertEqual(self.restart(), local)
                self.assertEqual(self.git.head(), bad)
                self.assertFalse((self.git.root / "outside").exists())


class Master(Main):
    branch = "master"


class Boundaries(unittest.TestCase):
    def test_fixture_is_independent_of_host_git_settings(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {
            "GIT_DIR": "/absent", "GIT_WORK_TREE": "/absent",
            "GIT_ALLOW_PROTOCOL": "none", "GIT_CONFIG_COUNT": "invalid",
            "GIT_AUTHOR_NAME": "Unexpected", "GIT_COMMITTER_NAME": "Unexpected",
        }):
            files = {**PAPER, ".gitattributes": b"* text eol=lf\n"}
            git = Fixture(Path(folder), "main", files)
            sync = Sync.link(git.client, Path(folder) / "state.db")
            git.publish({**files, A: b"New\r\n"})
            sync.edit({B: b"Change\r\n"})
            sync.sync()
            self.assertEqual(git.tip().files, {**files, A: b"New\r\n", B: b"Change\r\n"})
            authors = git.origin.git("log", "--format=%an %cn", git.ref)
            self.assertEqual(authors, b"editor editor\nbrowser browser\norigin origin\n")

    def test_reject_unsafe_paths(self):
        for paths in [("",), ("../a",), ("a/../b",), ("a//b",), ("/outside",),
                      ("C:/drive",), ("a\\b",), ("dir/.GiT/config",), ("git~1/data",),
                      ("a", "a/b"), ("x/y", "X"), ("A/p", "a/q"), ("é", "e\u0301"),
                      ("a/.gitmodules",), ("a\0b",), (".g\u200cit/a",)]:
            with self.subTest(paths=paths), self.assertRaises(UnsafeProject):
                validate_paths(paths)
        validate_paths(["a/one.tex", "b/one.tex", "a/three.tex", "Κεφάλαιο 1.tex"])
