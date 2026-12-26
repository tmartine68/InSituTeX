"""Launch the manual or automatic Mac demonstration in an isolated store."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "experiments/incremental"))
from overleaf_exchange import Exchange
from overleaf_test_git import _Client
from overleaf_worker import DEMO, demo_files
from project_store import Store


def test(automatic=False):
    app = ROOT / ".local/smoke/In Situ TeX Tests.app/Contents/MacOS/In Situ TeX"
    mode = "--test-automatic" if automatic else "--test-overleaf"
    with tempfile.TemporaryDirectory(prefix="offline-exchange-", dir=ROOT / ".local") as tmp:
        subprocess.run([str(app), mode], cwd=ROOT, timeout=170, check=True,
                       env=dict(os.environ, INSITUTEX_TEST_STORE=tmp))
        store = Store(Path(tmp))
        expected = demo_files(DEMO)
        energy = b"15" if automatic else b"150"
        expected["chapters/a.tex"] = expected["chapters/a.tex"].replace(b"12", energy).replace(b"blue", b"green")
        expected["main.tex"] = expected["main.tex"].replace(
            b"\\begin", b"\\usepackage{setspace}\r\n\\doublespacing\r\n\\begin")
        projects = [p.name for p in Path(tmp).iterdir() if len(p.name) == 32]
        assert len(projects) == (1 if automatic else 2)
        pid, = [p for p in projects if Exchange(store, p).status()["destination"] == DEMO]
        status = Exchange(store, pid).status()
        assert status["connected"] == automatic
        assert not status["automatic"] and not status["pending"]
        assert store.read(pid).files == expected
        other = Path(tmp) / ("endpoint-" + DEMO.split("/")[-1]) / "fixture-git"
        browser = _Client(other, "browser")
        assert browser.fetch().files == expected
        if automatic:
            # Initial, first automatic edit, energy edit, two colors, final
            # peer edit. Idle checks and accepting the peer require no commits.
            assert int(browser.git("rev-list", "--count", "FETCH_HEAD")) == 6
        for path in Path(tmp).rglob("*"):
            if path.is_file():
                assert b"native-fixture-only-" not in path.read_bytes()
        print("Passed independent comparison of all local and remote bytes, including CRLF and opaque inputs.")


if __name__ == "__main__":
    test(automatic="--automatic" in sys.argv)
