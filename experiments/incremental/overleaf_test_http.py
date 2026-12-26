"""Opt-in Smart HTTP exercise. Run directly, with permission to bind loopback.

Uses only a disposable local Git server, synthetic files and a fake password.
No existing projects, account, internet, system credentials or TLS exceptions.
"""
import base64
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import subprocess
import tempfile
from threading import Thread
import unittest
from unittest.mock import patch

from overleaf_test_git import Fixture
import overleaf_transport as git
from overleaf_worker import overleaf, response
from project_store import Store


PROJECT = "1234567890abcdef12345678"
URL = "https://git.overleaf.com/" + PROJECT
SECRET = "test-only-local-secret+$%!*'=@"
BASIC = "Basic " + base64.b64encode(("git:" + SECRET).encode()).decode()


class GitHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        path, _, query = self.path.partition("?")
        name = path.removeprefix("/" + PROJECT + "/")
        if name not in ("info/refs", "git-upload-pack", "git-receive-pack"):
            self.send_error(404)
            return
        if self.headers.get("Authorization") != BASIC:
            self.send_response(401)
            self.send_header("WWW-Authenticate", 'Basic realm="fixture"')
            self.end_headers()
            return
        self.server.verified.append(name)
        length = int(self.headers.get("Content-Length", 0))
        # git http-backend is CGI. Point it only at the synthetic bare repo.
        origin = self.server.origin
        env = {**origin.env, "GIT_PROJECT_ROOT": str(origin.path.parent),
               "GIT_HTTP_EXPORT_ALL": "1", "REQUEST_METHOD": self.command,
               "REMOTE_USER": "git", "REMOTE_ADDR": "127.0.0.1",
               "PATH_INFO": "/origin/" + name, "QUERY_STRING": query,
               "CONTENT_TYPE": self.headers.get("Content-Type", ""),
               "CONTENT_LENGTH": str(length), "HTTP_GIT_PROTOCOL": self.headers.get("Git-Protocol", "")}
        process = subprocess.run([str(git.probe_git()), "http-backend"], cwd=origin.path.parent,
                                 env=env, input=self.rfile.read(length), capture_output=True,
                                 check=True, timeout=10)
        headers, body = process.stdout.split(b"\r\n\r\n", 1)
        self.send_response(200)
        for line in headers.decode("ascii").splitlines():
            self.send_header(*line.split(": ", 1))
        self.end_headers()
        self.wfile.write(body)

    do_POST = do_GET


class SmartHTTPTests(unittest.TestCase):
    def test_challenge_fetch_push_and_wrong_token(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            fixture = Fixture(root, "main", {"main.tex": b"Local fixture\n"})
            with HTTPServer(("127.0.0.1", 0), GitHandler) as server:
                server.origin = fixture.origin
                server.verified = []
                thread = Thread(target=server.serve_forever, daemon=True)
                thread.start()
                try:
                    self.round_trip(root, fixture, server)
                finally:
                    server.shutdown()
                    thread.join()
            for file in root.rglob("*"):
                if file.is_file():
                    self.assertNotIn(SECRET.encode(), file.read_bytes())
                    self.assertNotIn(BASIC.encode(), file.read_bytes())

    def round_trip(self, root, fixture, server):
        invoke = git._invoke
        port = server.server_port

        def loopback(command, cwd, env, data, pass_fds):
            self.assertNotIn(SECRET, repr((command, env, data)))
            if pass_fds:
                command[command.index(URL)] = f"http://127.0.0.1:{port}/{PROJECT}"
                # Test-only translation of the exact loopback origin for the
                # unmodified production helper. Preserve the Git-supplied
                # path, user, operation and inherited descriptor end to end.
                field = next(i for i, arg in enumerate(command) if arg.startswith("credential.helper=!"))
                helper = command[field].split("=!", 1)[1]
                command[field] = ("credential.helper=!sed -e 's|^protocol=http$|protocol=https|' "
                                  rf"-e 's|^host=127\.0\.0\.1:{port}$|host=git.overleaf.com|' | " + helper)
            self.assertNotIn(URL, command)
            result = invoke(command, cwd, {**env, "GIT_ALLOW_PROTOCOL": "http"}, data, pass_fds)
            self.assertNotIn(SECRET.encode(), result[2])
            return result

        with patch.object(git, "_invoke", loopback):
            with self.assertRaises(git.TransportFailure) as failure:
                git.OverleafTransport(root, URL, "invalid").fetch()
            self.assertEqual(failure.exception.code, "auth")
            self.assertFalse(server.verified)
            remote = git.OverleafTransport(root, URL, SECRET)
            initial = remote.fetch()
            self.assertEqual(initial, fixture.tip())
            edited = remote.prepare(initial, {"main.tex": b"Verified update\n"})
            remote.push(edited)
            self.assertEqual(fixture.tip(), edited)
            self.assertEqual(git.OverleafTransport(root, URL, SECRET).fetch(initial.branch), edited)
            self.assertEqual(fixture.count(), 2)
            self.assertEqual(set(server.verified), {"info/refs", "git-upload-pack", "git-receive-pack"})
            self.linked_project(root, fixture, server)

    def linked_project(self, root, fixture, server):
        """Exercise manual and scheduled requests using the same private link."""
        paper, chapter = "journal.tex", "parts/observations.tex"
        files = {
            paper: (b"\\documentclass{article}\n\\usepackage{setspace,todonotes}\n\\doublespacing\n"
                    b"\\begin{document}\n\\input parts/observations\n\\end{document}\n"),
            chapter: b"Original text. The sample was blue.\\todo[inline]{Confirm.}\r\n",
            "data/untouched.bin": b"\x00\xff",
        }
        fixture.publish(files)
        store = Store(root / "manual")

        def call(op, **fields):
            if op in {"inspect", "connect", "sync"}:
                fields.update(url=URL, token=SECRET)
            result = response(store, dict(op=op, **fields), overleaf)
            self.assertNotIn("error", result)
            self.assertNotIn(SECRET, repr(result))
            return result

        review = call("inspect")
        self.assertEqual(review["roots"], [paper])
        linked = call("connect", approval=review["approval"], trusted=True, root=paper)
        pid = linked["id"]
        requests = len(server.verified)
        self.assertEqual(call("projects")["projects"][0]["id"], pid)
        self.assertEqual(call("lookup", url=URL)["id"], pid)
        self.assertEqual(len(server.verified), requests)
        local = files[chapter].replace(b"blue", b"green")
        state = store.save(pid, linked["version"], {chapter: local}, active=chapter, draft=None)
        fixture.publish({**files, chapter: files[chapter].replace(b"Original", b"Revised")})
        call("configure", id=pid, allowPush=True)
        proposal = call("sync", id=pid, version=state.version)
        self.assertEqual(proposal["changes"], [chapter])
        result = call("apply", id=pid, version=proposal["version"], ticket=proposal["ticket"], trusted=True)
        expected = {**files, chapter: local.replace(b"Original", b"Revised")}
        self.assertEqual(fixture.tip().files, expected)
        self.assertEqual(store.read(pid).files, expected)
        self.assertFalse(result["pending"])
        self.assertFalse(call("sync", id=pid, version=result["version"])["pending"])
        self.assertEqual(fixture.count(), 5)

        # Reopen the existing manual link. A tick before the chosen interval
        # must not even challenge the credential helper.
        store = Store(store.directory)
        scheduled = call("configure", id=pid, automatic=True, intervalMinutes=10)
        outgoing = {**expected, chapter: expected[chapter].replace(b"Confirm.", b"Recheck."),
                    paper: expected[paper].replace(b"doublespacing", b"singlespacing")}
        state = store.save(pid, scheduled["version"], {p: outgoing[p] for p in (paper, chapter)},
                           active=chapter, draft=None)
        requests = len(server.verified)
        with patch("overleaf_exchange.time", return_value=scheduled["nextAutomatic"] - 1) as clock:
            tick = dict(id=pid, version=state.version, background=True)
            self.assertTrue(call("sync", **tick)["deferred"])
            self.assertEqual(len(server.verified), requests)
            clock.return_value += 1
            proposal = call("sync", **tick)
            self.assertEqual(proposal["changes"], [])
            receipt = call("apply", ticket=proposal["ticket"], **tick)
            self.assertFalse(receipt["pending"])
            self.assertEqual(fixture.tip().files, outgoing)
            self.assertEqual(fixture.count(), 6)

            # A remote input never gains approval through a scheduled check.
            incoming = {**outgoing, chapter: outgoing[chapter].replace(b"green", b"red"),
                        "new.sty": b"% new package\n"}
            fixture.publish(incoming)
            clock.return_value = receipt["nextAutomatic"]
            proposal = call("sync", id=pid, version=receipt["version"], background=True)
            self.assertEqual(proposal["changes"], ["new.sty", chapter])
            args = dict(id=pid, version=proposal["version"], ticket=proposal["ticket"], trusted=True)
            self.assertEqual(response(store, dict(op="apply", background=True, **args), overleaf),
                             {"error": "review"})
            self.assertEqual(store.read(pid).files, outgoing)
            manual = call("sync", id=pid, version=receipt["version"])
            applied = call("apply", id=pid, version=manual["version"], ticket=manual["ticket"], trusted=True)
            self.assertEqual(store.read(pid).files, incoming)
            self.assertEqual(fixture.count(), 7)

            clock.return_value = applied["nextAutomatic"]
            rejected = response(store, dict(op="sync", id=pid, version=applied["version"],
                                            background=True, url=URL, token="invalid"), overleaf)
            self.assertEqual(rejected, {"error": "auth"})
            self.assertTrue(call("status", id=pid)["paused"])


if __name__ == "__main__":
    unittest.main()
