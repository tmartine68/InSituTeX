"""Locate ordinary todonotes comments without interpreting their contents."""
import re
from typing import NamedTuple

from captions import WRAPPERS, command_body
from figures import NO_ARGUMENT, scan_commands


class Comment(NamedTuple):
    command: int
    start: int
    end: int


COMMANDS = {r'\todo',r'\InSituTodo'}


def comment_command(root):
    """Choose one command for the entire project, including included chapters."""
    code = re.sub(r'(?<!\\)%[^\r\n]*','',root)
    preamble = re.split(r'\\begin\s*\{document\}',code,maxsplit=1)[0]
    if re.search(r'\\NewCommandCopy\{\\InSituTodo\}\{\\todo\}\s*\\let\\todo\\InSituOriginalTodo\b',preamble):
        return r'\InSituTodo'
    return r'\todo'


def _comment(source,token):
    body = command_body(source,token.end(),COMMANDS)
    if body:
        return Comment(token.start(),*body)


def scan_comments(source,main,prose=frozenset(),command=r'\todo'):
    """Only literal calls. Ignore definitions, examples and nested notes."""
    if command not in source:
        return
    containers = (WRAPPERS | prose) - {'table','tabular','thebibliography'}
    yield from scan_commands(source,main,{command},_comment,
                             lambda env: all(e in containers for e in env),
                             NO_ARGUMENT | {r'\item',r'\maketitle',r'\listoftodos'})


def tag_comment(source,field,opening,closing):
    # A margin note is shipped separately from the surrounding paragraph.
    # Send the markers *inside* its argument so they follow the note. A
    # different macro named \todo is not enough to prove package ownership.
    def guarded(marker):
        return r'\ifcsname ver@todonotes.sty\endcsname'+marker+r'\fi{}'
    return (source[field.command:field.start]+guarded(opening)+
            source[field.start:field.end]+guarded(closing)+'}')


def comment_frames(pairs,clean,tagged):
    """Recover the actual TikZ background on both copies of the page.

    In the tagged PDF an author or caption prefix may occur between the
    border and the first marker. Never infer a note from its text or color.
    """
    def frame(log,index):
        if index<1 or log[index][0]!='stroke-path' or log[index-1][0]!='fill-path':
            return None
        return tuple(round(x,2) for _,box in log[index-1:index+1] for x in box)
    original = {frame(clean,i) for i in range(len(clean)) if clean[i][0]=='stroke-path'}
    for key,start,stop,_,_ in pairs:
        i = start-1
        while i>=0 and tagged[i][0]=='fill-text':
            i -= 1
        pair = frame(tagged,i)
        if pair and pair in original:
            yield key,pair[:4],stop==start+1
