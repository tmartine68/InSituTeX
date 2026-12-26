"""Verify the Overleaf sync release boundary without building or signing an app."""
from pathlib import Path
import plistlib
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import bundle


class LocalBundleTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.app = Path(folder.name)/'In Situ TeX.app'
        self.contents = self.app/'Contents'
        self.runtime = self.contents/'Resources/runtime'
        self.executable = self.contents/'MacOS/In Situ TeX'
        self.executable.parent.mkdir(parents=True)
        self.client = ('Open from Overleaf… overleaf.projects overleaf.interval.0 '
                       'Overleaf Projects Folder Change Project Folder… '
                       'Enable automatic sync for this project? overleaf_worker.py project_worker.py').encode()
        self.executable.write_bytes(self.client)
        self.info = {'CFBundleIdentifier': 'io.github.tmartine68.InSituTeX',
                     'CFBundleExecutable': self.executable.name}
        self.plist = self.contents/'Info.plist'
        self.plist.write_bytes(plistlib.dumps(self.info))
        for name in bundle.BRIDGES:
            bundle.copy(bundle.ROOT/'macos'/name, self.contents/'Resources'/name)
        for name in bundle.EDITOR + bundle.WORKERS:
            path = Path('experiments/incremental')/name
            bundle.copy(bundle.ROOT/path, self.runtime/path)
        sample = 'latex-word-prototype/sample.tex'
        bundle.copy(bundle.ROOT/sample, self.runtime/sample)
        for name in bundle.BINARIES:
            path = self.runtime/'engines'/name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()

    def test_release_manifest(self):
        stdlib = self.runtime/'python/lib/python3.14'
        stdlib.mkdir(parents=True)
        for name in ['token.py', 'secrets.py']:
            (stdlib/name).touch()
        bundle.verify_local_editor(self.app)
        files = [self.contents/'Resources/managed.js'] + [
            self.runtime/'experiments/incremental'/name for name in ['spacing.js', *bundle.WORKERS]]
        for path in files:
            with self.subTest(name=path.name):
                data = path.read_bytes()
                path.unlink()
                with self.assertRaisesRegex(ValueError, 'Missing release file'):
                    bundle.verify_local_editor(self.app)
                path.write_bytes(data)

    def test_worker_and_bridge_integrity(self):
        for name in ['managed.js', 'runtime/experiments/incremental/overleaf_worker.py',
                     'runtime/experiments/incremental/project_folders.py',
                     'runtime/experiments/incremental/working_files.py',
                     'runtime/experiments/incremental/live.py']:
            with self.subTest(name=name):
                path = self.contents/'Resources'/name
                data = path.read_bytes()
                path.write_bytes(data + b'\n# modified')
                with self.assertRaisesRegex(ValueError, 'Source mismatch'):
                    bundle.verify_local_editor(self.app)
                path.write_bytes(data)

    def test_symlink(self):
        path = self.runtime/'experiments/incremental/overleaf_worker.py'
        path.unlink()
        path.symlink_to(bundle.ROOT/'experiments/incremental/overleaf_worker.py')
        with self.assertRaisesRegex(ValueError, 'symlink'):
            bundle.verify_local_editor(self.app)

    def test_nonrelease_shell(self):
        for change in [{'InSituTeXRoot': '/some/checkout'},
                       {'InSituTeXLocalBuild': True},
                       {'CFBundleIdentifier': 'local.pagetex.overleaf-pilot'}]:
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, 'release'):
                self.plist.write_bytes(plistlib.dumps({**self.info, **change}))
                bundle.verify_local_editor(self.app)

    @patch('signing.sign_app')
    def test_development_entry_points_block_signing(self, sign):
        for marker in ['overleaf.connection', 'Edit Simulated Collaborator',
                       '--pilot', '--simulate', '--test-overleaf-projects', 'local.pagetex.overleaf.live']:
            with self.subTest(marker=marker), self.assertRaisesRegex(ValueError, 'entry point'):
                self.executable.write_bytes(self.client + marker.encode())
                bundle.verify_and_sign(self.app)
        for client in [b'Local editor', self.client.replace(b'overleaf.interval.0', b''),
                       self.client.replace(b'Overleaf Projects Folder', b''),
                       self.client.replace(b'Enable automatic sync for this project?', b'')]:
            self.executable.write_bytes(client)
            with self.assertRaisesRegex(ValueError, 'native Overleaf client'):
                bundle.verify_and_sign(self.app)
        sign.assert_not_called()

    def test_private_files_even_outside_editor(self):
        for name in ['Resources/runtime/python/overleaf_worker.py', 'MacOS/git', 'Resources/private.zip',
                     'Resources/runtime/python/lib/python3.14/project_folders.py',
                     'Resources/runtime/python/lib/python3.14/working_files.py',
                     'Resources/runtime/python/lib/.git-credentials', 'Resources/Notices/token.txt',
                     'Resources/runtime/python/lib/account.keychain-db', 'Resources/Notices/managed.js',
                     'Resources/runtime/experiments/incremental/overleaf_pilot_fixture.py',
                     'Resources/runtime/experiments/incremental/overleaf_test_git.py',
                     'Resources/runtime/experiments/incremental/private.zip']:
            path = self.contents/name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
            with self.subTest(name=name), self.assertRaises(ValueError):
                bundle.verify_local_editor(self.app)
            path.unlink()
