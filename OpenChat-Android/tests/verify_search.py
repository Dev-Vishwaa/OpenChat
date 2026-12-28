"""Read back real Web search and Deep search responses from the signed Android app."""
import hashlib,json,re,sys,zipfile
from pathlib import Path
from urllib.parse import urlsplit

root=Path(__file__).resolve().parents[1]
folder=root/'tests/results/search-live'
apk=root/'OpenChat-Standalone.apk'
digest=hashlib.sha256(apk.read_bytes()).hexdigest()
assert digest==(root/'OpenChat-Standalone.apk.sha256').read_text().split()[0]
with zipfile.ZipFile(apk) as z:
    for name in ['assets/app.js','assets/engine.js','classes.dex']:
        payload=z.read(name)
        for marker in (b'X-Subscription-Token',b'api.search.brave.com',b'braveKey'):
            assert marker not in payload,(name,marker)
print('PASS no Brave API endpoint, subscription header or search key field in APK')
for mode in sys.argv[1:] or ['search','deep']:
    data=json.loads((folder/mode/'result.json').read_text(encoding='utf-8'))
    assert data['release']==digest
    assert data['onlyNvidia'] and data['provider']=='nvidia' and data['mode']==mode
    assert not data['error'],data['error']
    steps=data['steps']
    sources=data['sources']
    text=data['reply']
    print(mode,data['elapsedMs'],'ms',data['usage'])
    print(text[:1200])
    indices={int(i) for i in re.findall(r'\[(\d+)\]',text)}
    assert data['renderedCitations'] and indices and min(indices)>=1 and max(indices)<=len(sources)
    support=data['evidenceChecks']
    assert support and all(indices.intersection(hits) for hits in support.values()),support
    print('Matched key facts to cited page passages:',support)
    assert all(s.get('read') and s['title'] for s in sources)
    urls=[urlsplit(s['url']) for s in sources]
    hosts={u.hostname for u in urls}
    assert all(u.scheme=='https' and u.hostname and u.hostname not in ('search.brave.com','www.google.com','duckduckgo.com') for u in urls)
    print('Domains',sorted(hosts))
    assert any(line.startswith('Read ') and ' pages' in line for line in steps)
    if mode=='search':
        assert 'Jezero' in text and re.search(r'(?i)Feb(?:ruary)?\.?\s+18|18\s+Feb|02-18',text) and '2021' in text
        assert 'Planning focused searches' not in steps
    else:
        assert 'Planning focused searches' in steps
        assert len({s.split(' · ',1)[1] for s in steps if s.startswith('Searching ') and ' · ' in s})>=2
        assert len(hosts)>=2 and len(indices)>=2
        assert 'Hubble' in text and 'Webb' in text and '2.4' in text and '6.5' in text
        assert re.search(r'(?i)infrared',text) and re.search(r'(?i)\bL2\b|Lagrange',text)
    print('PASS',mode, len(sources),'pages and',len(indices),'distinct citations',digest)
