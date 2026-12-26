"""Exercise the dedicated save channel with the same framing as the Mac app."""
from io import BytesIO
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from project_store import Store


MAIN = "main.tex"
CHAPTER = "chapters/a.tex"
FILES = {MAIN: b"\\documentclass{article}\r\n\\begin{document}\r\n\\input{chapters/a}\r\n\\end{document}\r\n",
         CHAPTER: b"Initial text.\r\n"}


def save(version, text, **options):
    message = dict(op="save", version=version, changes={CHAPTER: text}, additions=[],
                   active=CHAPTER, draft=None)
    return dict(message, **options)


def frame(message):
    return json.dumps(message, ensure_ascii=False).encode() + b"\n"


def read_reply(stream):
    length = int(stream.readline())
    return json.loads(stream.read(length))


class SaveWorker(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(Path(tmp.name) / "project-test")
        self.pid = self.store.create(FILES, trusted=True).project_id

    def command(self, project_id):
        worker = Path(__file__).resolve().with_name("project_worker.py")
        return [sys.executable, "-EsB", worker, "--store", self.store.directory,
                "serve-saves", project_id]

    def batch(self, project_id, *messages, tail=b""):
        payload = b"".join(frame(m) for m in messages) + tail
        run = subprocess.run(self.command(project_id), input=payload, capture_output=True,
                             timeout=20, check=True)
        reader = BytesIO(run.stdout)
        results = [read_reply(reader) for _ in messages]
        self.assertEqual(reader.read(), b"")
        return results

    def test_multiple_saves_with_large_source_draft_and_incomplete_frame(self):
        chapter = "Test 🧪.\r\n" * 20000
        replies = self.batch(self.pid, save(1, chapter), save(2, chapter, draft="\\bad{"),
                             save(3, chapter, draft="\\bad{"), save(3, "Final.\r\n"),
                             tail=frame(save(4, "Never committed."))[:-1])
        self.assertEqual([r["version"] for r in replies], [2, 3, 3, 4])
        self.assertEqual([r["generation"] for r in replies], [1, 1, 1, 2])
        self.assertEqual(self.store.read(self.pid, 2).files[CHAPTER], chapter.encode())
        self.assertEqual(self.store.read(self.pid, 3).draft, "\\bad{")
        state = self.store.read(self.pid)
        self.assertEqual(state.version, 4)
        self.assertIsNone(state.draft)
        self.assertEqual(state.files, {MAIN: FILES[MAIN], CHAPTER: b"Final.\r\n"})

    def test_only_writes_to_pinned_trusted_project(self):
        other = self.store.create(FILES, trusted=False).project_id
        rejected, = self.batch(other, save(1, "Reject.", project_id=self.pid))
        self.assertIn("trust", rejected["error"])
        replies = self.batch(self.pid, [], *[save(1, "Reject.", op=op)
                                    for op in ("render", "open", "trust", "pdf", "archive")],
                             save(1, "Reject.", changes={"../a.tex": "No."}),
                             save(1, "Applied.", project_id=other))
        self.assertTrue(all(set(r) == {"error"} for r in replies[:-1]))
        self.assertEqual(replies[-1]["version"], 2)
        self.assertEqual(self.store.read(self.pid).files[CHAPTER], b"Applied.")
        self.assertEqual(self.store.read(other).files, FILES)

    def test_concurrent_save_and_lost_receipt_cannot_replay(self):
        with subprocess.Popen(self.command(self.pid), stdin=subprocess.PIPE, stdout=subprocess.PIPE) as child:
            child.stdin.write(frame(save(1, "First.")))
            child.stdin.flush()
            self.assertEqual(read_reply(child.stdout)["version"], 2)
            self.store.save(self.pid, 2, {CHAPTER: b"Another window."}, active=CHAPTER, draft=None)
            child.stdin.write(frame(save(2, "Stale.")))
            child.stdin.flush()
            self.assertIn("error", read_reply(child.stdout))
            self.assertEqual(self.store.read(self.pid).files[CHAPTER], b"Another window.")
            child.stdout.close()  # save may commit even with no reader left
            child.stdin.write(frame(save(3, "Last save.")))
            child.stdin.close()
            self.assertEqual(child.wait(timeout=20), 0)
        self.assertEqual(self.store.read(self.pid).version, 4)
        rejected, = self.batch(self.pid, save(3, "Lost receipt."))
        self.assertIn("error", rejected)
        self.assertEqual(self.store.read(self.pid).files[CHAPTER], b"Last save.")


if __name__ == "__main__":
    unittest.main()
