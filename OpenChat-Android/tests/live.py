"""One explicitly selected live role on the disposable OpenChatQA emulator."""
import os, pathlib, sys, json, re, socket, struct, secrets, subprocess, time, hashlib

project=pathlib.Path(__file__).resolve().parents[1]
adb=[str(project/'.tools/sdk/platform-tools/adb.exe'),'-P','5049','-s','emulator-5580']
def run(*args):
    return subprocess.check_output([*adb,*args],timeout=25).decode('utf8','replace').strip()
def load_provider():
    config=(project.parent/'backend/.env').read_text(encoding='utf-8-sig')
    item=re.search(r'''(?m)^\s*NEMOTRON_API_KEY\s*=\s*['"]?([A-Za-z0-9_-]+)''',config)
    if not item or len(item[1])<30:raise RuntimeError("NVIDIA key missing from project provider configuration.")
    return item[1].encode('ascii')
def receive(conn):
    def take(n):
        data=bytearray()
        while len(data)<n:
            part=conn.recv(n-len(data))
            if not part:raise EOFError("Android driver disconnected")
            data.extend(part)
        return bytes(data)
    n=struct.unpack('>I',take(4))[0]
    if n>25*1024**2:raise ValueError('Too much data')
    return take(n)
def live(bot):
    web=bot in ('search','deep')
    assert web or bot in ('storybook','scout','lead','artist','researcher','coder')
    if run('emu','avd','name').splitlines()[0].strip()!='OpenChatQA' or run('shell','getprop','ro.hardware')!='ranchu':
        raise RuntimeError("Dedicated test emulator required")
    assert run('shell','getprop','sys.boot_completed')=='1'
    installed=run('shell','pm','path','app.openchat.mobile').removeprefix('package:')
    assert re.fullmatch('/data/app/[-A-Za-z0-9_~=+./]+/base.apk',installed)
    digest=hashlib.sha256((project/'OpenChat-Standalone.apk').read_bytes()).hexdigest()
    assert run('shell','sha256sum',installed).split()[0]==digest
    assert run('shell','pm','clear','app.openchat.mobile')=='Success'
    out=project/('tests/results/1.3.0' if bot=='storybook' else 'tests/results/search-live' if web else 'tests/results/live')/bot
    out.mkdir(parents=True,exist_ok=True)
    pipe='openchatqa'+secrets.token_hex(16)
    port=int(run('forward','tcp:0','localabstract:'+pipe))
    app=subprocess.Popen([*adb,'shell','am','instrument','-w','-e','livePipe',pipe,'-e','bot',bot,'app.openchat.tests/app.openchat.mobile.Checks'],stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
    conn=None
    try:
        for _ in range(80):
            if app.poll() is not None:raise RuntimeError('Driver stopped during startup')
            try:
                conn=socket.create_connection(('127.0.0.1',port),2)
                if receive(conn).decode()=='OpenChatQA:'+bot+':'+pipe:break
            except (OSError,EOFError):pass
            if conn:conn.close()
            time.sleep(.35)
        else:raise RuntimeError("Driver was not ready")
        with conn:
            key=load_provider()
            conn.sendall(struct.pack('>I',len(key))+key)
            conn.settimeout(1140)
            while True:
                buf=receive(conn)
                if key in buf:raise ValueError('Unexpected credential data')
                result=json.loads(buf)
                if result.get('type')=='complete':break
                print(bot,result['name'][:120],flush=True)
            payload=receive(conn)
            if key in payload:raise ValueError("Unexpected credential in file")
            del key
            assert result['id']==bot
            result['release']=digest
            if payload:
                suffix=pathlib.Path(result['filename']).suffix.lower()
                if suffix not in ('.pdf','.pptx','.docx','.xlsx','.html'):raise ValueError("Unexpected file format")
                (out/(bot+suffix)).write_bytes(payload)
                result['sha256']=hashlib.sha256(payload).hexdigest()
            (out/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
            print(json.dumps({k:result.get(k) for k in ('id','model','files','filename','elapsedMs','usage','error')},ensure_ascii=True),flush=True)
            if web:
                if result.get('error') or not result.get('reply') or not result.get('sources') or payload:raise SystemExit(1)
            elif result.get('error') or result.get('files')!=1 or not payload:raise SystemExit(1)
    finally:
        run('forward','--remove','tcp:'+str(port))
        try:report=app.communicate(timeout=12)[0]
        except subprocess.TimeoutExpired:
            app.terminate();report=b''
        if b'Android live task finished' not in report:
            print('Driver status:',re.sub(r'(?i)nvapi-\S+','[removed]',report.decode('utf8','replace')[:300]))
        run('shell','pm','clear','app.openchat.mobile')
if __name__=='__main__':
    live(sys.argv[1])
