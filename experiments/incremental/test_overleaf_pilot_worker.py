"""The opt-in profile must be pinned and manual, even with a stale client."""
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from overleaf_pilot_fixture import CHAPTER, expected_files, seed_files
from overleaf_test_git import Fixture
from overleaf_worker import DEMO, pilot, response, simulation
from project_store import Store

URL = "https://git.overleaf.com/" + "a" * 24
OTHER = URL[:-1] + "b"


class PilotWorker(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.store = Store(self.folder / "store")
        self.transport = self.enterContext(patch("overleaf_worker.OverleafTransport"))

    def call(self, op, **fields):
        return response(self.store, dict(op=op, **fields), pilot)

    def test_private_process_requires_explicit_profile_and_binding(self):
        command = [sys.executable, "-EsB", str(Path(__file__).with_name("overleaf_worker.py").resolve()),
                   "--store", str(self.store.directory)]
        def run(flags, op="bindPilot", url=URL):
            process = subprocess.run(command + flags, cwd="/", text=True, capture_output=True,
                                     input=json.dumps(dict(op=op, url=url)))
            if flags in (["--pilot"], ["--simulate"]):
                self.assertEqual((process.returncode, process.stderr), (0, ""))
                return json.loads(process.stdout)
            self.assertNotEqual(process.returncode, 0)
        for flags in ([], ["--pil"], ["--pilot", "--simulate"]):
            run(flags)
        self.assertEqual(run(["--simulate"]), {"error": "disabled"})
        self.assertEqual(run(["--pilot"], "lookup"), {"error": "pilotProject"})
        self.assertEqual(run(["--pilot"], url=DEMO), {"error": "pilotProject"})
        self.assertEqual(run(["--pilot"], url=URL.replace("//", "//git@")), {"bound": True})
        self.assertEqual(run(["--pilot"]), {"bound": True})
        self.assertEqual(run(["--pilot"], "lookup"), {"new": True})
        self.assertEqual(run(["--simulate"], "lookup", DEMO), {"error": "disabled"})
        self.assertEqual(run(["--pilot"], url=OTHER), {"error": "pilotProject"})
        self.assertEqual((self.store.directory / "PILOT").read_text(), URL)

    def test_cannot_bind_existing_store_or_follow_link(self):
        (self.store.directory / "old").mkdir()
        self.assertEqual(self.call("bindPilot", url=URL), {"error": "pilotProject"})
        outside = self.folder / "external"
        outside.write_text(URL)
        (self.store.directory / "PILOT").symlink_to(outside)
        self.assertIn("error", self.call("bindPilot", url=OTHER))
        self.assertEqual(outside.read_text(), URL)
        self.transport.assert_not_called()

    def test_refuse_before_network(self):
        self.assertIn("error", self.call("inspect", url=URL, token="fake"))
        self.assertIn("error", self.call("bindPilot", url=URL, token="fake"))
        self.assertEqual(self.call("bindPilot", url=URL), {"bound": True})
        for op in ("inspect", "connect", "lookup", "sync"):
            self.assertEqual(self.call(op, url=OTHER, token="fake"), {"error": "pilotProject"})
        for op in ("sampleChapter", "sampleChange"):
            self.assertEqual(self.call(op), {"error": "disabled"})
        for fields in (dict(automatic=True), dict(intervalMinutes=10), dict(automatic=False)):
            self.assertEqual(self.call("configure", **fields), {"error": "disabled"})
        for op in ("sync", "apply"):
            self.assertEqual(self.call(op, background=True), {"error": "disabled"})
        self.assertEqual(response(self.store, dict(op="lookup", url=DEMO), simulation),
                         {"error": "disabled"})
        self.transport.assert_not_called()

    def test_manual_round_trip_and_pin_after_disconnect(self):
        self.call("bindPilot", url=URL)
        remote = Fixture(self.folder, "master", {**seed_files(), "extra.tex": b"% extra"})
        remote.client.destination = URL
        self.transport.return_value = remote.client
        auth = dict(url=URL, token="fake-credential")
        self.assertEqual(self.call("inspect", **auth), {"error": "pilotSeed"})
        remote.publish(seed_files())
        inspection = self.call("inspect", **auth)
        accept = dict(root="main.tex", trusted=True, approval=inspection["approval"])
        remote.publish(expected_files("student"))
        self.assertEqual(self.call("connect", **auth, **accept), {"error": "pilotSeed"})
        remote.publish(seed_files())
        accept["approval"] = self.call("inspect", **auth)["approval"]
        linked = self.call("connect", **auth, **accept)
        self.assertEqual(linked["branch"], "master")
        self.assertFalse(linked["automatic"] or linked["allowPush"])
        pid = linked["id"]
        self.store.save(pid, linked["version"], {CHAPTER: expected_files("professor")[CHAPTER]},
                        active=CHAPTER, draft=None)
        remote.publish(expected_files("student"))
        self.assertEqual(self.call("sync", id=pid, **auth), {"error": "warning"})
        self.call("configure", id=pid, allowPush=True)
        self.assertEqual(self.call("sync", id=pid, **auth, background=True), {"error": "disabled"})
        self.assertEqual(remote.tip().files, expected_files("student"))
        state = self.call("sync", id=pid, **auth, background=False)
        applied = self.call("apply", id=pid, ticket=state["ticket"], version=state["version"], trusted=True)
        self.assertFalse(applied["pending"])
        self.assertEqual(remote.tip().files, expected_files("merged"))
        self.assertEqual(self.store.read(pid).files, expected_files("merged"))
        self.assertFalse(self.call("configure", id=pid, disconnect=True)["connected"])
        self.assertEqual(self.call("bindPilot", url=OTHER), {"error": "pilotProject"})
        self.assertEqual(self.call("sync", id=pid, **auth), {"error": "disconnected"})
        for path in self.store.directory.rglob("*"):
            if path.is_file():
                self.assertNotIn(auth["token"].encode(), path.read_bytes())
