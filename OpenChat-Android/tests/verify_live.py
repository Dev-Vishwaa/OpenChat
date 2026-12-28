"""Check real Android task outputs without issuing any provider requests."""
import json,re,hashlib,sys
from pathlib import Path
from pypdf import PdfReader
from pptx import Presentation
from docx import Document
from openpyxl import load_workbook

project=Path(__file__).resolve().parents[1]
folder=project/'tests/results/live'
digest=hashlib.sha256((project/'OpenChat-Standalone.apk').read_bytes()).hexdigest()
formats=dict(scout='xlsx',lead='pdf',artist='pptx',researcher='docx',coder='html')
def check(bot):
    run=json.loads((folder/bot/'result.json').read_text('utf8'))
    file=folder/bot/(bot+'.'+formats[bot])
    assert run['release']==digest, 'Regenerate this example against the current build'
    assert not run['error'] and run['files']==1 and run['provider']=='nvidia' and run['usage']['requests']>0
    assert run['sha256']==hashlib.sha256(file.read_bytes()).hexdigest()
    if bot=='scout':
        rows=list(load_workbook(file).active.values)[1:]
        print(rows)
        assert [(r[0],r[1],r[2],r[3]) for r in rows]==[('Beacon',1200,12,100),('Cedar',1600,20,80),('Atlas',1800,24,75)]
        assert all(r[1]/r[2]==r[3] and r[4] for r in rows)
    if bot=='lead':
        pages=PdfReader(file).pages
        text='\n'.join(p.extract_text() for p in pages)
        print(len(pages),'pages',text[:230],text[-310:])
        assert 'Harbor Launch Plan' in text and all(re.search(r'\b0'+str(i)+r'\s+',text) for i in range(1,5))
        assert 'Risks and mitigations' in text
        amounts=re.findall(r'USD\s+([0-9,]+(?:\.\d+)?)',text.split('Proposed budget')[-1])
        print('Budget',amounts)
        assert len(amounts)>=4
        vals=[float(s.replace(',','')) for s in amounts[:4]]
        assert sum(vals[:3])==vals[3]==12000
        assert re.search(r'\b[DT][-+]\d+',text,re.I)
    if bot=='artist':
        deck=Presentation(file)
        assert len(deck.slides)==5
        text='\n'.join(s.text for slide in deck.slides for s in slide.shapes if s.has_text_frame)
        print(text[:1100])
        assert 'After Rain' in text and len(set(re.findall('#[a-fA-F0-9]{6}',text)))>=3
    if bot=='researcher':
        text='\n'.join(p.text for p in Document(file).paragraphs)
        print(text[:460],text[-420:])
        cited=set(re.findall(r'\b[A-Z]{2}\d{6,}[A-Z]?\d?\b',text))
        records={s['record']:s['year'] for s in run['sources']}
        assert len(cited)>=2 and cited.issubset(records)
        assert len(re.findall(r'\[\d+\]',text))>=2 and 'abstract' in text.lower()
        assert all(str(records[c]) in text for c in cited)
        by_id={s['record']:i for i,s in enumerate(run['sources'],1)}
        for token,c in re.findall(r'\[(\d+)\]\s*\(?([A-Z]{2}\d{6,}[A-Z]?\d?)\b',text):
            assert by_id[c]==int(token),(c,token)
        for c,year in re.findall(r'\b([A-Z]{2}\d{6,}[A-Z]?\d?)\b\s*(?:\(|,\s*)(\d{4})\b',text):
            assert str(records[c])==year,(c,year,records[c])
        print('IDs',sorted(cited),'out of',len(records),'compared')
    if bot=='coder':
        html=file.read_text('utf8').strip()
        assert html.lower().startswith('<!doctype html>') and html.lower().endswith('</html>')
        assert len([s for s in run['steps'] if s.startswith('Passed')])>=2
        print('\n'.join(run['steps']))
    print('PASS',bot,run['model'],run['elapsedMs'],'ms',file.name)
for role in sys.argv[1:] or list(formats):
    check(role)
