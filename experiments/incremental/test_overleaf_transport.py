"""Exercise the private adapter only with disposable local repositories."""
from dataclasses import replace
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from overleaf_sync import PushRejected, UnsafeProject
from overleaf_test_git import Fixture
import overleaf_transport as transport
from overleaf_transport import OverleafTransport, TransportFailure, normalize_url


PROJECT = "abcdef0123456789abcdef01"
URL = "https://git.overleaf.com/" + PROJECT
TOKEN = "synthetic+$secret!&=*'()"
FILES = {"main.tex": b"\\begin{document}\r\n\\end{document}\r\n",
         "figures/1.pdf": b"\x00\xfe\xff", "chapters/a.tex": b"One line",
         ".gitattributes": b"* text eol=lf filter=test\n"}


class AdapterTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name)
        self.fixture = None
        self.requests = []
        self.invoke = transport._invoke
        # Intercept before starting any adapter. Every real Git child in this
        # suite is restricted to file transport or no transports at all.
        intercept = patch.object(transport, "_invoke", self.local)
        intercept.start()
        self.addCleanup(intercept.stop)

    def local(self, command, cwd, env, data, pass_fds):
        self.assertNotIn(TOKEN, repr((command, cwd, env, data)))
        self.assertEqual(env["GIT_ALLOW_PROTOCOL"], "https")
        self.assertEqual(env["GIT_CONFIG_GLOBAL"], "/dev/null")
        self.assertEqual(env["GIT_CONFIG_NOSYSTEM"], "1")
        self.assertEqual(env["GIT_TERMINAL_PROMPT"], "0")
        self.assertNotIn("GIT_TRACE", env)
        self.assertNotIn("GIT_CONFIG_COUNT", env)
        self.assertIn("http.followRedirects=false", command)
        self.assertIn("http.sslVerify=true", command)
        self.assertIn("core.hooksPath=/dev/null", command)
        if pass_fds:
            self.assertEqual(len(pass_fds), 1)
            self.assertEqual(command.count(URL), 1)
            self.requests.append(command.copy())
            command[command.index(URL)] = (self.fixture.root / "origin").as_uri()
        else:
            self.assertNotIn(URL, command)
        return self.invoke(command, cwd, {**env, "GIT_ALLOW_PROTOCOL": "file"}, data, pass_fds)

    def link(self, branch="main"):
        self.fixture = Fixture(self.home, branch, FILES)
        return self.reopen()

    def reopen(self):
        return OverleafTransport(self.home, URL, TOKEN)

    def test_strict_endpoint(self):
        self.assertEqual(normalize_url(URL), URL)
        self.assertEqual(normalize_url("https://git@git.overleaf.com/" + PROJECT.upper()), URL)
        for bad in (None, "", URL + "\n", URL + "?", URL + "#", URL + "/", URL + ".git",
                    URL + ";echo", URL[:-1], URL + "0", "file:///tmp/git", "ssh://" + URL[8:],
                    "http://" + URL[8:], "https://git:" + TOKEN + "@" + URL[8:],
                    "https://git.overleaf.com@elsewhere.invalid/" + PROJECT,
                    URL.replace(".com", ".com:443"), URL.replace(".com", ".com.invalid"),
                    URL.replace(".com", ".com%2f"), URL.replace(".com", ".com/..")):
            with self.subTest(value=bad), self.assertRaises(TransportFailure) as exc:
                OverleafTransport(self.home, bad, TOKEN)
            self.assertEqual(exc.exception.code, "invalidHost")
            self.assertNotIn(TOKEN, str(exc.exception))
        self.assertEqual(list(self.home.iterdir()), [])

    def test_missing_git_and_invalid_token(self):
        for bad in ("abc\ndef", "a b", "x" * 4097, "", None):
            with self.assertRaises(TransportFailure) as exc:
                OverleafTransport(self.home, URL, bad)
            self.assertEqual(exc.exception.code, "auth")
        with patch.object(transport.sys, "platform", "darwin"), patch.object(transport, "_MAC_GIT", ()):
            with self.assertRaises(TransportFailure) as exc:
                self.reopen()
            self.assertEqual(exc.exception.code, "missingGit")
        self.assertEqual(list(self.home.iterdir()), [])

    def test_git_helper_scoped_to_one_project(self):
        client = self.reopen()
        # Use Git's actual helper protocol. Replace ls-remote with credential
        # fill locally before executing anything. No server or Keychain.
        def fill(command, cwd, env, data, pass_fds):
            self.assertNotIn(TOKEN, repr((command, env)))
            self.assertIn("credential.helper=", command)
            local = command[:command.index("ls-remote")] + ["credential", "fill"]
            status, out, err = self.invoke(local, cwd, {**env, "GIT_ALLOW_PROTOCOL": ""},
                                           f"url={url}\n\n".encode(), pass_fds)
            self.assertNotIn(TOKEN.encode(), err)
            self.assertEqual(status == 0, url == URL)
            self.assertEqual(b"password=" + TOKEN.encode() in out, url == URL)
            return 0, b"", b""

        with patch.object(transport, "_invoke", fill):
            for url in (URL, URL.replace("https:", "http:"), URL.replace(".com", ".com.example"),
                        URL[:-1] + "2", URL.replace("https://", "https://other@")):
                with self.subTest(url=url):
                    client._bytes("ls-remote", URL)
        for entry in self.home.rglob("*"):
            if entry.is_file():
                self.assertNotIn(TOKEN.encode(), entry.read_bytes())

    def test_classify_redact_and_timeout(self):
        client = self.reopen()
        for kind, reason in (("auth", b"Authentication failed"),
                             ("readOnly", b"HTTP 403"), ("offline", b"Connection timed out")):
            error = b"remote: " + TOKEN.encode() + b": " + reason
            with patch.object(transport, "_invoke", return_value=(128, error, error)):
                with self.assertRaises(TransportFailure) as exc:
                    client.fetch()
            self.assertEqual(exc.exception.code, kind)
            self.assertNotIn(TOKEN, str(exc.exception))
        for kind, reason in (("readOnly", b"Permission denied"), ("rejected", b"Project full")):
            error = b"!\tmain\t[remote rejected] (" + reason + b")\n"
            failure = transport._failure("push", error, TOKEN.encode())
            self.assertEqual(failure.code, kind)
            self.assertNotIn(TOKEN, str(failure))
        with patch.object(transport, "_invoke", side_effect=subprocess.TimeoutExpired("git", 45)):
            with self.assertRaises(TransportFailure) as exc:
                client.fetch()
            self.assertEqual(exc.exception.code, "offline")

    def test_retry_after_classification_and_redaction(self):
        # Tue, 14 Nov 2023 22:13:20 GMT. No system clock or network access.
        cases = [
            (b"HTTP 429\nRetry-After: 403\r\n", "rateLimited", 403),
            (b"The requested URL returned error: 503\nremote: retry-after: 45\n", "server", 45),
            (b"HTTP/2 502 Bad Gateway\nRetry-After: Tue, 14 Nov 2023 22:15:20 GMT\n", "server", 120),
            (b"HTTP 429\nRetry-After: 120\nRetry-After: 20\n", "rateLimited", 120),
            (b"HTTP 500\nRetry-After: 12andmore\n", "server", None),
            (b"HTTP 401\nRetry-After: 90\n", "auth", None),
            (b"HTTP 403\nRetry-After: 90\n", "readOnly", None),
            (b"HTTP 429\nRetry-After: -1\n", "rateLimited", None),
            (b"remote: Retry-After: 230\r\n", "rateLimited", 230),
            (b"Too many requests", "rateLimited", None),
            (b"HTTP 504", "server", None),
        ]
        with patch.object(transport, "time", return_value=1_700_000_000):
            for diagnostic, code, seconds in cases:
                with self.subTest(diagnostic=diagnostic):
                    error = transport._failure("fetch", b"", TOKEN.encode() + b"\n" + diagnostic)
                    self.assertEqual(error.code, code)
                    self.assertEqual(error.retry_after, seconds)
                    self.assertNotIn(TOKEN, str(error))
            for invalid in (True, -1, 3.5, TOKEN, b"secret", 10**15):
                problem = TransportFailure("rateLimited", retry_after=invalid)
                self.assertIsNone(problem.retry_after)

    def test_reject_alternate_destination_and_config(self):
        client = self.reopen()
        with self.assertRaises(TransportFailure):
            OverleafTransport(self.home, URL[:-1] + "2", TOKEN)
        (self.home / "git-cache" / "config").write_text("[core]\n")
        with self.assertRaises(TransportFailure):
            client.fetch()
        self.assertFalse(self.requests)

    def test_real_fast_forward_restart_and_byte_fidelity(self):
        with patch.dict(os.environ, {"GIT_CONFIG_COUNT": "99", "GIT_TRACE": TOKEN}):
            client = self.link("master")
            self.assertEqual(client._bytes("rev-parse", "--is-bare-repository"), b"true\n")
            base = client.fetch()
            self.assertEqual(base, self.fixture.tip())
            self.assertEqual(base.files, FILES)
            edited = {**FILES, "chapters/a.tex": b"New line\r\n",
                      "chapters/caf\u00e9.tex": b"\\todo{One item}"}
            child = client.prepare(base, edited)
            self.assertTrue(client.is_ancestor(base.commit, child.commit))
            self.assertFalse(client.is_ancestor(child.commit, base.commit))
            self.reopen().push(child)
            self.reopen().push(child)  # lost acknowledgment, already accepted
            self.assertEqual(self.fixture.tip(), child)
            self.assertEqual(self.fixture.count(), 2)
            self.assertEqual(self.reopen().fetch(base.branch), child)
            self.assertEqual(self.fixture.tip().files, edited)
        self.assertEqual(sum("ls-remote" in c for c in self.requests), 1)
        for entry in (self.home / "git-cache").rglob("*"):
            if entry.is_file():
                self.assertNotIn(TOKEN.encode(), entry.read_bytes())

    def test_push_cannot_recreate_rolled_back_or_deleted_branch(self):
        client = self.link()
        first = client.fetch()
        self.fixture.publish({**FILES, "extra.tex": b"Second"})
        second = client.fetch("main")
        third = client.prepare(second, {**second.files, "extra.tex": b"Third"})
        self.fixture.rewind(first.commit)
        with self.assertRaises(PushRejected):
            client.push(third)
        self.assertEqual(self.fixture.tip(), first)
        self.fixture.lose_branch()
        with self.assertRaises(PushRejected):
            client.push(third)
        self.assertFalse(self.fixture.origin.git("for-each-ref", self.fixture.ref))

    def test_race_and_unrelated_commit_cannot_overwrite(self):
        client = self.link()
        first = client.fetch()
        proposal = client.prepare(first, {**FILES, "mine.tex": b"Here"})
        self.fixture.publish({**FILES, "remote.tex": b"There"})
        winner = self.fixture.tip()
        with self.assertRaises(PushRejected):
            client.push(proposal)
        self.assertEqual(self.fixture.tip(), winner)
        self.assertEqual(client.fetch("main"), winner)
        for bad in (proposal, first, replace(proposal, commit="HEAD"),
                    replace(proposal, branch="--all"), replace(proposal, files=FILES)):
            with self.assertRaises(TransportFailure):
                client.push(bad)
        self.assertEqual(sum("push" in c for c in self.requests), 1)
        self.assertEqual(self.fixture.tip(), winner)

    def test_lease_never_allows_a_merge_or_changed_proposal(self):
        client = self.link()
        tip = client.fetch()
        proposal = client.prepare(tip, {**FILES, "add.tex": b"Local"})
        merge_id = client._id("commit-tree", proposal.tree, "-p", tip.commit,
                              "-p", proposal.commit, "-m", "Fake merge")
        for bad in (replace(proposal, commit=merge_id), replace(proposal, files=FILES),
                    replace(proposal, tree=tip.tree)):
            with self.assertRaises(TransportFailure):
                client.push(bad)
        self.assertFalse(any("push" in c for c in self.requests))
        self.assertEqual(self.fixture.tip(), tip)

    def test_reject_unsupported_project_before_checkout(self):
        client = self.link()
        self.fixture.publish({**FILES, "p.pdf": b"version https://git-lfs.github.com/spec/v1\n"})
        with self.assertRaisesRegex(UnsafeProject, "Git LFS"):
            client.fetch()
        self.fixture.unsafe("escape.tex", "120000")
        with self.assertRaisesRegex(UnsafeProject, "escape.tex"):
            client.fetch("main")
        self.assertFalse((self.home / "escape.tex").exists())


if __name__ == "__main__":
    unittest.main()
