"""Exercise Mac project selection, manual and scheduled sends with two local Git peers."""
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "experiments/incremental"))
from overleaf_exchange import Exchange
from overleaf_test_git import _Client
from overleaf_worker import DEMO, OTHER, demo_files
from project_store import Store


def verify(folder):
    store = Store(folder)
    copies = {}
    for path in folder.iterdir():
        if not re.fullmatch("[0-9a-f]{32}", path.name):
            continue
        status = Exchange(store, path.name).status()
        url = status["destination"]
        assert url not in copies
        copies[url] = store.read(path.name)
        assert status["connected"] == (url == DEMO)
        assert not status["automatic"] and not status["pending"] and not status["draft"]
    assert set(copies) == {DEMO, OTHER}

    for url, state in copies.items():
        seed = demo_files(url)
        expected = dict(seed)
        chapter = "chapters/a.tex"
        if url == DEMO:
            expected["main.tex"] = seed["main.tex"].replace(
                b"\\begin", b"\\usepackage{setspace}\r\n\\doublespacing\r\n\\begin")
            expected[chapter] = seed[chapter].replace(b"blue", b"orange")
        else:
            expected[chapter] = seed[chapter].replace(b"blue", b"amber")

        # Inspect each peer independently. The only two revisions must be
        # its original tree and its own authorized edit, including opaque files.
        peer = _Client(folder / ("endpoint-" + url.split("/")[-1]) / "fixture-git", "browser")
        tip = peer.fetch()
        assert int(peer.git("rev-list", "--count", "FETCH_HEAD")) == 2
        assert peer.snapshot("main", "FETCH_HEAD^").files == seed
        assert tip.files == expected and state.upstream["commit"] == tip.commit

        # This change was made after disconnecting and must stay local.
        if url == OTHER:
            expected[chapter] = seed[chapter].replace(b"blue", b"violet")
        assert state.active == chapter and state.files == expected
    for path in folder.rglob("*"):
        if path.is_file():
            assert b"synthetic-project-secret-" not in path.read_bytes()
    print("Passed exact local and peer histories, isolated workspaces, and credential redaction.")


def test():
    app = ROOT / ".local/overleaf-tests/In Situ TeX Overleaf Tests.app/Contents/MacOS/In Situ TeX"
    with tempfile.TemporaryDirectory(prefix="offline-projects-", dir=ROOT / ".local") as tmp:
        folder = Path(tmp) / "Store"
        folder.mkdir()
        projects = Path(tmp) / "Project Files"
        # Reserve the workspace for simulation before starting the app.
        # A worker accidentally launched in either live mode must refuse it.
        (folder / "DEMO").write_bytes(b"offline-v1")
        subprocess.run([str(app), "--test-overleaf-projects"], cwd=ROOT, timeout=210, check=True,
                       env=dict(os.environ, INSITUTEX_TEST_STORE=str(folder),
                                INSITUTEX_TEST_FOLDERS=str(projects)))
        verify(folder)
        with ZipFile(folder.parent / "Recovery.zip") as backup:
            original = demo_files(OTHER)
            assert set(backup.namelist()) == set(original)
            assert b"turquoise" in backup.read("chapters/a.tex")
            assert all(backup.read(key) == data for key, data in original.items()
                       if key != "chapters/a.tex")
            print("Verified the draft text and untouched files in the recovery ZIP.")


if __name__ == "__main__":
    test()
