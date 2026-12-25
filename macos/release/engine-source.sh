#!/bin/bash
# Usage: bash macos/release/engine-source.sh path/to/InSituTeX-Engine-Source.tar.gz
# Read the exact upstream Git objects, never a developer's generated build tree.
set -euo pipefail
root=$(cd "$(dirname "$0")/../.." && pwd)
exec python3 - "$root" "${1:?Specify the output .tar.gz path}" <<'PY'
import gzip
import hashlib
import io
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile

root, output = map(Path, sys.argv[1:])
upstream = root / "upstream/texpresso"
revision = "e8df7709077b2f86f6e16e6c86ceefb86de06f8d"
prefix = "InSituTeX-Engine-Source/"
files = {}

def git(*args):
    return subprocess.check_output(["git", "--no-replace-objects", "-C", upstream, *args])

# Verify all files and execute bits against the pinned tree. This also catches
# local Git attributes causing export-ignore or export-subst changes.
expected = {}
for line in git("ls-tree", "-r", revision).decode().splitlines():
    spec, name = line.split("\t", 1)
    mode, kind, object_id = spec.split()
    if kind != "blob" or mode not in ("100644", "100755"):
        raise SystemExit("Unexpected TeXpresso tree entry " + name)
    expected[name] = (int(mode[-3:], 8), object_id)

with tarfile.open(fileobj=io.BytesIO(git("archive", "--format=tar", revision))) as src:
    for member in src:
        if member.isdir():
            continue
        if not member.isfile() or member.name not in expected:
            raise SystemExit("Unexpected TeXpresso archive entry " + member.name)
        mode, object_id = expected.pop(member.name)
        data = src.extractfile(member).read()
        blob = hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()
        if blob != object_id or (member.mode & 0o111) != (mode & 0o111):
            raise SystemExit("TeXpresso archive mismatch for " + member.name)
        files["upstream/texpresso/" + member.name] = (mode, data)
if expected:
    raise SystemExit("Missing TeXpresso files " + str(sorted(expected)))

def include(name):
    path = root / name
    if not path.is_file() or path.is_symlink():
        raise SystemExit("Missing source file " + name)
    files[name] = (0o755 if name.endswith(".sh") else 0o644, path.read_bytes())

for name in ("LICENSE", "macos/release/ENGINE-NOTICES.md", "macos/release/engine-source.sh"):
    include(name)
for name in ("GPLv2", "GPLv3", "LGPLv2.1", "LGPLv3", "NOTICES"):
    include("macos/release/engine-licenses/" + name + ".txt")
for name in ("build.sh", "browser-build.sh", "checkpoint-build.sh", "texpresso.patch",
             "author.patch", "headings.patch", "browser.patch", "checkpoint.patch", "checkpoint.h"):
    include("experiments/incremental/" + name)

# Keep the original scripts and make copies that take the bundled source
# instead of archiving a local Git checkout. Both use identical patches.
for name in ("build", "checkpoint-build"):
    stem = "experiments/incremental/" + name
    script = files[stem + ".sh"][1].decode()
    archive = [s for s in script.splitlines() if s.startswith("git -C upstream/texpresso archive ")]
    if len(archive) != 1 or revision not in script:
        raise SystemExit("Check upstream source selection in " + stem + ".sh")
    script = script.replace(archive[0], 'cp -R upstream/texpresso/. "$target/"')
    files[stem + "-offline.sh"] = (0o755, script.encode())

files["README.md"] = (0o644, b"""# In Situ TeX engine source

TeXpresso commit e8df7709077b2f86f6e16e6c86ceefb86de06f8d is under
`upstream/texpresso`. It includes the original notices, sources and tests.
See [engine notices](macos/release/ENGINE-NOTICES.md) for credits and
[LICENSE](LICENSE) for In Situ TeX's AGPLv3 terms.

For an independent local rebuild on Apple Silicon, install Apple's command
line tools, MacTeX and the libraries listed in the corresponding In Situ TeX
README. From this directory, run the following with Homebrew on your PATH.

```sh
export PATH="/Library/TeX/texbin:/opt/homebrew/bin:$PATH"
bash experiments/incremental/build-offline.sh
bash experiments/incremental/browser-build.sh
bash experiments/incremental/checkpoint-build-offline.sh
```

The offline variants copy the included TeXpresso tree before applying the
patches. The original scripts use a Git checkout. The tagged engine and
renderer appear under `.local/tagged-txp/build` and the project engine under
`.local/project-txp/build`. These development builds use local libraries.
For the distributed build, use `macos/release/engines.sh` from the matching
application release and its documented library sources.
""")

# Normalize metadata so the archive has neither local paths nor account names.
files["SHA256SUMS"] = (0o644, "".join(
    hashlib.sha256(data).hexdigest() + "  " + name + "\n"
    for name, (_, data) in sorted(files.items())).encode())
output.parent.mkdir(parents=True, exist_ok=True)
with tempfile.TemporaryDirectory(dir=output.parent) as temp:
    artifact = Path(temp) / "engine.tar.gz"
    with artifact.open("wb") as stream, gzip.GzipFile(filename="", fileobj=stream, mode="wb", mtime=0) as gz:
        with tarfile.open(fileobj=gz, mode="w") as archive:
            for name, (mode, data) in sorted(files.items()):
                member = tarfile.TarInfo(prefix + name)
                member.mode, member.size = mode, len(data)
                archive.addfile(member, io.BytesIO(data))
    with tarfile.open(artifact) as archive:
        for entry in archive:
            if not entry.isfile() or not entry.name.startswith(prefix):
                raise SystemExit("Invalid output archive entry " + entry.name)
            mode, data = files.pop(entry.name[len(prefix):])
            if mode != entry.mode or data != archive.extractfile(entry).read():
                raise SystemExit("Incorrect archive contents for " + entry.name)
        if files:
            raise SystemExit("Incomplete engine archive")
    os.replace(artifact, output)
print(hashlib.sha256(output.read_bytes()).hexdigest(), output, sep="  ")
PY
