"""Private Overleaf worker. All exchanges here are in memory, never on the network."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from overleaf_sync import Snapshot
from overleaf_transport import TransportFailure
from overleaf_worker import overleaf, pilot, response, simulation
from project_store import Store


FIRST = "https://git.overleaf.com/" + "a" * 24
SECOND = "https://git.overleaf.com/" + "b" * 24
TOKENS = {FIRST: "synthetic-alpha", SECOND: "synthetic-beta"}
ROOT, CHAPTER = "report.tex", "results/model.tex"
FILES = {
    ROOT: (b"\\documentclass{article}\r\n\\usepackage{todonotes}\r\n\\usepackage{setspace}\r\n"
           b"\\doublespacing\r\n\\begin{document}\r\n\\input{results/model}\r\n\\end{document}\r\n"),
    CHAPTER: b"First observation. The solution is blue.\\todo{Verify.}\r\n",
    "supplement.tex": b"\\documentclass{report}\n\\begin{document}Extra\\end{document}\n",
    "archive/dataset.bin": b"\x00\xff",
}


class Remote:
    def __init__(self, url, branch, files):
        self.destination = url
        self.history = [Snapshot(branch, "1" * 40, "2" * 40, files)]

    def fetch(self, branch=None):
        tip = self.history[-1]
        if branch is not None and branch != tip.branch:
            raise AssertionError("Changed branch")
        return tip

    def is_ancestor(self, older, newer):
        commits = [s.commit for s in self.history]
        return commits.index(older) <= commits.index(newer)

    def prepare(self, parent, files):
        if parent != self.fetch():
            raise AssertionError("Stale revision")
        n = len(self.history)
        return Snapshot(parent.branch, f"{n*2+1:040x}", f"{n*2+2:040x}", dict(files))

    def push(self, snapshot):
        self.history.append(snapshot)


class LinkedProjects(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.store = Store(self.folder / "live")
        self.remotes = {FIRST: Remote(FIRST, "master", FILES),
                        SECOND: Remote(SECOND, "main", {**FILES, CHAPTER: b"Second paper.\n"})}

        def adapter(directory, destination, token):
            self.assertEqual(directory, self.store.directory / ("endpoint-" + destination[-24:]))
            self.assertEqual(token, TOKENS[destination])
            return self.remotes[destination]

        self.transport = self.enterContext(patch("overleaf_worker.OverleafTransport", side_effect=adapter))

    def call(self, op, url=None, **fields):
        if url:
            fields["url"] = url
            if op in ("inspect", "connect", "sync"):
                fields["token"] = TOKENS[url]
        result = response(self.store, dict(op=op, **fields), overleaf)
        for fake in TOKENS.values():
            self.assertNotIn(fake, json.dumps(result))
        return result

    def open(self, url, root=ROOT):
        inspected = self.call("inspect", url)
        self.assertEqual(inspected["roots"], [ROOT, "supplement.tex"])
        linked = self.call("connect", url, root=root, approval=inspected["approval"], trusted=True)
        self.assertFalse(linked["allowPush"] or linked["automatic"])
        self.assertEqual(linked["destination"], url)
        return linked

    def test_two_projects_keep_independent_approvals_credentials_and_bytes(self):
        a = self.open(FIRST)
        b = self.open(SECOND)
        self.assertNotEqual(a["id"], b["id"])
        self.assertEqual((a["branch"], b["branch"]), ("master", "main"))
        local = FILES[CHAPTER].replace(b"blue", b"green")
        self.store.save(a["id"], a["version"], {CHAPTER: local}, active=CHAPTER, draft=None)
        self.store.save(b["id"], b["version"], {CHAPTER: b"Second revision."}, active=CHAPTER, draft=None)
        self.transport.reset_mock()
        self.assertEqual(self.call("sync", SECOND, id=a["id"]), {"error": "invalidHost"})
        self.transport.assert_not_called()
        self.assertEqual(self.call("sync", FIRST, id=a["id"]), {"error": "warning"})
        self.call("configure", id=a["id"], allowPush=True)
        self.assertEqual(self.call("sync", SECOND, id=b["id"]), {"error": "warning"})
        remote = self.remotes[FIRST]
        changes = {**FILES, CHAPTER: FILES[CHAPTER].replace(b"First", b"New")}
        remote.push(remote.prepare(remote.fetch(), changes))
        staged = self.call("sync", FIRST, id=a["id"])
        self.assertEqual(staged["changes"], [CHAPTER])
        args = dict(id=a["id"], ticket=staged["ticket"], version=staged["version"])
        self.assertEqual(self.call("apply", **args), {"error": "trust"})
        self.assertFalse(self.call("apply", trusted=True, **args)["pending"])
        expected = {**FILES, CHAPTER: local.replace(b"First", b"New")}
        self.assertEqual(self.store.read(a["id"]).files, expected)
        self.assertEqual(remote.fetch().files, expected)
        self.assertEqual(self.remotes[SECOND].fetch().files[CHAPTER], b"Second paper.\n")
        self.assertEqual(self.store.read(b["id"]).files[CHAPTER], b"Second revision.")
        self.assertFalse(self.call("sync", FIRST, id=a["id"])["pending"])
        self.assertEqual(len(remote.history), 3)
        for path in self.store.directory.rglob("*"):
            if path.is_file():
                for fake in TOKENS.values():
                    self.assertNotIn(fake.encode(), path.read_bytes())

    def test_approval_is_bound_to_project_revision_and_explicit_root(self):
        self.remotes[SECOND] = Remote(SECOND, "master", FILES)
        inspected = self.call("inspect", FIRST)
        options = dict(approval=inspected["approval"], root="supplement.tex")
        self.assertEqual(self.call("connect", SECOND, **options, trusted=True), {"error": "trust"})
        self.assertEqual(self.call("connect", FIRST, **options), {"error": "trust"})
        self.assertEqual(self.call("connect", FIRST, approval=options["approval"],
                                   root=CHAPTER, trusted=True), {"error": "mainFile"})
        remote = self.remotes[FIRST]
        remote.push(remote.prepare(remote.fetch(), {**FILES, "notes.txt": b"New content"}))
        self.assertEqual(self.call("connect", FIRST, **options, trusted=True), {"error": "trust"})
        self.assertEqual(self.call("projects"), {"projects": []})
        linked = self.open(FIRST, "supplement.tex")
        self.assertEqual(self.store.read(linked["id"]).root, "supplement.tex")

    def test_local_picker_preserves_disconnected_copies_and_reopens_offline(self):
        a = self.open(FIRST)
        b = self.open(SECOND, "supplement.tex")
        self.store.save(a["id"], a["version"], {CHAPTER: b"Private pending text."},
                        active=CHAPTER, draft="Private draft.")
        self.store.save(b["id"], b["version"], {"supplement.tex": b"Local supplement."},
                        active="supplement.tex", draft=None)
        self.call("configure", id=b["id"], disconnect=True)
        self.store = Store(self.store.directory)
        self.store.create(FILES, ROOT)  # A managed project without a connection.
        (self.store.directory / ("e" * 32)).mkdir()  # Interrupted before linking.
        self.transport.reset_mock()
        self.assertEqual(self.call("lookup", FIRST.replace("//", "//git@"))["id"], a["id"])
        self.assertEqual(self.call("lookup", SECOND), {"new": True})
        self.assertEqual(self.call("projects"), {"projects": [
            dict(id=a["id"], destination=FIRST, root=ROOT, connected=True, pending=True,
                 lastSuccess=a["lastSuccess"]),
            dict(id=b["id"], destination=SECOND, root="supplement.tex", connected=False, pending=False,
                 lastSuccess=b["lastSuccess"]),
        ]})
        self.transport.assert_not_called()
        self.assertEqual(self.call("sync", SECOND, id=b["id"]), {"error": "disconnected"})
        again = self.open(SECOND)
        self.assertNotEqual(again["id"], b["id"])
        self.assertEqual(self.store.read(b["id"]).files["supplement.tex"], b"Local supplement.")
        self.assertEqual(self.store.read(again["id"]).files["supplement.tex"], FILES["supplement.tex"])
        self.assertEqual(len(self.call("projects")["projects"]), 3)
        self.assertEqual(self.store.read(a["id"]).draft, "Private draft.")

    def test_git_needed_before_token_for_new_project_but_not_offline_reopen(self):
        saved = self.open(FIRST)
        self.transport.reset_mock()
        with patch("overleaf_worker.probe_git", side_effect=TransportFailure("missingGit")) as probe:
            self.assertEqual(self.call("lookup", FIRST)["id"], saved["id"])
            self.assertEqual(self.call("projects")["projects"][0]["id"], saved["id"])
            probe.assert_not_called()
            self.assertEqual(self.call("lookup", SECOND), {"error": "missingGit"})
            probe.assert_called_once_with()
        self.transport.assert_not_called()

    def test_manual_by_default_and_destination_validation_before_network(self):
        pid = self.open(FIRST)["id"]
        self.transport.reset_mock()
        for op in ("sampleChange", "sampleChapter", "bindPilot"):
            self.assertEqual(self.call(op), {"error": "disabled"})
        for op in ("sync", "apply", "inspect", "configure", "connect", "resolve", "review"):
            self.assertEqual(self.call(op, id=pid, background=True), {"error": "disabled"})
        self.assertEqual(self.call("sync", FIRST, id=pid, automatic=True), {"error": "disabled"})
        self.assertEqual(self.call("lookup", "https://git.overleaf.com.example.com/" + "a" * 24),
                         {"error": "invalidHost"})
        self.transport.assert_not_called()

    @patch("overleaf_exchange.time", return_value=1000)
    def test_automatic_opt_in_is_atomic_per_link_and_persistent(self, clock):
        first = self.open(FIRST)
        second = self.open(SECOND)
        pid = first["id"]
        self.transport.reset_mock()
        self.assertEqual(self.call("configure", id=pid, automatic=True), {"error": "warning"})
        for invalid in (dict(automatic=True, allowPush=True), dict(automatic=False, allowPush=True),
                        dict(automatic=True, allowPush=True, intervalMinutes=1),
                        dict(automatic=True, allowPush=True, intervalMinutes=True),
                        dict(automatic=True, allowPush=False, intervalMinutes=10),
                        dict(automatic=False, allowPush=True, intervalMinutes=10),
                        dict(automatic=True, allowPush=True, intervalMinutes=10, disconnect=True)):
            self.assertEqual(self.call("configure", id=pid, **invalid), {"error": "invalid"})
        status = self.call("status", id=pid)
        self.assertFalse(status["allowPush"] or status["automatic"])
        self.call("configure", id=pid, automatic=True, intervalMinutes=15, allowPush=True)
        self.store = Store(self.store.directory)
        self.assertTrue(self.call("lookup", FIRST)["automatic"])
        self.assertEqual(self.call("lookup", FIRST)["nextAutomatic"], 1900)
        self.assertEqual(self.call("sync", SECOND, id=second["id"], background=True,
                                   version=second["version"]), {"error": "disabled"})
        for minutes in (15, 30, 60, 10):
            state = self.call("configure", id=pid, automatic=True, intervalMinutes=minutes)
            self.assertEqual(state["nextAutomatic"], 1000 + minutes * 60)
        clock.return_value = 1600
        args = dict(id=pid, background=True)
        self.assertEqual(self.call("sync", SECOND, **args), {"error": "invalidHost"})
        self.assertEqual(self.call("sync", FIRST, **args), {"error": "stale"})
        self.call("configure", id=pid, paused=True)
        self.assertEqual(self.call("sync", FIRST, **args), {"error": "paused"})
        self.call("configure", id=pid, paused=False)
        draft = self.store.save(pid, first["version"], {}, active=CHAPTER, draft="Not ready")
        self.assertEqual(self.call("sync", FIRST, version=draft.version, **args), {"error": "draft"})
        saved = self.store.save(pid, draft.version, {CHAPTER: b"Changed"}, active=CHAPTER, draft=None)
        self.assertEqual(self.call("sync", FIRST, version=draft.version, **args), {"error": "stale"})
        self.transport.assert_not_called()
        stage = self.call("sync", FIRST, version=saved.version, **args)
        self.assertEqual(stage["changes"], [])
        self.assertEqual(self.remotes[FIRST].fetch().files[CHAPTER], b"Changed")
        receipt = dict(version=saved.version, ticket=stage["ticket"], **args)
        self.call("configure", id=pid, automatic=False)
        self.assertEqual(self.call("apply", **receipt), {"error": "disabled"})
        self.call("configure", id=pid, automatic=True)
        self.assertFalse(self.call("apply", **receipt)["pending"])
        self.assertFalse(self.call("configure", id=pid, allowPush=False)["automatic"])
        self.assertEqual(self.call("sync", FIRST, **args), {"error": "disabled"})
        self.call("configure", id=pid, automatic=True, allowPush=True, intervalMinutes=30)
        self.assertFalse(self.call("configure", id=pid, disconnect=True)["automatic"])
        self.assertEqual(self.call("sync", FIRST, **args), {"error": "disconnected"})
        self.transport.assert_called_once()

    @patch("overleaf_exchange.time", return_value=1000)
    def test_local_interval_across_launches_is_separate_from_server_cooldown(self, clock):
        linked = self.open(FIRST)
        args = dict(id=linked["id"], version=linked["version"])
        self.call("configure", id=linked["id"], automatic=True, allowPush=True, intervalMinutes=10)
        self.transport.reset_mock()
        clock.return_value = 1599
        self.assertTrue(self.call("sync", FIRST, background=True, **args)["deferred"])
        self.transport.assert_not_called()
        clock.return_value = 1600
        with patch.object(self.remotes[FIRST], "fetch", side_effect=TransportFailure("offline")):
            self.assertEqual(self.call("sync", FIRST, background=True, **args), {"error": "offline"})
        clock.return_value = 1601
        self.store = Store(self.store.directory)
        state = self.call("sync", FIRST, background=True, **args)
        self.assertTrue(state["deferred"])
        self.assertEqual((state["retryUntil"], state["nextAutomatic"], state["lastSuccess"]), (0, 2200, 1000))
        self.transport.assert_called_once()
        self.assertEqual(self.call("sync", FIRST, **args)["nextAutomatic"], 2201)
        clock.return_value = 2201
        throttled = TransportFailure("rateLimited", retry_after=1234)
        with patch.object(self.remotes[FIRST], "fetch", side_effect=throttled):
            self.assertEqual(self.call("sync", FIRST, background=True, **args),
                             {"error": "rateLimited", "retryAfter": 1234})
        self.transport.reset_mock()
        self.store = Store(self.store.directory)
        clock.return_value += 1
        for background in (False, True):
            self.assertEqual(self.call("sync", FIRST, background=background, **args),
                             {"error": "rateLimited", "retryAfter": 1233})
        self.transport.assert_not_called()
        clock.return_value += 1233
        self.assertEqual(self.call("sync", FIRST, background=True, **args)["lastSuccess"], 3435)
        self.transport.assert_called_once()

    @patch("overleaf_exchange.time", return_value=1000)
    def test_typing_during_scheduled_fetch_and_push_never_sends_a_newer_capture(self, clock):
        linked = self.open(FIRST)
        pid = linked["id"]
        self.call("configure", id=pid, automatic=True, intervalMinutes=10, allowPush=True)
        remote = self.remotes[FIRST]
        fetch, push = remote.fetch, remote.push

        def edit(text):
            return self.store.save(pid, self.store.read(pid).version, {CHAPTER: text}, active=CHAPTER, draft=None)

        def scheduled():
            state = self.call("status", id=pid)
            clock.return_value = state["nextAutomatic"]
            return self.call("sync", FIRST, id=pid, version=state["version"], background=True)

        def typing_during_fetch(branch):
            tip = fetch(branch)
            edit(b"Second version")
            return tip

        def typing_during_push(snapshot):
            edit(b"Third version")
            push(snapshot)

        edit(b"First version")
        with patch.object(remote, "fetch", side_effect=typing_during_fetch) as fetched:
            deferred = scheduled()
            self.assertTrue(deferred["deferred"] and deferred["pending"])
            self.assertEqual(deferred["lastSuccess"], 1000)
            fetched.assert_called_once()
        self.assertEqual(len(remote.history), 1)
        with patch.object(remote, "push", side_effect=typing_during_push):
            staged = scheduled()
        self.assertEqual(remote.fetch().files[CHAPTER], b"Second version")
        self.store = Store(self.store.directory)
        receipt = self.call("apply", id=pid, version=staged["version"], ticket=staged["ticket"], background=True)
        self.assertTrue(receipt["pending"])
        self.assertEqual(self.store.read(pid).files[CHAPTER], b"Third version")
        latest = scheduled()
        accepted = self.call("apply", id=pid, version=latest["version"], ticket=latest["ticket"], background=True)
        self.assertFalse(accepted["pending"])
        self.assertFalse(scheduled()["pending"])
        self.assertEqual(remote.fetch().files[CHAPTER], b"Third version")
        self.assertEqual(len(remote.history), 3)

    @patch("overleaf_exchange.time", return_value=1000)
    def test_automatic_incoming_changes_and_conflicts_require_manual_review(self, clock):
        linked = self.open(FIRST)
        pid = linked["id"]
        self.call("configure", id=pid, automatic=True, intervalMinutes=10, allowPush=True)
        remote = self.remotes[FIRST]
        incoming = {**FILES, CHAPTER: FILES[CHAPTER].replace(b"blue", b"red"), "style.sty": b"% New"}
        remote.push(remote.prepare(remote.fetch(), incoming))
        clock.return_value = 1600
        tick = dict(id=pid, background=True, version=linked["version"])
        staged = self.call("sync", FIRST, **tick)
        self.assertEqual(staged["changes"], [CHAPTER, "style.sty"])
        self.store = Store(self.store.directory)
        self.transport.reset_mock()
        clock.return_value += 600
        self.assertEqual(self.call("apply", trusted=True, ticket=staged["ticket"], **tick), {"error": "review"})
        self.assertEqual(self.call("sync", FIRST, **tick), {"error": "review"})
        self.transport.assert_not_called()
        self.assertEqual(self.store.read(pid).files, FILES)
        manual = self.call("sync", FIRST, id=pid)
        accepted = self.call("apply", id=pid, ticket=manual["ticket"], version=manual["version"], trusted=True)
        self.assertEqual(self.store.read(pid).files, incoming)
        local = incoming[CHAPTER].replace(b"red", b"yellow")
        saved = self.store.save(pid, accepted["version"], {CHAPTER: local}, active=CHAPTER, draft=None)
        remote.push(remote.prepare(remote.fetch(), {**incoming, CHAPTER: incoming[CHAPTER].replace(b"red", b"green")}))
        clock.return_value += 600
        tick["version"] = saved.version
        review = self.call("sync", FIRST, **tick)
        self.assertTrue(review["reviewID"])
        self.transport.reset_mock()
        clock.return_value += 600
        self.assertEqual(self.call("sync", FIRST, **tick), {"error": "review"})
        self.transport.assert_not_called()
        self.assertEqual(self.store.read(pid).files[CHAPTER], local)
        self.assertEqual(len(remote.history), 3)

    def test_picker_reads_each_manifest_once_and_keeps_healthy_projects_accessible(self):
        first = self.open(FIRST)
        second = self.open(SECOND, "supplement.tex")
        self.assertEqual(second["root"], "supplement.tex")
        self.transport.reset_mock()
        with patch.object(self.store, "_current", wraps=self.store._current) as read, \
                patch("project_store._Files.__getitem__", side_effect=AssertionError("Read project files")):
            self.assertEqual(len(self.call("projects")["projects"]), 2)
            self.assertEqual(read.call_count, 2)
        folder = self.store.directory / first["id"]
        for name in ("HEAD", "EXCHANGE"):
            with self.subTest(name=name):
                original = (folder / name).read_bytes()
                (folder / name).write_bytes(b"damaged")
                result = self.call("projects")
                self.assertEqual(result["unavailable"], 1)
                self.assertEqual([row["id"] for row in result["projects"]], [second["id"]])
                self.assertEqual(self.call("lookup", SECOND)["id"], second["id"])
                if name == "EXCHANGE":
                    self.assertEqual(self.call("lookup", FIRST), {"error": "history"})
                self.assertEqual((folder / name).read_bytes(), b"damaged")
                (folder / name).write_bytes(original)
        self.assertEqual(len(self.call("projects")["projects"]), 2)
        self.transport.assert_not_called()

    def test_distributed_worker_rejects_developer_modes_before_creating_store(self):
        runtime = self.folder / "In Situ TeX.app"
        runtime.mkdir()
        for name in ("overleaf_worker", "overleaf_exchange", "overleaf_sync", "overleaf_merge",
                     "overleaf_transport", "project_paths", "project_inputs", "project_store",
                     "project_folders", "working_files"):
            shutil.copyfile(Path(__file__).with_name(name + ".py"), runtime / (name + ".py"))
        store = self.folder / "Saved Papers"
        command = [sys.executable, "-EsB", str(runtime / "overleaf_worker.py"), "--store", str(store)]
        for flag in ("--simulate", "--pilot", "--overleaf"):
            result = subprocess.run(command + [flag], text=True, cwd="/", capture_output=True,
                                    input=json.dumps(dict(op="projects")), timeout=10)
            if flag == "--overleaf":
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(json.loads(result.stdout), {"projects": []})
                self.assertEqual((store / "OVERLEAF").read_bytes(), b"manual-v1")
            else:
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertFalse(store.exists())

    def test_worker_modes_cannot_share_a_store(self):
        command = [sys.executable, "-EsB", str(Path(__file__).with_name("overleaf_worker.py").resolve()),
                   "--store", str(self.store.directory)]
        for flags in (["--over"], ["--simulate", "--overleaf"], ["--pilot", "--overleaf"], ["--overleaf"]):
            process = subprocess.run(command + flags, text=True, cwd="/", capture_output=True,
                                     input=json.dumps(dict(op="projects")))
            if flags == ["--overleaf"]:
                self.assertEqual(process.returncode, 0)
                self.assertEqual(json.loads(process.stdout), {"projects": []})
            else:
                self.assertNotEqual(process.returncode, 0)
        self.assertEqual(response(self.store, dict(op="projects"), simulation), {"error": "disabled"})
        self.assertEqual(response(self.store, dict(op="bindPilot", url=FIRST), pilot), {"error": "disabled"})
        demo = Store(self.folder / "demo")
        self.assertEqual(response(demo, dict(op="projects"), simulation), {"projects": []})
        self.assertEqual(response(demo, dict(op="projects"), overleaf), {"error": "disabled"})
        other = Store(self.folder / "pilot")
        self.assertEqual(response(other, dict(op="bindPilot", url=FIRST), pilot), {"bound": True})
        self.assertEqual(response(other, dict(op="projects"), overleaf), {"error": "disabled"})
        (self.store.directory / "OVERLEAF").write_bytes(b"invalid")
        self.assertEqual(self.call("inspect", FIRST), {"error": "disabled"})
        self.transport.assert_not_called()
