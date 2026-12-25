"""Alternate byte edits on identical inputs with and without the engine patch."""
import json
from statistics import median
from time import perf_counter
from bridge import MAIN, fresh, session

for count,page in [(1,0),(5,0),(5,2),(5,4)]:
    body = '\\newpage\n'.join(f'Page {i} Alpha.\n'+
        'We measure molecular properties at equilibrium. '*32+'\n' for i in range(count))
    source = '\\documentclass{article}\n\\begin{document}\n'+body+'\\end{document}\n'
    offset = source.index(f'{page} Alpha')+2
    states = (source,source[:offset]+'Z'+source[offset+1:])
    refs = [fresh(s,page) for s in states]
    assert refs[0].digest != refs[1].digest
    for original in (True,False):
        with session(source,page,original) as e:
            assert e.initial.digest == refs[0].digest
            if not original:
                assert e.initial.records == refs[0].records
            engine,validated = [],[]
            mapped = 0
            for i in range(20):
                state = 1-i%2
                expected = refs[state]
                src = states[state].encode()
                start = perf_counter()
                e.change(offset,1,chr(src[offset]))
                result = e.wait(page,lambda r:r.digest != refs[1-state].digest)
                engine.append(round(1000*(perf_counter()-start),2))
                assert result.digest == expected.digest
                if not original:
                    assert result.records == expected.records
                    glyphs = result.check({MAIN:src})
                    assert any(g.byte==offset for g in glyphs)
                    mapped = len(glyphs)
                validated.append(round(1000*(perf_counter()-start),2))
            print(json.dumps(dict(pages=count,target=page+1,bytes=len(source),
                backend='original' if original else 'tagged',startup_ms=e.startup,
                mapped=mapped,median_ms=round(median(engine),2),p95_ms=sorted(engine)[18],
                validated_median_ms=round(median(validated),2),raster_ms=engine,
                validated_ms=validated,checksums=[r.digest for r in refs])),flush=True)
