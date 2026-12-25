"""Fetch the exact upstream runtime archives, or verify local release inputs."""
from hashlib import sha256
from pathlib import Path
import subprocess
import sys

dest = Path(sys.argv[1])
dest.mkdir(parents=True, exist_ok=True)
archives = {
    'https://www.python.org/ftp/python/3.14.5/Python-3.14.5.tgz':
        '9c22bfe9939a6c5418fc74b289a5f1cc41859ae82ac6b163016b5844bd0a86bc',
    'https://files.pythonhosted.org/packages/a3/fb/b6761fa2d5266f2cdb24c3b91f4023070ab7848381417678e7a289a1d52a/pymupdf-1.28.2.tar.gz':
        '5e0be7908a715aa20333caddd73f1d6f01e4cd0c26e869fa2dd0b7f344da2249',
    'https://files.pythonhosted.org/packages/fa/01/3591f781b417b382a8487a2356e927acfe858b1043bab0ec47f6805bb109/pymupdf-1.28.2-cp310-abi3-macosx_11_0_arm64.whl':
        '7113846b35dbf0a033f088e4f4fb543dabeb4b0b12c112966a1ca1ee2d5eacae',
    'https://mupdf.com/downloads/archive/mupdf-1.28.2-source.tar.gz':
        '44075a84e329db55b9bef5f342a70fd26d69e48ad1d33cb89d9664581c641156',
}
for url, expected in archives.items():
    path = dest / url.split('/')[-1]
    if not path.exists():
        subprocess.run(['curl','--proto','=https','--proto-redir','=https','--retry','2',
                        '-fsSL','--max-time','240','-o',str(path)+'.part',url],check=True)
        Path(str(path)+'.part').replace(path)
    if sha256(path.read_bytes()).hexdigest()!=expected:
        raise SystemExit('Incorrect input digest for '+path.name)
    print('Verified',path.name)
