"""Read the signed APK. Exercise bundled UI assets in headless Brave using a synthetic offline transport."""
from pathlib import Path
import base64, json, zipfile, os, io, shutil, mimetypes
from urllib.parse import urlparse
from playwright.sync_api import sync_playwright
from docx import Document
from pptx import Presentation
from openpyxl import load_workbook
from xml.etree import ElementTree as ET

root=Path(__file__).resolve().parents[1]
tmp=root/'.build'
for k in ['TEMP','TMP','TMPDIR']: os.environ[k]=str(tmp)
results=root/'tests/results'
results.mkdir(exist_ok=True)
brave=Path(os.environ.get('BRAVE_PATH',r'C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe'))
errors=[]
transport="""window.dataStore={};window.dataFiles={};window.Mobile={request(id,op,payload){
 let a=JSON.parse(payload),v=true;
 if(op==='get')v=dataStore[a.key]||'';
 else if(op==='keys')v=[];
 else if(op==='put')dataStore[a.key]=a.value;
 else if(op==='saveFile'){let k=String(Object.keys(dataFiles).length);dataFiles[k]=a.data;v={name:a.name,id:k,size:atob(a.data).length}}
 else if(op==='readFile')v=dataFiles[a.id];
 else if(op==='chat'){receive(id,'token','Sample ');v={text:'Sample **reply**'}}
 queueMicrotask(()=>receive(id,'ok',v))
}}"""
with zipfile.ZipFile(root/'OpenChat-Standalone.apk') as apk, sync_playwright() as pw:
    assert not apk.testzip()
    assert all('device.js' not in n and 'qa.js' not in n and '.signing' not in n for n in apk.namelist())
    print('PASS package structure and isolation')
    def route(r):
        u=urlparse(r.request.url)
        if u.netloc!='openchat.invalid':raise RuntimeError('Unexpected request')
        key='assets'+u.path
        if key not in apk.namelist():r.fulfill(status=404);return
        mime='text/javascript' if key.endswith(('.js','.mjs')) else mimetypes.guess_type(key)[0] or 'application/octet-stream'
        r.fulfill(content_type=mime,body=apk.read(key))
    browser=pw.chromium.launch(executable_path=str(brave),headless=True,args=['--disable-background-networking','--disable-sync','--no-first-run'])
    page=browser.new_page(viewport={'width':390,'height':844})
    page.route('**/*',route)
    page.add_init_script(transport)
    page.on('pageerror', lambda err: errors.append(str(err)))
    page.set_default_timeout(7000)
    page.goto('https://openchat.invalid/index.html')
    page.wait_for_selector('#bots button',state='attached')
    page.wait_for_function('!loading && document.body.classList.contains("empty")')
    for key in ['blue-pink','blue-turquoise','orange-amber','Light','System','Dark']:
        page.locator('main header [data-act=settings]').click()
        page.locator(f'#appearance input[value="{key}"]').check()
        assert page.evaluate('JSON.parse(dataStore.home).appearance')==key
        assert page.evaluate('state.theme')=='Auto'
        assert page.locator('#sheet section').evaluate('el=>el.scrollWidth<=el.clientWidth')
        page.locator('#sheet [data-act=close]').click()
        if '-' in key:
            assert page.evaluate("getComputedStyle($('#compose')).backgroundImage.includes('linear-gradient')")
        for w,h in [(320,625),(360,395),(390,844),(844,390),(1340,850)]:
            page.set_viewport_size({'width':w,'height':h})
            page.locator('#prompt').focus()
            assert page.evaluate("""[document.body,$('#foot'),$('#compose'),$('main header')].every(el=>el.scrollWidth<=el.clientWidth+1)
                                && $('#send').getBoundingClientRect().bottom<=innerHeight+1"""),(key,w,h)
            page.locator('#prompt').blur()
        page.set_viewport_size({'width':390,'height':844})
    print('PASS 6 appearance choices, document design independence and 30 viewport combinations')
    for w,h in [(320,650),(390,844),(1024,768),(1440,920)]:
        page.set_viewport_size({'width':w,'height':h})
        assert page.evaluate('document.body.scrollWidth<=innerWidth && document.querySelector("#send").getBoundingClientRect().right<=innerWidth')
        print('PASS layout',w,h)
    page.set_viewport_size({'width':390,'height':844})
    page.locator('#toggle').click()
    assert page.locator('#bots button').count()==6
    page.locator('#bots [data-id=coder]').click()
    page.wait_for_function("chat.bot==='coder'&&!loading")
    page.locator('#prompt').fill("Hello")
    page.locator('#send').click()
    page.wait_for_selector('.md strong')
    assert page.locator('.md strong').text_content()=='reply'
    page.locator('[data-act=mode]').click()
    page.locator('[data-id=Precise]').click()
    page.wait_for_function("state.mode==='Precise'")
    print('PASS bot interaction, input, markdown, response mode')
    page.evaluate("""async()=>{await act('new');await act('project');$('#folder').value='Field test';await act('createProject');$('#prompt').value='Save me';await draft();let id=chat.id;await openChat('lead');await openChat(id)}""")
    assert page.locator('#prompt').input_value()=='Save me'
    print('PASS project and draft restore')
    for fmt in ['docx','pptx','xlsx','csv','pdf']:
        data=page.evaluate("""async fmt=>{
        let doc={title:'Testing & reporting',subtitle:'Review of findings',sections:[{heading:'Scope',body:'Key results and measures.'},{heading:'Findings',body:'Repeat measurements and record results.'}]};
        let sheet={title:'Plans & totals',columns:['Name','Count'],rows:[['One',1],['=example',24]]};
        let f=await packageDoc(['csv','xlsx'].includes(fmt)?sheet:doc,fmt,design('travel'));
        return await bytes(f)
        }""",fmt)
        b=base64.b64decode(data)
        buf=io.BytesIO(b)
        if fmt in ['docx','xlsx','pptx']:
            with zipfile.ZipFile(buf) as bundle:
                assert not bundle.testzip()
                for n in bundle.namelist():
                    if n.endswith(('.xml','.rels')):ET.fromstring(bundle.read(n))
            buf.seek(0)
        if fmt=='docx':
            text='\n'.join(p.text for p in Document(buf).paragraphs)
            assert 'Testing & reporting' in text and 'Repeat measurements' in text
        elif fmt=='pptx':
            deck=Presentation(buf)
            assert len(deck.slides)==3
            assert any('Repeat measurements' in s.text for s in deck.slides[-1].shapes if s.has_text_frame)
        elif fmt=='xlsx':
            sheet=load_workbook(buf).active
            assert sheet['B3'].value==24 and sheet['A3'].data_type=='s'
        elif fmt=='csv':
            assert b"'=example" in b
        elif fmt=='pdf':
            assert b.startswith(b'%PDF-') and b'%%EOF' in b
        print('PASS',fmt,len(b),'bytes')
    assert page.evaluate("Object.keys(THEMES).length")>=15
    print('PASS design library')
    print('Checking illustration policy and checkpoint behavior')
    page.evaluate("""()=>{
      const yes=(ok,name)=>{if(!ok)throw Error(name)};
      yes(Artwork.plan('Write a novel without images').count===0,'no images');
      yes(Artwork.plan('Illustrated private guide').blocked,'private materials');
      yes(Artwork.plan('Create a PDF with 3 images',true).blocked,'source uploads');
      yes(Artwork.plan('Include a visual only if necessary').count===0,'optional');
      yes(Artwork.plan('Create an illustrated PDF with three original illustrations.').count===3,'explicit');
      yes(Artwork.plan('Create a storybook with no pictures').count===0,'negative');
      yes(Artwork.plan('Make an illustrated storybook').provider==='Pollinations','image provider');
      const p=Manuscript.plan('Write an illustrated 3,200 to 4,100 word story in eight chapters. No recaps.','pdf');
      yes(p.count===8&&p.minimum===3200&&p.maximum===4100,'range');
      yes(Manuscript.excerpts('initial'+'.'.repeat(90000)+'elephant 7784'+'.'.repeat(90000)+'final','elephant 7784',3600).includes('elephant 7784'),'long context');
      yes(Artwork.cloudModel('poster')==='lucid'&&Artwork.cloudModel('lifelike')==='dev','model selection');
      let failed=false;
      try{Manuscript.validateBatch([{number:1,heading:'Chapter',body:'word '.repeat(80)}],[{heading:'first',body:'second'}],1)}catch{failed=true}
      yes(failed,'repeated batch');
    }""")
    print('PASS artwork intent, privacy, reference ranking, chapter order and range')
    exported=page.evaluate("""async()=>{
      const c=document.createElement('canvas');c.width=c.height=400;
      const ctx=c.getContext('2d');
      const pictures={};
      for(const [k,color] of ['#19304e','#d27922','#229977'].entries()){
        ctx.fillStyle=color;ctx.fillRect(0,0,400,400);pictures[k]=c.toDataURL('image/jpeg').split(',')[1]
      }
      const files={};
      for(const id of ['pdf','docx','pptx']){
       const doc={title:'Coastal light',subtitle:'Signals by the water',story:true,volume:true,sections:['The Harbor','The Watch'].map((heading,i)=>({heading,body:(i?'The light kept turning as the mist lifted. ':'At dusk they reached the harbor. ').repeat(id==='pptx'?2:44)}))};
       const f=await packageDoc(doc,id,design('atelier'),pictures);
       files[id]=await bytes(f)
      }
      return files
    }""")
    from pypdf import PdfReader
    for ext,b64 in exported.items():
        raw=io.BytesIO(base64.b64decode(b64))
        if ext=='pdf':
            pdf=PdfReader(raw)
            assert len({image.name for p in pdf.pages for image in p.images})==3
            assert sum(op==b'Do' for p in pdf.pages for _,op in p.get_contents().operations)==3
            assert len(pdf.pages[1]['/Annots'])==2
            assert all(p.extract_text().strip() for p in pdf.pages)
        else:
            with zipfile.ZipFile(raw) as z:
                for name in z.namelist():
                    if name.endswith(('.xml','.rels')):ET.fromstring(z.read(name))
            raw.seek(0)
            if ext=='docx':assert len(Document(raw).inline_shapes)==3
            else:assert sum(s.shape_type==13 for slide in Presentation(raw).slides for s in slide.shapes)==3
        print('PASS',ext,'3 artwork objects, cover and two chapters')
    assert not errors,errors
    print('PASS no page exceptions')
    browser.close()
