"""First and repeated tagged backend renders, excluding the format build."""
import json
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root/'latex-word-prototype'))
from tagged import render

source = (root/'latex-word-prototype/sample.tex').read_text()
for i in range(6):
    result = render(source.replace('a molecule', 'a small molecule') if i%2 else source)
    print(json.dumps({key:result[key] for key in ('compile_ms','total_ms','mapped')}),flush=True)
