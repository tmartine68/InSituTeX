"""Folder integration through the real native worker APIs and a synthetic peer."""
import base64
import errno
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from overleaf_worker import overleaf, response
from project_store import Store
from project_worker import request
from test_overleaf_projects import CHAPTER, FILES, FIRST, ROOT, Remote
from working_files import WorkingChanged, WorkingError


class ProjectFolders(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name).resolve()
        self.store = Store(self.path / "store")
        self.remote = Remote(FIRST, "master", FILES)
        self.adapter = self.enterContext(patch("overleaf_worker.OverleafTransport", return_value=self.remote))
        approval = self.call("inspect", url=FIRST)["approval"]
        self.pid = self.call("connect", url=FIRST, root=ROOT, approval=approval, trusted=True)["id"]
        self.adapter.reset_mock()
        self.parent = self.path / "Documents" / "Overleaf"

    def call(self, op, **fields):
        return response(self.store, dict(op=op, id=getattr(self, "pid", None), token="fake", **fields), overleaf)

    def create(self, **fields):
        result = self.call("folder", parent=str(self.parent), **fields)
        self.assertEqual(result["changes"], [])
        self.folder = Path(result["folder"])

    def save(self, changes, draft=None):
        state = self.store.read(self.pid)
        return request(self.store, self.pid, dict(op="save", changes=changes, active=CHAPTER,
                       additions=list(changes.keys()-state.files.keys()), version=state.version, draft=draft))

    def adopt(self, info, **fields):
        return self.call("adopt", version=info["version"], digest=info["digest"], **fields)

    def test_migrate_unsent_draft_hidden_and_disconnected(self):
        self.save({CHAPTER: "Waiting\r\n"}, "New draft")
        self.call("configure", disconnect=True)
        before = self.store.read(self.pid)
        self.create(name="../New paper: notes")
        self.assertEqual(self.folder.parent, self.parent)
        self.assertEqual((self.folder/CHAPTER).read_bytes(), b"Waiting\r\n")
        self.assertEqual((self.folder/"archive/dataset.bin").read_bytes(), FILES["archive/dataset.bin"])
        self.assertEqual(self.call("folder", parent=str(self.path))["folder"], str(self.folder))
        after = self.store.read(self.pid)
        self.assertEqual((after.version, after.pending, after.draft, after.baseline),
                         (before.version, (CHAPTER,), "New draft", before.baseline))
        self.assertFalse(self.call("status")["connected"])
        self.adapter.assert_not_called()

    def test_collision_move_and_missing_folder_recovery(self):
        busy = self.parent/"Report"
        busy.mkdir(parents=True)
        (busy/"keep").write_bytes(b"Original")
        self.create(name="Report")
        self.assertNotEqual(self.folder, busy)
        old = self.folder
        (old/"job.aux").write_bytes(b"Keep")
        for invalid in [self.store.directory, old / "other"]:
            self.assertEqual(self.call("relocate", parent=str(invalid), version=1)["error"], "folder")
        moved = Path(self.call("relocate", parent=str(self.path / "New"), version=1)["folder"])
        self.assertFalse(old.exists())
        self.assertEqual((moved/"job.aux").read_bytes(), b"Keep")
        self.assertEqual((busy/"keep").read_bytes(), b"Original")
        moved.rename(self.path/"Offline")
        with self.assertRaises(WorkingError):
            self.save({CHAPTER: "Do not lose."})
        fresh = self.call("relocate", version=1, parent=str(self.path/"Fresh"))
        self.assertEqual((Path(fresh["folder"])/CHAPTER).read_bytes(), FILES[CHAPTER])
        self.assertEqual((self.path/"Offline"/CHAPTER).read_bytes(), FILES[CHAPTER])

    def test_never_follow_an_aliased_destination(self):
        target = self.path / "target"
        target.mkdir()
        alias = self.path / "alias"
        alias.symlink_to(target, target_is_directory=True)
        self.assertEqual(self.call("folder", parent=str(alias))["error"], "folder")
        self.assertEqual(list(target.iterdir()), [])
        self.assertEqual(self.call("folder")["folder"], "")

    def test_volume_without_file_exchange_is_rejected_before_binding(self):
        with patch("working_files._rename", side_effect=OSError(errno.ENOTSUP, "no swap")) as op:
            result = self.call("folder", parent=str(self.parent), name="Paper")
        self.assertTrue(op.call_args.kwargs["exchange"])
        self.assertEqual(result, {"error": "volume"})
        self.assertFalse((self.parent/"Paper").exists())
        self.assertEqual(self.call("folder")["folder"], "")
        self.assertEqual(dict(self.store.read(self.pid).files), FILES)
        self.create(name="Paper")
        self.assertEqual(self.folder, self.parent/"Paper")

    def test_changed_while_editing_recovery_and_exact_review(self):
        self.create()
        self.call("configure", automatic=True,allowPush=True,intervalMinutes=10)
        disk = self.folder/CHAPTER
        disk.write_bytes(b"Outside")
        with self.assertRaises(WorkingChanged):
            self.save({CHAPTER:"Inside"})
        self.assertEqual(disk.read_bytes(), b"Outside")
        backup = request(self.store,self.pid,dict(op="recovery",version=1,changes={CHAPTER:"Inside"},
                                                 additions=[],active=CHAPTER,draft="Draft"))
        with ZipFile(BytesIO(base64.b64decode(backup["bytes"]))) as archive:
            self.assertEqual(archive.read(CHAPTER),b"Draft")
            self.assertEqual(archive.read("archive/dataset.bin"),FILES["archive/dataset.bin"])
        self.assertEqual(self.call("sync",url=FIRST)["error"],"external")
        self.adapter.assert_not_called()
        first = self.call("folder")
        self.assertEqual(first["changes"], [CHAPTER])
        self.assertEqual(self.adopt(first)["error"],"trust")
        disk.write_bytes(b"Second\r\n")
        (self.folder/"new.tex").write_bytes(b"Additional")
        (self.folder/"archive/dataset.bin").unlink()
        self.assertEqual(self.adopt(first,trusted=True)["error"],"stale")
        result=self.adopt(self.call("folder"),trusted=True)
        self.assertEqual(result["changes"],[])
        self.assertFalse(result["automatic"] or result["allowPush"])
        self.assertTrue(result["pending"])
        self.assertEqual(self.store.read(self.pid).files[CHAPTER], b"Second\r\n")
        self.assertEqual(self.store.read(self.pid).deleted, ("archive/dataset.bin",))
        self.assertEqual(self.store.read(self.pid,1).files[CHAPTER], FILES[CHAPTER])
        self.assertEqual(self.call("sync",url=FIRST)["error"], "warning")

    def test_draft_and_root_protection(self):
        self.create()
        self.save({}, "Typing")
        (self.folder/CHAPTER).write_bytes(b"External")
        info=self.call("folder")
        self.assertEqual(self.adopt(info,trusted=True)["error"],"draft")
        self.assertEqual(self.store.read(self.pid).draft,"Typing")
        self.assertEqual(self.adopt(info,trusted=True,discardDraft=True)["changes"],[])
        self.assertIsNone(self.store.read(self.pid).draft)
        (self.folder/ROOT).unlink()
        self.assertEqual(self.adopt(self.call("folder"),trusted=True)["error"],"mainFile")

    def test_sync_writes_only_after_approval_and_blocks_races(self):
        self.create()
        self.save({CHAPTER:"New text.\n"})
        self.assertEqual((self.folder/CHAPTER).read_bytes(),b"New text.\n")
        self.call("configure",allowPush=True)
        sync=self.call("sync",url=FIRST)
        self.call("apply",version=sync["version"],ticket=sync["ticket"])
        self.assertEqual(self.remote.fetch().files[CHAPTER],b"New text.\n")
        self.remote.push(self.remote.prepare(self.remote.fetch(),{**self.remote.fetch().files,CHAPTER:b"From remote."}))
        review=self.call("sync",url=FIRST)
        self.assertEqual((self.folder/CHAPTER).read_bytes(),b"New text.\n")
        approval=dict(version=review["version"],ticket=review["ticket"],trusted=True)
        (self.folder/CHAPTER).write_bytes(b"Other editor")
        self.assertEqual(self.call("apply",**approval)["error"],"external")
        self.assertEqual((self.folder/CHAPTER).read_bytes(),b"Other editor")
        (self.folder/CHAPTER).write_bytes(b"New text.\n")
        self.assertFalse(self.call("apply",**approval)["pending"])
        self.assertEqual((self.folder/CHAPTER).read_bytes(),b"From remote.")

    def test_interruption_before_private_journal_never_overwrites_disk(self):
        self.create()
        with patch.object(self.store,"_commit",side_effect=OSError("interrupted")):
            with self.assertRaises(OSError):
                self.save({CHAPTER:"Interrupted"})
        self.assertEqual(self.call("folder")["changes"],[CHAPTER])
        self.assertEqual((self.folder/CHAPTER).read_bytes(),b"Interrupted")
        self.adopt(self.call("folder"),trusted=True)
        self.assertEqual(self.store.read(self.pid).files[CHAPTER],b"Interrupted")
