"""Classic BibTeX workflow for a trusted project in a disposable directory."""
from pathlib import PurePosixPath
import re
import subprocess


def job_name(root):
    # XeLaTeX runs from the project directory. Even "paper/main.tex" writes
    # main.aux, main.pdf, etc. at the top level, alongside the input folders.
    return PurePosixPath(root).stem


def auxiliary(folder):
    # \include writes a separate .aux alongside each included chapter. Their
    # basenames may match, so keep the paths used by the root \@input lines.
    return {p.relative_to(folder).as_posix():p.read_bytes() for p in folder.rglob('*')
            if p.suffix in ('.aux','.out','.bbl') and not p.is_symlink() and p.is_file()}


def bib_inputs(seed,root):
    # Follow the actual aux tree in citation order, including \include chapters.
    # Manual thebibliography also produces \citation, but never \bibdata.
    aux = {k:v for k,v in seed.items() if k.endswith('.aux')}
    commands = []
    def visit(name):
        raw = aux.pop(name,b'')
        for match in re.finditer(rb'^\\(@input|bibdata|bibstyle|citation)\{([^{}]*)\}',raw,re.M):
            kind,value = match.groups()
            if kind==b'@input':
                visit(value.decode().removeprefix('./'))
            else:
                commands.append((kind,value))
    visit(job_name(root)+".aux")
    return commands


def tex_pass(folder,root,*,pdf=False):
    command = ['xelatex','-no-shell-escape','-halt-on-error','-interaction=nonstopmode','-synctex=1']
    if not pdf:
        command.append('-no-pdf')
    proc = subprocess.run([*command,root],cwd=folder,stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT,timeout=35)
    if proc.returncode:
        raise ValueError(proc.stdout.decode(errors='replace')[-1200:])
    return proc.stdout


def generated_acs_database(folder,job,name):
    """Recognize achemso's control and notes file in this TeX build only."""
    # The class and package prepend acs-\jobname to \bibdata. Never use an
    # arbitrary path from an .aux file to search for a missing database.
    if name != f'acs-{job}.bib':
        return False
    path = folder/name
    if path.is_symlink() or not path.is_file():
        return False
    with path.open('rb') as stream:
        return bool(re.search(rb'(?im)^[ \t]*@control\s*\{\s*achemso-control\s*,',stream.read(4096)))


def run_bibtex(folder,root,files,inputs):
    """Generate exactly the bibliography requested by the actual TeX pass."""
    data = [v for k,v in inputs if k==b'bibdata']
    if not data:
        return []
    job = job_name(root)
    for raw in data:
        for item in raw.decode().split(','):
            name = item.strip().removeprefix('./')
            if not name.endswith('.bib'):
                name += '.bib'
            if name not in files and not generated_acs_database(folder,job,name):
                raise ValueError(f'BibTeX needs {name}. Open the main file with its database.')
    if not any(k==b'citation' for k,v in inputs):
        # A resumed job may have just removed the last citation.
        (folder/(job+'.bbl')).unlink(missing_ok=True)
        return []  # A linked library can be empty until the first citation.
    if not any(k==b'bibstyle' for k,v in inputs):
        raise ValueError(r'Choose a BibTeX style in the source, e.g. \bibliographystyle{plain}.')
    try:
        proc = subprocess.run(['bibtex',job+'.aux'],cwd=folder,stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=25)
    except FileNotFoundError as err:
        raise ValueError('BibTeX was not found in the local TeX installation.') from err
    log = proc.stdout.decode(errors='replace')
    if proc.returncode or not (folder/(job+'.bbl')).is_file():
        raise ValueError('BibTeX failed. Check the database and .bst style.\n'+log[:1400])
    return [s[len('Warning--'):] for s in log.splitlines() if s.startswith('Warning--')]


def prepare(folder,root,files):
    """Seed clean, tagged and checkpointed XeTeX with the same .bbl and labels."""
    tex_pass(folder,root)
    inputs = bib_inputs(auxiliary(folder),root)
    for _ in range(3):
        warnings = run_bibtex(folder,root,files,inputs)
        if not (folder/(job_name(root)+'.bbl')).is_file():
            return warnings
        tex_pass(folder,root)
        updated = bib_inputs(auxiliary(folder),root)
        if updated==inputs:
            return warnings
        inputs = updated
    raise ValueError('BibTeX citations kept changing across LaTeX passes. Check the source.')
