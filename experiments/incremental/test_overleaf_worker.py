"""Native channel and offline transport tests. No HTTP requests or credentials."""
from pathlib import Path
import json
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import overleaf_transport as git
from overleaf_exchange import Exchange, ExchangeError, find
from overleaf_test_git import Fixture, _Client
from overleaf_worker import DEMO, OTHER, channel, demo_files, response, simulation
from project_store import Store
from project_worker import request

TOKEN = "fixture-only:do-not-record-92"


class NativeWorkerTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.store = Store(self.root / "store")
        self.fields = {"url": DEMO, "token": TOKEN}
        self.project = None
        self.factory = simulation

    def call(self, op, **values):
        args = {"id": self.project, **self.fields, "op": op, **values}
        result = response(self.store, args, self.factory)
        self.assertNotIn(TOKEN, json.dumps(result))
        return result

    def connect(self, root="main.tex"):
        inspection = self.call("inspect")
        self.assertNotIn("error", inspection)
        self.assertEqual(find(self.store, DEMO), None)
        options = dict(root=root, trusted=True, approval=inspection["approval"])
        connected = self.call("connect", **options)
        self.project = connected["id"]
        self.assertEqual(self.call("lookup"), connected)
        return connected

    def test_worker_requires_explicit_simulator_and_ignores_untrusted_options(self):
        command = [sys.executable, "-EsB", str(Path(__file__).with_name("overleaf_worker.py").resolve()),
                   "--store", str(self.store.directory)]
        for flag in [[], ["--simulate"]]:
            message = json.dumps({"op": "inspect", "url": DEMO[:-1] + "9", "token": TOKEN,
                                  "factory": "https", "store": "../../outside"})
            process = subprocess.run(command + flag, input=message, capture_output=True, text=True, cwd="/")
            self.assertNotIn(TOKEN, process.stdout + process.stderr)
            if flag:
                self.assertEqual(process.stderr, "")
                self.assertEqual(json.loads(process.stdout), {"error": "demo"})
            else:
                self.assertNotEqual(process.returncode, 0)
        self.assertEqual(self.call("inspect", url="file:///tmp/project"), {"error": "invalidHost"})

    def test_inspection_does_not_compile_or_accept_changed_inputs(self):
        fixture = Fixture(self.root, "master", {**demo_files(DEMO), "other.tex": b"\\documentclass{report}"})
        fixture.client.destination = DEMO
        self.factory = lambda *_: fixture.client
        inspection = self.call("inspect")
        self.assertEqual(inspection["roots"], ["main.tex", "other.tex"])
        self.assertEqual(inspection["paths"], sorted(fixture.tip().files))
        options = dict(root="main.tex", approval=inspection["approval"])
        self.assertEqual(self.call("connect", **options), {"error": "trust"})
        fixture.publish({**fixture.tip().files, "classes/author.sty": b"% changed"})
        self.assertEqual(self.call("connect", **options, trusted=True), {"error": "trust"})
        self.assertIsNone(find(self.store, DEMO))
        self.assertEqual(self.connect()["branch"], "master")
        self.assertEqual(self.store.read(self.project).root, "main.tex")
        with patch("overleaf_worker.probe_git", side_effect=git.TransportFailure("missingGit")):
            self.factory = simulation
            self.assertEqual(self.call("lookup")["id"], self.project)
            self.assertEqual(self.call("sync"), {"error": "missingGit"})
        self.assertEqual(self.call("sync", url=OTHER), {"error": "invalidHost"})

    def test_auth_and_read_only_before_transport_start(self):
        self.connect()
        for code in ("auth", "readOnly"):
            def fail(*args):
                raise git.TransportFailure(code)
            self.factory = fail
            self.assertEqual(self.call("sync"), {"error": code})
            self.assertTrue(self.call("status")["paused"])
            self.assertFalse(self.call("configure", paused=False)["paused"])
        def invalid(*args):
            raise RuntimeError(TOKEN)
        self.factory = invalid
        self.assertEqual(self.call("sync"), {"error": "failed"})
        self.assertTrue(self.store.read(self.project).trusted)

    def test_background_opt_in_and_interval_are_per_project_and_survive_reopen(self):
        self.connect()
        # Recreate a phase 3 journal entry that lacks scheduling fields.
        old = Exchange(self.store, self.project)
        data, _ = old._read()
        del data["automatic"], data["intervalMinutes"]
        old._write(data)
        self.assertFalse(self.call("status")["automatic"])
        self.assertEqual(self.call("status")["intervalMinutes"], 10)
        for invalid in (dict(automatic=1), dict(automatic="true"), dict(automatic=None),
                        dict(intervalMinutes="10"), dict(intervalMinutes=True),
                        dict(intervalMinutes=1), dict(intervalMinutes=60.0),
                        dict(automatic=True, intervalMinutes=0), dict(automatic=True, allowPush=True)):
            self.assertEqual(self.call("configure", **invalid), {"error": "invalid"})
        self.assertFalse(self.call("status")["automatic"])
        self.assertFalse(self.call("sync")["pending"])  # Manual remains available.
        for interval in (60, 10, 30, 15):
            result = self.call("configure", automatic=True, intervalMinutes=interval)
            self.assertEqual(result["intervalMinutes"], interval)
            self.assertTrue(result["automatic"])
            self.assertFalse(result["allowPush"])
        self.store = Store(self.store.directory)
        self.assertEqual(self.call("lookup")["intervalMinutes"], 15)
        self.assertTrue(self.call("lookup")["automatic"])
        first = self.project
        self.fields["url"] = OTHER
        self.project = None
        other = self.call("inspect")
        second = self.call("connect", root="main.tex", approval=other["approval"], trusted=True)
        self.assertFalse(second["automatic"])
        self.assertEqual(second["intervalMinutes"], 10)
        self.assertTrue(Exchange(self.store, first).status()["automatic"])
        self.assertFalse(self.call("configure", disconnect=True, id=first)["automatic"])

    def test_background_guards_run_before_git_and_cannot_select_live_transport(self):
        initial = self.connect()
        def blocked(reason, **fields):
            self.assertEqual(self.call("sync", background=True, **fields), {"error": reason})

        with patch("overleaf_worker.probe_git") as git_probe:
            blocked("disabled")
            self.assertEqual(self.call("sync", background=1), {"error": "invalid"})
            self.assertEqual(self.call("inspect", background=True), {"error": "disabled"})
            self.call("configure", automatic=True)
            with patch.object(git, "_invoke", side_effect=AssertionError) as invoke:
                self.factory = git.OverleafTransport
                blocked("disabled")
                # Even direct calls that bypass the worker cannot use its
                # HTTPS adapter in an unattended exchange.
                remote = git.OverleafTransport(self.root, DEMO, TOKEN)
                with self.assertRaises(ExchangeError) as failure:
                    Exchange(self.store, self.project).stage_with(lambda: remote, background=True)
                self.assertEqual(failure.exception.code, "disabled")
                invoke.assert_not_called()
                self.factory = simulation
            with channel(self.store, DEMO):
                blocked("busy")
                self.assertEqual(self.call("sync"), {"error": "busy"})
            self.call("configure", paused=True)
            blocked("paused")
            self.call("configure", paused=False)
            saved = self.store.save(self.project, initial["version"], {}, active="main.tex", draft="Draft")
            blocked("draft")
            saved = self.store.save(self.project, saved.version, {"chapters/a.tex": b"Edit"},
                                    active="main.tex", draft=None)
            blocked("warning")
            self.call("configure", allowPush=True)
            blocked("stale", version=initial["version"])
            self.store.save(self.project, saved.version, {"chapters/a.tex": b"Changed elsewhere"},
                            active="main.tex", draft=None, external=True)
            blocked("trust")
            self.call("configure", disconnect=True)
            blocked("disconnected")
            git_probe.assert_not_called()

    def test_background_send_advances_receipt_but_incoming_files_require_manual_trust(self):
        initial = self.connect()
        self.call("configure", automatic=True)
        self.call("configure", allowPush=True)
        name = "chapters/a.tex"
        edited = demo_files(DEMO)[name].replace(b"blue", b"green")
        saved = self.store.save(self.project, initial["version"], {name: edited}, active=name, draft=None)
        stage = self.call("sync", background=True, version=saved.version)
        self.assertEqual(stage["changes"], [])
        self.assertEqual(self.call("sampleChapter")["source"], edited.decode())
        args = dict(version=stage["version"], ticket=stage["ticket"], background=True)
        self.call("configure", automatic=False)
        self.assertEqual(self.call("apply", **args), {"error": "disabled"})
        self.call("configure", automatic=True)
        accepted = self.call("apply", **args)
        self.assertFalse(accepted["pending"])
        self.assertEqual(accepted["generation"], saved.generation)
        self.assertNotIn("editor", accepted)
        self.assertFalse(self.call("sync", background=True)["pending"])

        # A collaborator edits while this client has no local changes.
        peer = self.call("sampleChapter")
        incoming = peer["source"].replace("12 units", "19 units")
        self.call("sampleChange", commit=peer["commit"], source=incoming)
        stage = self.call("sync", background=True)
        self.assertEqual(stage["changes"], [name])
        with patch("overleaf_worker.probe_git") as git_probe:
            self.assertEqual(self.call("apply", background=True, trusted=True,
                                       version=stage["version"], ticket=stage["ticket"]),
                             {"error": "review"})
            self.assertEqual(self.call("sync", background=True), {"error": "review"})
            git_probe.assert_not_called()
        self.assertEqual(self.store.read(self.project).files[name], edited)
        self.assertEqual(self.call("status")["ticket"], stage["ticket"])
        manual = self.call("sync")
        accepted = self.call("apply", version=manual["version"], ticket=manual["ticket"], trusted=True)
        self.assertEqual(accepted["editor"]["files"][name], incoming)

    def test_background_never_uses_pending_resolution_or_sends_conflicts(self):
        initial = self.connect()
        self.call("configure", automatic=True)
        self.call("configure", allowPush=True)
        name = "chapters/a.tex"
        peer = self.call("sampleChapter")
        theirs = peer["source"].replace("12 units", "18 units")
        mine = peer["source"].replace("12 units", "17 units")
        self.call("sampleChange", commit=peer["commit"], source=theirs)
        self.store.save(self.project, initial["version"], {name: mine.encode()}, active=name, draft=None)
        review = self.call("sync", background=True)["reviewID"]
        self.assertIsInstance(review, str)
        with patch("overleaf_worker.probe_git") as git_probe:
            self.assertEqual(self.call("sync", background=True), {"error": "review"})
            resolved = self.call("resolve", reviewID=review, choices={name: {"choice": "mine"}})
            self.assertTrue(resolved["ready"])
            self.assertEqual(self.call("sync", background=True), {"error": "review"})
            git_probe.assert_not_called()
        self.assertEqual(self.call("sampleChapter")["source"], theirs)
        self.assertEqual(self.store.read(self.project).files[name], mine.encode())

    def test_server_cooldown_blocks_manual_auto_and_relink_across_processes(self):
        self.connect()
        self.call("configure", automatic=True)
        future = 4_000_000_000
        with patch("overleaf_exchange.time", return_value=future), \
                patch.object(_Client, "fetch", side_effect=git.TransportFailure("server", retry_after=1234)):
            self.assertEqual(self.call("sync", background=True), {"error": "server", "retryAfter": 1234})
        self.assertEqual(self.call("lookup")["retryUntil"], future + 1234)
        self.assertFalse(self.call("status")["paused"])
        command = [sys.executable, "-EsB", str(Path(__file__).with_name("overleaf_worker.py").resolve()),
                   "--store", str(self.store.directory), "--simulate"]
        for automatic in [True, False]:
            message = dict(self.fields, op="sync", background=automatic, id=self.project)
            result = subprocess.run(command, input=json.dumps(message), text=True, capture_output=True, cwd="/",
                                    check=True)
            self.assertEqual(json.loads(result.stdout)["error"], "rateLimited")
            self.assertNotIn(TOKEN, result.stdout + result.stderr)
        with patch("overleaf_exchange.time", return_value=future + 1233.5), \
                patch("overleaf_worker.probe_git") as git_probe:
            remaining = {"error": "rateLimited", "retryAfter": 1}
            self.assertEqual(self.call("sync", background=True), remaining)
            self.assertEqual(self.call("sync"), remaining)
            self.call("configure", disconnect=True)
            self.assertEqual(self.call("inspect"), remaining)
            git_probe.assert_not_called()
        with patch("overleaf_exchange.time", return_value=future + 1234):
            self.assertEqual(self.connect()["retryUntil"], 0)

    def test_transients_keep_pending_files_and_auth_failures_pause(self):
        initial = self.connect()
        self.call("configure", automatic=True)
        self.call("configure", allowPush=True)
        name = "chapters/a.tex"
        self.store.save(self.project, initial["version"], {name: b"Unsent"}, active=name, draft=None)
        for code in ("server", "offline", "rateLimited", "auth", "readOnly"):
            with patch.object(_Client, "fetch", side_effect=git.TransportFailure(code)):
                self.assertEqual(self.call("sync", background=True), {"error": code})
            status = self.call("status")
            self.assertEqual(status["paused"], code in ("auth", "readOnly"))
            self.assertEqual(status["retryUntil"], 0)
            self.assertTrue(status["pending"])
            self.assertEqual(self.store.read(self.project).files[name], b"Unsent")
            self.call("configure", paused=False)

    def test_throttle_after_send_retains_later_typing_without_duplicate_push(self):
        initial = self.connect()
        self.call("configure", automatic=True)
        self.call("configure", allowPush=True)
        name = "chapters/a.tex"
        sent = self.store.save(self.project, initial["version"], {name: b"Before send"}, active=name, draft=None)
        fetch = _Client.fetch
        calls = []

        def limited_confirmation(client, branch=None):
            calls.append(branch)
            if len(calls) == 2:
                raise git.TransportFailure("rateLimited", retry_after=300)
            return fetch(client, branch)

        with patch("overleaf_exchange.time", return_value=1_000), patch.object(_Client, "fetch", limited_confirmation):
            self.assertEqual(self.call("sync", background=True), {"error": "rateLimited", "retryAfter": 300})
            self.assertEqual(self.call("status")["retryUntil"], 1_300)
            self.store.save(self.project, sent.version, {name: b"Typed later"}, active=name, draft=None)
            self.assertEqual(self.call("sync"), {"error": "rateLimited", "retryAfter": 300})
            self.assertEqual(len(calls), 2)
        self.store = Store(self.store.directory)
        with patch("overleaf_exchange.time", return_value=1_300), patch.object(_Client, "push") as push:
            self.assertEqual(self.call("sampleChapter")["source"], "Before send")
            stage = self.call("sync", background=True)
            accepted = self.call("apply", background=True, version=stage["version"], ticket=stage["ticket"])
            self.assertTrue(accepted["pending"])
            self.assertEqual(self.store.read(self.project).files[name], b"Typed later")
            push.assert_not_called()
        stage = self.call("sync", background=True)
        accepted = self.call("apply", background=True, version=stage["version"], ticket=stage["ticket"])
        self.assertFalse(accepted["pending"])
        self.assertEqual(self.call("sampleChapter")["source"], "Typed later")

    def test_unapplied_draft_never_sent_and_offline_changes_remain_editable(self):
        initial = self.connect()
        saved = self.store.save(self.project, initial["version"], {}, active="chapters/a.tex", draft="Draft")
        self.assertEqual(self.call("sync"), {"error": "draft"})
        self.assertEqual(request(self.store, self.project, {"op": "open"})["draft"], "Draft")
        self.store.save(self.project, saved.version, {saved.active: b"Applied"}, active=saved.active, draft=None)
        self.assertEqual(self.call("sync"), {"error": "warning"})
        self.assertNotIn("Applied", self.call("sampleChapter")["source"])
        self.assertTrue(self.call("status")["pending"])
        self.assertFalse(self.call("configure", disconnect=True)["connected"])
        self.assertIsNone(find(self.store, DEMO))
        self.assertEqual(request(self.store, self.project, {"op": "open"})["files"][saved.active], "Applied")

    def test_private_adapter_round_trip_with_local_only_git(self):
        # Exercise the HTTPS command builder end to end with every invocation
        # restricted to file protocol and a disposable endpoint at spawn.
        fixture = Fixture(self.root, "main", demo_files(DEMO))
        invoke = git._invoke
        def intercept(command, cwd, env, data, pass_fds):
            self.assertNotIn(TOKEN, repr((command, env)))
            if pass_fds:
                command[command.index(DEMO)] = (fixture.root / "origin").as_uri()
            return invoke(command, cwd, {**env, "GIT_ALLOW_PROTOCOL": "file"}, data, pass_fds)

        self.factory = git.OverleafTransport
        chapter = "chapters/a.tex"
        with patch.object(git, "_invoke", intercept):
            link = self.connect()
            before = fixture.tip()
            source = before.files[chapter]
            self.store.save(self.project, link["version"], {chapter: source.replace(b"blue", b"orange")},
                            active=chapter, draft=None)
            fixture.publish({**before.files, chapter: source.replace(b"12", b"123")})
            self.assertEqual(self.call("sync"), {"error": "warning"})
            self.call("configure", allowPush=True)
            staged = self.call("sync")
            self.assertEqual(staged["changes"], [chapter])
            approval = dict(version=staged["version"], ticket=staged["ticket"])
            self.assertEqual(self.call("apply", **approval), {"error": "trust"})
            applied = self.call("apply", **approval, trusted=True)
            editor = applied.pop("editor")
            self.assertEqual(editor, request(self.store, self.project, {"op": "open"}))
            self.assertNotIn("destination", editor)
            self.assertEqual(editor["files"][chapter], source.decode().replace("12", "123").replace("blue", "orange"))
            self.assertFalse(applied["pending"])
            self.assertEqual(fixture.tip().files, self.store.read(self.project).files)
            self.assertFalse(self.call("sync")["pending"])
            self.assertEqual(fixture.count(), 3)
        for path in self.root.rglob("*"):
            if path.is_file():
                self.assertNotIn(TOKEN.encode(), path.read_bytes())
