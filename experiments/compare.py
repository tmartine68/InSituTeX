"""Compare complete SVG page payloads across the two historical builds."""
from pathlib import Path
import xml.etree.ElementTree as ET

def pages(folder):
    root = ET.parse(Path('.local') / folder / 'main.html')
    return [page.text for page in root.findall('page')]

native = pages('native')
assert len(native) == 1 and native == pages('check')
tags = ET.fromstring(native[0]).findall('.//tspan')
assert len(tags) == 111
print('Identical SVG page with',len(tags),'tags')
