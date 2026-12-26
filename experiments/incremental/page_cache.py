"""One checkpoint revision of PDF-derived data. Never used for PDF export."""
from dataclasses import dataclass, field
from hashlib import sha256
import re


# Walk MuPDF's serialization of the parsed object, never scan binary streams
# for references. Extra matches in PDF strings can only add dependencies.
_REFERENCE = re.compile(r'(?<![0-9])([0-9]{1,10}) [0-9]+ R')
_INHERITED = {'Resources', 'MediaBox', 'CropBox', 'Rotate'}


class PageKeys:
    """Fingerprint actual converter output, including shared fonts and images.

    A page's content stream alone is insufficient. Include transitively
    referenced objects, raw stream bytes and inherited page attributes.
    A changed object number is a harmless miss. Unknown document-wide
    display settings or unreadable dependencies disable reuse.
    """
    def __init__(self, document):
        self.document = document
        self.objects = {}
        catalog = document.xref_get_keys(document.pdf_catalog())
        self.supported = not {'OCProperties','AcroForm','OutputIntents'}.intersection(catalog)

    def dependency(self, number):
        if number in self.objects:
            return self.objects[number]
        doc = self.document
        obj = doc.xref_object(number, compressed=True, ascii=True)
        if not obj or obj=='null':
            raise ValueError('unresolved PDF dependency')
        digest = sha256(obj.encode())
        if doc.xref_is_stream(number):
            digest.update(sha256(doc.xref_stream_raw(number)).digest())
        if '/Type/Pages' in obj and doc.xref_get_key(number,'Type')==('name','/Pages'):
            # The parent dictionary itself is hashed. Descending through
            # Kids would spuriously invalidate every sibling after each edit.
            keys = set(doc.xref_get_keys(number))
            if keys - _INHERITED - {'Type','Kids','Count','Parent'}:
                raise ValueError('unknown page-tree attributes')
            obj = ' '.join(doc.xref_get_key(number,k)[1]
                           for k in sorted(keys & (_INHERITED | {'Parent'})))
        children = tuple(map(int, _REFERENCE.findall(obj)))
        self.objects[number] = result = (digest.digest(),children)
        return result

    def key(self, page):
        if not self.supported:
            return None
        try:
            pending = [page.xref]
            seen = set()
            digest = sha256()
            while pending:
                number = pending.pop()
                if number in seen:
                    continue
                seen.add(number)
                value,children = self.dependency(number)
                digest.update(number.to_bytes(8,'big'))
                digest.update(value)
                pending.extend(children)
            return digest.digest()
        except (ValueError, RuntimeError, TypeError, OverflowError):
            return None


@dataclass
class Revision:
    # No Document, Page, Pixmap, encoded images or earlier revisions retained.
    characters: int = 0
    keys: list = field(default_factory=list)
    pages: dict = field(default_factory=dict)
    schema: dict = field(default_factory=dict)
    traces: dict = field(default_factory=dict)
    verified: dict = field(default_factory=dict)
    digests: list = field(default_factory=list)
    shift_base: list = field(default_factory=list)

    def retain(self, history):
        # One new glyph can change a shared font subset on every page.
        # Keep the immediately preceding variant for undo on smaller jobs.
        # Bound retained extraction by the number of clean page characters.
        if self.characters>200_000:
            history.clear()
            return
        previous = history[:1] if self.characters<=65_536 else []
        history[:] = [self]+[r for r in previous if r.characters<=65_536]
