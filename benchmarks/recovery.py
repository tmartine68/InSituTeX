"""Require a diagnostic followed by a fresh-reference raster after correction."""
from incremental import clock, json, path, session, signal

source = '\\documentclass{article}\n\\begin{document}\nAlpha.\n\\end{document}\n'
offset = source.index('Alpha')
bad = r'\BadCommand{}'
with session(source.replace('Alpha','Zlpha'),0) as ref:
    target = ref.digest
with session(source,0) as s:
    start = clock()
    s.send('change',path,offset,1,bad)
    signal.alarm(10)
    for line in s.p.stdout:
        if 'Undefined control sequence' in line:
            break
    else:
        raise RuntimeError('missing error diagnostic')
    diagnostic = (clock()-start)*1000
    start = clock()
    s.send('change',path,offset,len(bad),'Z')
    while s.wait(0) != target:
        if clock()-start > 10:
            raise TimeoutError
    print(json.dumps(dict(diagnostic_ms=round(diagnostic,2),
        recovery_ms=round((clock()-start)*1000,2),checksum=target)))
