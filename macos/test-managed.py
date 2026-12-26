"""Run the isolated smoke app twice, interrupting a real editor save receipt."""
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "experiments/incremental"))
from project_store import Store


def test():
    app = ROOT / ".local/smoke/In Situ TeX Tests.app/Contents/MacOS/In Situ TeX"
    chapter = b"Applied chapter.\\todo[inline]{Confirm the units.}\r\n"
    files = {
        "main.tex": (b"\\documentclass{article}\r\n\\usepackage{todonotes}\r\n"
                     b"\\begin{document}\r\n\\input{chapters/a}\r\n"
                     b"\\newpage\r\n\\input{appendix/a}\r\n\\end{document}\r\n"),
        "chapters/a.tex": chapter,
        "appendix/a.tex": b"Untouched appendix.\r\n",
        "figures/unreferenced.pdf": b"%PDF-" + bytes(17_000_000),
    }
    with tempfile.TemporaryDirectory(prefix="local-project-", dir=ROOT / ".local") as tmp:
        store = Store(Path(tmp))
        project = store.create(files, trusted=True)
        env = dict(os.environ, INSITUTEX_TEST_STORE=tmp)
        command = [str(app), "--managed-project", project.project_id]
        crash = subprocess.run([*command, "--interrupt-managed-save"], env=env, cwd=ROOT, timeout=90)
        if crash.returncode != -signal.SIGKILL:
            raise RuntimeError(f"Expected an interrupted test save, got {crash.returncode}")
        recovered = store.read(project.project_id)
        assert recovered.active == "chapters/a.tex"
        assert recovered.draft == "Unapplied draft.\\todo[inline]{Confirm the units.}\n"
        expected = files["main.tex"].replace(
            b"\\begin", b"\\usepackage{setspace}\r\n\\doublespacing\r\n\\begin")
        assert recovered.files == {**files, "main.tex": expected}
        subprocess.run(command, env=env, cwd=ROOT, timeout=90, check=True)
        assert store.read(project.project_id).version == recovered.version


if __name__ == "__main__":
    test()
