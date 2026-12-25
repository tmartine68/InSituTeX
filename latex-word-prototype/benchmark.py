"""Full-recompile baseline only. Does not measure TeXpresso."""
import json,statistics
from pathlib import Path
from engine import render
sample=Path(__file__).with_name('sample.tex').read_text()
paragraphs='\n\n'.join(f'Experiment {i}. We model nuclear dynamics and electronic structure along a molecular trajectory. The reference energies determine the fit and the model predicts forces for new configurations.' for i in range(100))
long=sample.replace(r'\end{document}',paragraphs+'\n'+r'\end{document}')
for label,s in [('sample',sample),('long',long)]:
    rows=[]
    for i in range(5):
        r=render(s.replace('The electronic structure','The calculated electronic structure' if i%2 else 'The electronic structure',1),images=True)
        if 'error' in r: raise RuntimeError(r['error'])
        rows.append({k:r[k] for k in ['compile_ms','total_ms','mapped']}); rows[-1]['pages']=len(r['pages'])
    print(json.dumps({'label':label,'runs':rows,'median_compile_ms':statistics.median(x['compile_ms'] for x in rows),'median_total_ms':statistics.median(x['total_ms'] for x in rows)}))
