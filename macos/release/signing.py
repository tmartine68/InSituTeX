"""Local Developer ID setup, nested code signing, and Apple notarization.

Passwords are handled exclusively by Apple's interactive notarytool prompt.
The setup helper runs on the system Python supplied with Command Line Tools.
"""
import argparse
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import uuid


@dataclass(frozen=True)
class Identity:
    fingerprint: str
    team: str

    @property
    def profile(self):
        return 'InSituTeX-' + self.team


def select_identity(listing, fingerprint=''):
    matches = set(Identity(code.upper(), team) for code, team in re.findall(
        r'^\s*\d+\)\s+([a-fA-F0-9]{40})\s+"Developer ID Application: .*? \(([A-Z0-9]{10})\)"\s*$',
        listing, re.MULTILINE))
    if not matches:
        raise ValueError('No valid Developer ID Application certificate found. In Xcode Settings, '
                         'open Apple Accounts, select the paid team, then Manage Certificates '
                         'and add a Developer ID Application certificate.')
    if fingerprint:
        matches = {item for item in matches if item.fingerprint == fingerprint.upper()}
        if not matches:
            raise ValueError('The requested Developer ID Application identity is unavailable.')
    if len(matches) != 1:
        raise ValueError('Multiple identities found. Set INSITUTEX_SIGNING_IDENTITY to the '
                         'full certificate fingerprint from security find-identity -v -p codesigning.')
    return matches.pop()


def identity(fingerprint=''):
    listing = subprocess.check_output(
        ['/usr/bin/security', 'find-identity', '-v', '-p', 'codesigning'], text=True)
    return select_identity(listing, fingerprint or os.getenv('INSITUTEX_SIGNING_IDENTITY', ''))


def setup(signer):
    if not sys.stdin.isatty():
        raise ValueError('Run Set Up Signing.command directly in Terminal.')
    print('In Situ TeX • Apple notarization setup')
    print('Team', signer.team, '• Keychain profile', signer.profile)
    print('Create an app-specific password at https://account.apple.com/ under Sign-In and Security.')
    print('Apple will prompt for that password privately. Do not enter your regular password.')
    email = input('Apple Account email for this team (Return to cancel): ').strip()
    if not email:
        raise ValueError('Cancelled. No credentials were stored.')
    if '@' not in email or email.startswith('-') or any(c.isspace() for c in email):
        raise ValueError('Please enter an Apple Account email address.')
    # Inherit the terminal so only notarytool sees its secure password prompt.
    result = subprocess.run(['/usr/bin/xcrun', 'notarytool', 'store-credentials', signer.profile,
                             '--team-id', signer.team, '--apple-id', email, '--validate'])
    if result.returncode:
        raise ValueError('Apple could not save the credentials. Check the information above.')
    # Check access again through the saved profile, just as submission does.
    preflight(signer)
    print('Ready. Apple validated the saved profile. No app has been submitted.')


def notary_command(signer, action, *args):
    return ['/usr/bin/xcrun', 'notarytool', action, *args, '--keychain-profile', signer.profile]


def preflight(signer):
    for tool in ('notarytool', 'stapler'):
        subprocess.run(['/usr/bin/xcrun', '--find', tool], stdout=subprocess.DEVNULL, check=True)
    # Validate profile access before a lengthy build. Don't print or retain team history.
    result = subprocess.run(notary_command(signer, 'history'), stdout=subprocess.DEVNULL)
    if result.returncode:
        raise ValueError('Check your internet connection and the Keychain profile. '
                         'Run Set Up Signing.command to configure the profile.')


def verify(path, signer, *, runtime=False, deep=False):
    args = ['/usr/bin/codesign', '--verify', '--strict']
    if deep:
        args.append('--deep')
    subprocess.run([*args, path], check=True)
    if signer or runtime:
        details = subprocess.check_output(['/usr/bin/codesign', '-dvvv', path],
                                          stderr=subprocess.STDOUT, text=True)
        if signer and not (re.search(r'^Authority=Developer ID Application: ', details, re.M)
                           and 'TeamIdentifier=' + signer.team in details.splitlines()
                           and re.search(r'^Timestamp=.+', details, re.M)):
            raise ValueError(f'Expected a timestamped Developer ID signature for team {signer.team} on {path}')
        if runtime and not re.search(r'^CodeDirectory .*flags=\S*\b(runtime)\b', details, re.M):
            raise ValueError(f'Missing hardened runtime on {path}')


def sign(path, signer, *, runtime=False):
    args = (['--sign', signer.fingerprint, '--timestamp'] if signer
            else ['--sign', '-', '--timestamp=none'])
    if runtime:
        args += ['--options', 'runtime']
    subprocess.run(['/usr/bin/codesign', '--force', *args, path], check=True)


def sign_app(app, binaries, signer=None):
    launcher = app/'Contents/MacOS/In Situ TeX'
    if launcher not in binaries:
        raise ValueError('Missing native launcher')
    # Ad hoc signatures have no team. With library validation enabled they
    # cannot load the bundled Python extensions. Never relax validation.
    runtime = bool(signer)
    # Signing the bundle signs its main executable. All other native files,
    # including Python modules in Resources, must be sealed first.
    nested = [path for path in binaries if path != launcher]
    for target in [*nested, app]:
        sign(target, signer, runtime=runtime)
    for target in [*nested, app]:
        verify(target, signer, runtime=runtime, deep=target == app)


def submit(dmg, signer):
    """Resume the same submission if polling was interrupted, never a different file."""
    receipt = dmg.parent.parent / (dmg.name + '.submission.json')
    digest = hashlib.sha256(dmg.read_bytes()).hexdigest()
    if receipt.exists():
        data = json.loads(receipt.read_text())
        if data['sha256'] != digest or data['team'] != signer.team:
            raise ValueError('The signed disk image or team has changed. Start a fresh build.')
        submission = str(uuid.UUID(data['id']))
    else:
        response = subprocess.check_output(notary_command(
            signer, 'submit', dmg, '--no-wait', '--output-format', 'json'), text=True)
        submission = str(uuid.UUID(json.loads(response)['id']))
        with receipt.open('x') as file:
            json.dump(dict(id=submission, sha256=digest, team=signer.team), file)
    print('Waiting for Apple submission', submission, flush=True)
    result = subprocess.check_output(notary_command(
        signer, 'wait', submission, '--output-format', 'json'), text=True)
    status = json.loads(result)['status']
    if status != 'Accepted':
        if status in ('Invalid', 'Rejected'):
            subprocess.run(notary_command(signer, 'log', submission, receipt.with_suffix('.log')))
        raise ValueError(f'Apple status {status}. Submission {submission} was not accepted.')
    if hashlib.sha256(dmg.read_bytes()).hexdigest() != digest:
        raise ValueError('Disk image changed while awaiting notarization.')


def notarize(dmg, signer):
    if not dmg.is_file() or dmg.is_symlink() or dmg.suffix != '.dmg':
        raise ValueError('Expected a regular .dmg file')
    # Refuse ad hoc, unsigned or wrong-team images before any upload.
    verify(dmg, signer)
    submit(dmg, signer)
    for action in ('staple', 'validate'):
        subprocess.run(['/usr/bin/xcrun', 'stapler', action, dmg], check=True)
    verify(dmg, signer)
    subprocess.run(['/usr/sbin/spctl', '--assess', '--type', 'open', '--context',
                    'context:primary-signature', '--verbose=2', dmg], check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='action', required=True)
    for action in ('setup', 'preflight'):
        commands.add_parser(action)
    for action in ('verify-app', 'sign-image', 'notarize'):
        command = commands.add_parser(action)
        command.add_argument('image', type=Path)
        command.add_argument('--identity', default='')
    args = parser.parse_args()
    signer = identity(getattr(args, 'identity', ''))
    if args.action == 'setup':
        setup(signer)
    elif args.action == 'preflight':
        preflight(signer)
        print(signer.fingerprint)
    elif args.action == 'verify-app':
        verify(args.image, signer, runtime=True, deep=True)
    elif args.action == 'sign-image':
        sign(args.image, signer)
        verify(args.image, signer)
    else:
        notarize(args.image, signer)


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as error:
        sys.exit(str(error))
