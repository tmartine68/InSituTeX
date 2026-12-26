"""Locate literal graphic filenames without evaluating LaTeX."""
import re
from typing import NamedTuple

from captions import GAP, RAW, TOKEN, WRAPPERS
from project_paths import IMAGE_SUFFIXES, RENDER_PATH


class Figure(NamedTuple):
    command: int
    start: int
    end: int


FLOATS = {'figure','figure*'}
COMMANDS = {r'\includegraphics',r'\includegraphics*'}
# Preserve any explicit ./ in the source range, but omit it from lookups.
NAME = re.compile(r'(?:\./)?(' + RENDER_PATH + ')')
GRAPHICS_PATH = re.compile(r'\\graphicspath\s*\{((?:\s*\{(?:\./)?' + RENDER_PATH + r'/\})+)\s*\}')
TOKENS = re.compile(r'\\newif\s*\\if[A-Za-z@]+|' + TOKEN.pattern + r'|\$\$?',re.S)
# A command immediately preceding the graphic might consume the control
# sequence itself (for example \string\includegraphics or \let\includegraphics).
NO_ARGUMENT = {r'\centering',r'\raggedleft',r'\raggedright',r'\hfill',r'\vfill',
               r'\quad',r'\qquad',r'\noindent',r'\par',r'\newline',r'\\',r'\clearpage',
               r'\newpage',r'\fi',r'\)',r'\]'}


def graphics_paths(preamble):
    """Only expand a single literal list of project folders in the root."""
    code = re.sub(r'(?<!\\)%[^\r\n]*','',preamble).partition(r'\begin{document}')[0]
    declaration = GRAPHICS_PATH.search(code)
    if not declaration or code.count(r'\graphicspath')!=1:
        return ()
    return tuple(p.removeprefix('./') for p in re.findall(r'\{([^{}]+)\}',declaration[1]))


def resolve_graphic(path,files,prefixes=()):
    """Resolve only a literal, unique project image. Never search the host."""
    match = NAME.fullmatch(path)
    if not match:
        return None
    name = match[1]
    extensions = ('',) if name.endswith(IMAGE_SUFFIXES) else IMAGE_SUFFIXES
    matches = {prefix+name+ext for prefix in ('',*prefixes) for ext in extensions
               if prefix+name+ext in files}
    return next(iter(matches)) if len(matches)==1 else None


def _filename(source,token):
    pos = GAP.match(source,token.end()).end()
    if not token[0].endswith('*') and source.startswith('*',pos):
        pos = GAP.match(source,pos+1).end()
    if source.startswith('[',pos):
        depth = 0
        for item in TOKEN.finditer(source,pos+1):
            t = item[0]
            if item[1] or t in COMMANDS or (not depth and t in ('[','}')):
                return None
            if t==']' and not depth:
                pos = GAP.match(source,item.end()).end()
                break
            if t=='{':
                depth += 1
            elif t=='}':
                depth -= 1
        else:
            return None
    if source.startswith('{',pos):
        end = source.find('}',pos+1)
        if end>pos and NAME.fullmatch(source,pos+1,end):
            return Figure(token.start(),pos+1,end)


def scan_figures(source,main,styles=frozenset()):
    """Yield command and filename offsets in Python string indices."""
    if r'\includegraphics' not in source:
        return
    def allowed(env):
        return (sum(e in FLOATS for e in env)<=1
                and all(e in FLOATS or e in WRAPPERS or e in styles for e in env))
    yield from scan_commands(source,main,COMMANDS,_filename,allowed)


def scan_commands(source,main,commands,parse,allowed,no_argument=NO_ARGUMENT):
    """Scan literal commands in prose, excluding definitions and arguments.

    Wait for matching ends before exposing objects in nested environments.
    """
    active = not main
    env,pending = [],[]
    pos = previous = depth = conditional = 0
    math = None
    option = False
    takes_argument = False
    while token := TOKENS.search(source,pos):
        pos = token.end()
        t,name = token[0],token[1]
        if t.startswith('%'):
            continue
        adjacent = (t=='[' or t in commands) and GAP.fullmatch(source,previous,token.start())
        argument = takes_argument and adjacent
        takes_argument = not name and t.startswith('\\') and t not in no_argument
        previous = pos
        if conditional:
            if t.startswith(r'\if'):
                conditional += 1
            elif t==r'\fi':
                conditional -= 1
        elif t=='{':
            depth += 1
        elif t=='}':
            depth -= 1
            if depth<0:
                return
        elif depth:
            continue
        elif math:
            if t==math:
                math = None
        elif adjacent and t=='[':
            option = True
        elif option:
            if t==']':
                option = False
        elif t in ('$', '$$', r'\(', r'\['):
            math = {r'\(':r'\)',r'\[':r'\]'}.get(t,t)
        elif t.startswith(r'\if') and t!=r'\ifthenelse':
            conditional = 1
        elif name and t.startswith(r'\begin'):
            if name in RAW:
                end = r'\end{'+name+'}'
                stop = source.find(end,pos)
                if stop<0:
                    return
                pos = stop+len(end)
            elif name=='document':
                active = True
            elif active:
                env.append(name)
        elif name=='document' or t==r'\endinput':
            return
        elif name and active:
            if not env or env.pop()!=name:
                return
            if not env:
                yield from pending
                pending.clear()
        elif active and t in commands and not argument and allowed(env):
            field = parse(source,token)
            if field:
                if env:
                    pending.append(field)
                else:
                    yield field
                previous = pos = field.end+1
                takes_argument = False
