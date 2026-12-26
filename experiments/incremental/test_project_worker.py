"""The native worker can edit one pinned project without exposing its full tree."""
import base64
from io import BytesIO
import json
import os
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
from zipfile import ZipFile

import pymupdf

from overleaf_test_git import Fixture
from project_inputs import dependencies, render_inputs
from project_paths import UnsafeProject
import project_store
from project_store import StaleVersion, Store
from project_worker import _render_reply, from_snapshot, request, serve


MAIN, FIRST, LAST = "main.tex", "chapters/a.tex", "appendix/a.tex"
PAPER = {
    MAIN: b"\\documentclass{article}\r\n\\begin{document}\r\n\\input{chapters/a}\r\n\\end{document}\r\n",
    FIRST: b"First measured signal.\r\n",
    LAST: b"Second measured signal.",
    "figures/unlinked.png": b"\x00\xff",
    "extra/unused.sty": b"opaque \xe9\r\n",
    "empty": b"",
}


def encoded(data):
    return base64.b64encode(data).decode()


class Worker(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.store = Store(self.folder / "projects")
        self.pid = self.store.create(PAPER, trusted=True).project_id

    def call(self, op, **fields):
        return request(self.store, self.pid, dict(op=op, **fields))

    def render(self, op="render", **fields):
        args = dict(version=1, revision=5, changes={}, active=FIRST, visible=[MAIN, FIRST])
        return self.call(op, **{**args, **fields})

    def previews(self, *commands):
        path = Path(__file__).with_name("project_worker.py").resolve()
        scratch = self.folder / "scratch"
        scratch.mkdir(exist_ok=True)
        payload = b"".join((m if isinstance(m, bytes) else json.dumps(m).encode()) + b"\n"
                           for m in commands)
        proc = subprocess.run([sys.executable, "-EsB", path, "--store", self.store.directory,
                               "serve", self.pid], cwd=self.folder, input=payload,
                              env={**os.environ, "TMPDIR": str(scratch)}, capture_output=True,
                              check=True, timeout=90)
        stream = BytesIO(proc.stdout)
        replies = []
        for _ in commands:
            header = stream.readline()
            self.assertRegex(header, rb"^[0-9]+\n$")
            body = stream.read(int(header))
            self.assertEqual(len(body), int(header))
            replies.append(json.loads(body.decode()))
        self.assertEqual(stream.read(), b"")
        self.assertFalse(list(scratch.glob("pagetex-resume-*")))
        return replies

    def test_preview_pipe_resumes_only_verified_edits_and_releases_on_eof(self):
        from checkpoint import ENGINE
        initial = dict(op="render", version=1, revision=1, changes={}, active=FIRST, visible=[MAIN])
        changes = {FIRST: "First measured signal increased.\r\n"}
        edit = dict(initial, revision=2, changes=changes)
        first, updated, lost, cold = self.previews(initial, edit, dict(edit, version=8), initial)
        for result in (first, updated, cold):
            self.assertNotIn("error", result)
        self.assertIn("error", lost)
        self.assertIsNone(first["checkpoint"])
        self.assertIsNone(cold["checkpoint"])
        if ENGINE.is_file():
            self.assertEqual(updated["checkpoint"]["passes"], 1)
        self.assertEqual(updated["revision"], 2)
        self.assertEqual(updated["extra"], changes)
        self.assertEqual(updated["pages"], self.render(changes=changes)["pages"])
        self.assertEqual(first["pages"], cold["pages"])
        self.assertEqual(self.store.read(self.pid).files, PAPER)

    def test_preview_pipe_rejects_writes_unsafe_inputs_and_untrusted_projects(self):
        valid = dict(op="render", version=1, revision=2, changes={}, active=FIRST, visible=[MAIN])
        commands = [dict(valid, op=op, changes={FIRST: "No write."}, additions=[], draft=None)
                    for op in ("open", "save", "trust", "archive", "pdf")]
        commands.extend([b"{", b"[]", dict(valid, changes={FIRST: r"\input{../other}"}),
                         dict(valid, version=3), dict(valid, visible=["te🧪st.tex", "../bad"])])
        for reply in self.previews(*commands):
            self.assertEqual(set(reply), {"error"})
        self.assertEqual(self.store.read(self.pid).files, PAPER)
        other = self.pid
        self.pid = self.store.create(PAPER).project_id
        rejected, = self.previews(dict(valid, project_id=other))
        self.assertIn("trust", rejected["error"])

    def test_preview_pipe_drops_idle_checkpoints_and_closes_on_broken_pipe(self):
        reader = Mock()
        reader.read1.side_effect = [b'{"op":"ren', b'der"}\n', b'{"op":"render"}\n']
        writer = Mock()
        writer.flush.side_effect = [None, BrokenPipeError()]
        ready = ([reader], [], [])
        with (patch("checkpoint.Session") as session, patch("project_worker.request") as render,
              patch("project_worker.select.select", side_effect=[ready, ready, ([], [], []), ready]) as wait):
            session.return_value.tmp = object()
            render.return_value = {"extra": {"demo.tex": "first 🔬"}}
            with self.assertRaises(BrokenPipeError):
                serve(self.store, self.pid, reader, writer)
            self.assertEqual(render.call_count, 2)
            self.assertEqual(wait.call_args_list[2].args[-1], 300)
            self.assertEqual(session.return_value.close.call_count, 2)  # Idle, then disconnect.
            header, body = [c.args[0] for c in writer.write.call_args_list[:2]]
            self.assertEqual(int(header), len(body))
            self.assertEqual(json.loads(body), render.return_value)

    @unittest.skipUnless(sys.platform == "darwin" and os.access("/Library/TeX/texbin/xelatex", os.X_OK),
                         "Requires MacTeX")
    def test_mactex_in_worker_with_minimal_launch_path(self):
        message = dict(op="render", version=1, revision=5, changes={}, active=FIRST, visible=[MAIN, FIRST])
        path = Path(__file__).with_name("project_worker.py").resolve()
        proc = subprocess.run([sys.executable, "-EsB", str(path), "--store", str(self.store.directory),
                               "request", self.pid], cwd="/", env={**os.environ, "PATH": "/usr/bin:/bin"},
                              text=True, input=json.dumps(message), capture_output=True, check=True, timeout=60)
        result = json.loads(proc.stdout)
        self.assertNotIn("error", result)
        self.assertTrue(any(hit[5] == FIRST for hit in result["pages"][0]["hits"]))

    def test_acs_generated_database_is_only_a_build_output(self):
        main = rb"""\documentclass[journal=jacsat]{achemso}
\title{Test}
\author{Academic Author}
\affiliation{Example Lab}
\email{test@example.org}
\begin{document}
\input{chapters/a}
\bibliography{bib/refs}
\end{document}
"""
        chapter = rb'Preliminary results.\cite{sample} More text.\bibnote{Extra bibliography note.}'
        refs = b'@article{sample,author={Curie, Marie},title={First result},journal={Research},year={1903}}'
        files = {MAIN:main,FIRST:chapter,"bib/refs.bib":refs}
        self.pid = self.store.create(files,trusted=True).project_id
        opened = self.call("open")
        self.assertEqual(set(opened["files"]),set(files))
        preview = self.render(visible=list(files))
        self.assertFalse(preview["warnings"])
        self.assertFalse(preview["extra"])
        self.assertTrue(any(hit[5] == FIRST for p in preview["pages"] for hit in p["hits"]))
        self.assertTrue(any(c[6] == FIRST for p in preview["pages"] for c in p["citations"]))
        with ZipFile(BytesIO(base64.b64decode(self.call("archive",version=1)["bytes"]))) as archive:
            self.assertEqual({name:archive.read(name) for name in archive.namelist()},files)
        self.assertEqual(self.store.read(self.pid).version,1)

    def test_phase_one_snapshot_requires_separate_trust_and_preserves_baseline(self):
        fixture = Fixture(self.folder, "master", PAPER)
        tip = fixture.client.fetch()
        state = from_snapshot(self.store, tip)
        self.pid = state.project_id
        self.assertEqual(state.upstream, dict(branch="master", commit=tip.commit, tree=tip.tree))
        with patch("project.render_project") as renderer:
            for op in ("open", "render", "pdf", "save", "archive", "trust"):
                with self.subTest(op=op), self.assertRaises(UnsafeProject):
                    self.call(op, version=state.version)
            renderer.assert_not_called()
        reviewed = self.store.trust(self.pid, state.version)
        self.assertEqual(set(self.call("open")["files"]), {MAIN, FIRST})
        self.call("save", version=reviewed.version, active=FIRST, draft=None,
                  changes={FIRST: "Local only"}, additions=[])
        self.assertEqual(self.store.read(self.pid).pending, (FIRST,))
        self.assertEqual(fixture.tip(), tip)
        self.assertEqual(fixture.count(), 1)

    def test_worker_cli_pins_identity_across_relaunch(self):
        root = self.folder / "source"
        root.mkdir()
        for name, data in PAPER.items():
            path = root / name
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(data)

        def cli(*args, message=None):
            result = subprocess.run([sys.executable, "-EsB", Path(__file__).with_name("project_worker.py"),
                                     "--store", self.store.directory, *args],
                                    cwd=self.folder, env={"PATH": os.environ["PATH"], "HOME": str(self.folder)},
                                    input=json.dumps(message).encode(), capture_output=True,
                                    timeout=15, check=True)
            return json.loads(result.stdout)

        info = cli("import", root)
        self.assertFalse(info["trusted"])
        pid = info["project_id"]
        self.assertIn("error", cli("request", pid, message={"op": "open"}))
        reviewed = cli("trust", pid, str(info["version"]))
        saved = cli("request", pid, message=dict(op="save", version=reviewed["version"], active=FIRST,
                    changes={FIRST: "Applied 🔬\r\n"}, additions=[], draft="Unapplied 🧪\n"))
        reopened = cli("request", pid, message={"op": "open"})
        self.assertEqual((reopened["version"], reopened["active"]), (saved["version"], FIRST))
        self.assertEqual(reopened["files"][FIRST], "Applied 🔬\r\n")
        self.assertEqual(reopened["draft"], "Unapplied 🧪\n")
        self.assertTrue(cli("inspect", pid)["draft"])
        self.assertEqual(self.store.read(self.pid).files, PAPER)

    def test_explicit_additions_hidden_collision_and_exact_zip(self):
        hidden = "figures/unlinked.png"
        for name in (hidden, hidden.upper().replace(".PNG", ".png")):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.call("save", version=1, active=FIRST, draft=None,
                          changes={name: encoded(b"replacement")}, additions=[name])
        new = "figures/new.png"
        saved = self.call("save", version=1, active=FIRST, draft="Never exported",
                          changes={FIRST: "New text.\r\n", new: encoded(b"\x00\xff")}, additions=[new])
        self.assertTrue(saved["pending"])
        data = base64.b64decode(self.call("archive", version=saved["version"])["bytes"], validate=True)
        with ZipFile(BytesIO(data)) as archive:
            self.assertEqual({p: archive.read(p) for p in archive.namelist()},
                             {**PAPER, FIRST: b"New text.\r\n", new: b"\x00\xff"})

    def test_invalid_or_obsolete_requests_do_not_start_typesetting(self):
        with patch("project.render_project") as renderer:
            for fields in (dict(version=True), dict(version=9), dict(changes={"../escape.tex": "x"}),
                           dict(active="/wrong.tex"), dict(changes={FIRST: r"\input{../private}"}),
                           dict(changes={FIRST: r"\input ../private.tex"}),
                           dict(changes={FIRST: r'\input "../private file.tex"'}),
                           dict(changes={"figures/unlinked.png": encoded(b"replacement")},
                                additions=["figures/unlinked.png"]),
                           dict(changes={"a.png": "invalid"}), dict(revision="bad"), dict(visible=None)):
                with self.subTest(fields=fields), self.assertRaises(ValueError):
                    self.render(**fields)
            renderer.assert_not_called()
        self.assertEqual(self.store.read(self.pid).files, PAPER)

    def test_stale_writes_and_exports_stop_when_another_window_saves(self):
        self.call("save", version=1, active=FIRST, changes={FIRST: "First window."},
                  additions=[], draft=None)
        with self.assertRaises(StaleVersion):
            self.call("save", version=1, active=FIRST, changes={FIRST: "Second window."},
                      additions=[], draft=None)
        with self.assertRaises(StaleVersion):
            self.call("archive", version=1)
        self.assertEqual(self.store.read(self.pid).files[FIRST], b"First window.")

    def test_stale_geometry_is_not_returned_if_project_changes_during_render(self):
        def race(*args, **kwargs):
            self.store.save(self.pid, 1, {FIRST: b"New generation."}, active=FIRST, draft=None)
            return {"pages": []}

        with patch("project.render_project", race), self.assertRaises(StaleVersion):
            self.render()

    def test_changed_external_input_during_pdf_revokes_trust(self):
        def race(*args, **kwargs):
            self.store.save(self.pid, 1, {FIRST: b"External edit"}, active=FIRST,
                            draft=None, external=True)
            return b"old PDF"

        with patch("project.render_project", race), self.assertRaises(UnsafeProject):
            self.render(op="pdf")
        with self.assertRaises(UnsafeProject):
            self.call("open")

    def test_save_during_preview_protects_pages_but_retains_the_compiler_only_for_local_typing(self):
        for name,external in [(FIRST,False),(LAST,False),(FIRST,True)]:
            pid = self.store.create(PAPER,trusted=True).project_id
            def race(*args, **kwargs):
                self.store.save(pid,1,{name:b"More text."},active=FIRST,draft=None,external=external)
                return {"pages": ["obsolete"]}
            session = Mock()
            message = dict(op="render",version=1,revision=1,active=FIRST,visible=[MAIN,FIRST],changes={})
            with patch("project.render_project", race):
                reply = _render_reply(self.store,pid,json.dumps(message).encode(),session)
            self.assertEqual(set(json.loads(reply)), {"error"})
            self.assertEqual(session.close.called,external or name!=FIRST)

    def test_broken_dependency_is_saved_and_recoverable_without_render(self):
        source = r"\input{../unavailable}"
        self.call("save", version=1, active=FIRST, draft="Separate draft",
                  changes={FIRST: source}, additions=[])
        with patch("project.render_project") as renderer:
            reopened = self.call("open")
            self.assertEqual(reopened["files"][FIRST], source)
            self.assertEqual(reopened["draft"], "Separate draft")
            with self.assertRaises(UnsafeProject):
                self.render(version=reopened["version"])
            renderer.assert_not_called()

    def test_preview_activates_hidden_chapter_without_writing_and_reuses_pages(self):
        root = PAPER[MAIN].decode().replace("\\begin", "\\usepackage{setspace,todonotes}\r\n"
                                          "\\doublespacing\r\n\\begin")
        root = root.replace("\\end", "\\clearpage\r\n\\input{appendix/a}\r\n\\end")
        changes = {MAIN: root, FIRST: "Chapter prose.\\todo[inline]{Check units.}\r\n"}
        result = self.render(changes=changes)
        self.assertEqual(result["revision"], 5)
        self.assertEqual(result["extra"], {LAST: PAPER[LAST].decode()})
        one, two = result["pages"]
        self.assertEqual(one["comments"][0][6], FIRST)
        self.assertIn(LAST, {hit[5] for hit in two["hits"]})
        previous = [{k: p[k] for k in ("mapping", "pixels")} for p in (one, two)]
        update = self.render(changes={**changes, LAST: "A new conclusion."}, previous=previous,
                             active=LAST, visible=[MAIN, FIRST, LAST], revision=6)
        self.assertNotIn("image", update["pages"][0])
        self.assertNotIn("hits", update["pages"][0])
        self.assertIn("image", update["pages"][1])
        self.assertEqual(update["extra"], {})
        pdf = self.render(op="pdf", changes=changes)
        with pymupdf.open(stream=base64.b64decode(pdf["bytes"]), filetype="pdf") as doc:
            self.assertEqual(len(doc), 2)
            self.assertIn("Check units.", doc[0].get_text())
        self.assertEqual(self.store.read(self.pid).files, PAPER)

    def test_large_binary_stays_local_even_when_it_becomes_a_render_input(self):
        width, height = 2400, 2300
        data = random.Random(124).randbytes(width * height * 3)
        image = pymupdf.Pixmap(pymupdf.csRGB, width, height, data, 0).tobytes("png")
        self.assertGreater(len(image), 16_000_000)
        path = "figures/large.png"
        state = self.store.create({**PAPER, path: image}, trusted=True)
        self.pid = state.project_id
        with patch.object(project_store, "_read", wraps=project_store._read) as reader:
            opened = self.call("open")
            self.assertNotIn(path, opened["files"])
            self.assertNotIn(state.hashes[path], [c.args[1] for c in reader.call_args_list])
        root = PAPER[MAIN].decode().replace("\\begin", "\\usepackage{graphicx}\r\n\\begin")
        self.call("save", version=1, active=FIRST, additions=[], draft=None,
                  changes={MAIN: root, FIRST: r"\includegraphics[width=40bp]{figures/large}"})
        opened = self.call("open")
        self.assertEqual(opened["files"][path], "")
        self.assertLess(len(json.dumps(opened)), 1500)
        result = self.render(version=opened["version"])
        self.assertEqual(result["extra"], {path: ""})
        self.assertEqual(len(result["pages"]), 1)
        self.assertEqual(self.store.read(self.pid).files[path], image)

    def test_dependency_closure_uses_full_paths_and_rejects_ambiguous_graphics(self):
        files = {**PAPER, MAIN: (br"\documentclass{styles/custom}\input{chapters/a}"
                                br"\bibliography{refs/main, appendix/main}\bibliographystyle{styles/refs}"),
                 FIRST: br"\input{appendix/a}\includegraphics{plots/x}",
                 "plots/x.png": b"png", "styles/refs.bst": b"style", "styles/custom.cls": br"\LoadClass{article}",
                 "refs/main.bib": b"refs", "appendix/main.bib": b"appendix"}
        self.assertEqual(set(render_inputs(files, MAIN, MAIN)), {MAIN, FIRST, LAST, "plots/x.png",
                         "styles/refs.bst", "styles/custom.cls", "refs/main.bib", "appendix/main.bib"})
        with self.assertRaises(UnsafeProject):
            dependencies(r"\includegraphics{plots/x}", set(files) | {"plots/x.pdf"})
        self.assertEqual(dependencies(r"\input chapters/a", set(files)), {FIRST})

    def test_graphics_from_a_style_apply_regardless_of_active_file_or_scan_order(self):
        files = {MAIN: br"\documentclass{article}\usepackage{styles/layout}\input{chapters/a}",
                 "styles/layout.sty": br"\RequirePackage{graphicx}\graphicspath{{plots/}}",
                 FIRST: br"\includegraphics{plot}", "plots/plot.png": b"image"}
        for active in (MAIN, FIRST):
            with self.subTest(active=active):
                self.assertEqual(render_inputs(files, MAIN, active), files)
