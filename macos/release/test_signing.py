"""Exercise release policy without an Apple account, private key or network."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import call, patch

import signing

FINGERPRINT = 'A' * 40
TEAM = 'AB1234DE56'
SIGNER = signing.Identity(FINGERPRINT, TEAM)
CERT = f'  1) {FINGERPRINT} "Developer ID Application: Example Author ({TEAM})"'
ID = '4a3f317e-e906-475d-ab6b-34bbc3a6f259'


class SigningTests(unittest.TestCase):
    def test_selection(self):
        others = CERT.replace('Application', 'Installer') + '\n' + CERT.replace(
            'Developer ID Application', 'Apple Development')
        with self.assertRaisesRegex(ValueError, 'No valid'):
            signing.select_identity(others)
        self.assertEqual(signing.select_identity(others + '\n' + CERT), SIGNER)
        multiple = CERT + '\n' + CERT.replace(FINGERPRINT, 'B' * 40)
        with self.assertRaisesRegex(ValueError, 'Multiple'):
            signing.select_identity(multiple)
        self.assertEqual(signing.select_identity(multiple, FINGERPRINT.lower()), SIGNER)
        with self.assertRaisesRegex(ValueError, 'unavailable'):
            signing.select_identity(multiple, '-')

    @patch('signing.preflight')
    @patch('signing.subprocess.run')
    @patch('signing.sys.stdin.isatty', return_value=True)
    @patch('builtins.input', return_value='example@example.com')
    @patch('builtins.print')
    def test_setup_leaves_password_prompt_to_apple(self, _print, _input, _tty, run, check):
        run.return_value.returncode = 0
        signing.setup(SIGNER)
        run.assert_called_once_with(['/usr/bin/xcrun', 'notarytool', 'store-credentials',
                                     SIGNER.profile, '--team-id', TEAM,
                                     '--apple-id', 'example@example.com', '--validate'])
        check.assert_called_once_with(SIGNER)

    @patch('signing.sys.stdin.isatty', return_value=True)
    @patch('builtins.print')
    def test_cancel_or_missing_profile_never_reports_ready(self, display, _tty):
        with patch('builtins.input', return_value=''), patch('signing.subprocess.run') as run:
            with self.assertRaisesRegex(ValueError, 'Cancelled'):
                signing.setup(SIGNER)
            run.assert_not_called()
        with patch('builtins.input', return_value='example@example.com'), \
             patch('signing.subprocess.run') as run, \
             patch('signing.preflight', side_effect=ValueError('missing login')):
            run.return_value.returncode = 0
            with self.assertRaisesRegex(ValueError, 'missing login'):
                signing.setup(SIGNER)
        self.assertFalse(any('Ready.' in c.args[0] for c in display.call_args_list))

    @patch('signing.verify')
    @patch('signing.subprocess.run')
    def test_nested_first_even_inside_resources(self, run, verify):
        app = Path('In Situ TeX.app')
        paths = [app/'Contents/MacOS/In Situ TeX', app/'Contents/Resources/runtime/module.so',
                 app/'Contents/Frameworks/library.dylib']
        signing.sign_app(app, paths, SIGNER)
        self.assertEqual([c.args[0][-1] for c in run.call_args_list], paths[1:]+[app])
        for command in run.call_args_list:
            args = command.args[0]
            for arg in (FINGERPRINT, '--timestamp', '--options', 'runtime'):
                self.assertIn(arg, args)
            self.assertNotIn('--deep', args)
        self.assertEqual([c.args[0] for c in verify.call_args_list], paths[1:]+[app])
        self.assertTrue(verify.call_args.kwargs['deep'])

    @patch('signing.subprocess.run')
    @patch('signing.subprocess.check_output')
    def test_same_team_timestamp_and_hardening_required(self, output, run):
        valid = ('CodeDirectory v=20500 size=123 flags=0x10000(runtime) hashes=1+2\n'
                 'Authority=Developer ID Application: Example\n'
                 'Timestamp=Dec 24, 2026\nTeamIdentifier=' + TEAM)
        output.return_value = valid
        signing.verify('app', SIGNER, runtime=True)
        for missing in (TEAM, 'Timestamp=', 'Developer ID Application', 'runtime'):
            output.return_value = valid.replace(missing, 'other')
            with self.assertRaises(ValueError):
                signing.verify('app', SIGNER, runtime=True)

    @patch('signing.subprocess.run')
    @patch('signing.subprocess.check_output')
    def test_interrupted_submission_reuses_id_only_for_same_image(self, output, run):
        with tempfile.TemporaryDirectory() as tmp:
            image = Path(tmp)/'downloads'/'test.dmg'
            image.parent.mkdir()
            image.write_bytes(b'image')
            output.side_effect = [json.dumps({'id':ID}), OSError('offline'), '{"status":"Accepted"}']
            with self.assertRaises(OSError):
                signing.submit(image, SIGNER)
            signing.submit(image, SIGNER)
            self.assertEqual([c.args[0][2] for c in output.call_args_list], ['submit','wait','wait'])
            image.write_bytes(b'different')
            with self.assertRaisesRegex(ValueError, 'changed'):
                signing.submit(image, SIGNER)
            self.assertEqual(output.call_count, 3)

    @patch('signing.verify')
    @patch('signing.subprocess.run')
    @patch('signing.subprocess.check_output')
    def test_explicit_acceptance_required_before_stapling(self, output, run, verify):
        with tempfile.TemporaryDirectory() as tmp:
            image = Path(tmp)/'downloads'/'test.dmg'
            image.parent.mkdir()
            image.write_bytes(b'image')
            output.side_effect = [json.dumps({'id':ID}), '{"status":"Invalid"}', '{"status":"Accepted"}']
            with self.assertRaisesRegex(ValueError, 'not accepted'):
                signing.notarize(image, SIGNER)
            self.assertEqual([c.args[0][2] for c in run.call_args_list], ['log'])
            run.reset_mock()
            signing.notarize(image, SIGNER)
            self.assertEqual(run.call_args_list[:2], [
                call(['/usr/bin/xcrun', 'stapler', action, image], check=True)
                for action in ('staple','validate')])
            self.assertEqual(run.call_args.args[0][0], '/usr/sbin/spctl')
            self.assertEqual(verify.call_count, 3)

    @patch('signing.submit')
    @patch('signing.verify', side_effect=ValueError('ad hoc'))
    def test_never_upload_unsigned(self, verify, submit):
        with tempfile.TemporaryDirectory() as tmp:
            image = Path(tmp)/'test.dmg'
            image.touch()
            with self.assertRaisesRegex(ValueError, 'ad hoc'):
                signing.notarize(image, SIGNER)
            submit.assert_not_called()


if __name__ == '__main__':
    unittest.main()
