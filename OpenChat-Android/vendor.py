"""Fetch public libraries for use without runtime CDN requests."""
import urllib.request,tarfile,hashlib,json,base64,io,re,pathlib,subprocess
root=pathlib.Path('assets/vendor')
def read(url):
 return subprocess.check_output(['curl.exe','-fsSL','--max-time','160','--retry','2',url])
for package,version,directory,keep in [
 ("jszip","3.10.1","zip",r"dist/jszip.min.js"),
 ("jspdf","3.0.3","pdf",r"dist/jspdf.umd.min.js"),
 ("pdfjs-dist","4.10.38","reader",r"legacy/build/pdf(?:\.worker)?\.min\.mjs"),
 ("lucide","0.468.0","icons",r"dist/umd/lucide.min.js"),
 ("pyodide","0.27.7","python",r"(?:pyodide\.js|pyodide\.asm\.js|pyodide\.asm\.wasm|pyodide-lock\.json|python_stdlib\.zip)")]:
 if (root/directory/'version.txt').exists():continue
 meta=json.loads(read('https://registry.npmjs.org/'+package+'/'+version))
 dist=meta['dist']
 assert dist['tarball'].startswith('https://registry.npmjs.org/')
 data=read(dist['tarball'])
 assert dist['integrity']=='sha512-'+base64.b64encode(hashlib.sha512(data).digest()).decode()
 files={}
 with tarfile.open(fileobj=io.BytesIO(data),mode="r:gz") as t:
  for m in t:
   path=m.name.removeprefix('package/')
   if not m.isfile() or not (re.fullmatch(keep,path) or re.fullmatch(r"(?i)(license|notice|copyright)(?:\.\w+)?",path)):continue
   files[path.split('/')[-1]]=t.extractfile(m).read()
 print(directory,len(files),list(files),flush=True)
 assert files
 for name,content in files.items():
  out=root/directory/name
  out.parent.mkdir(parents=True,exist_ok=True)
  out.write_bytes(content)
 (root/directory/'version.txt').write_text(package+' '+version+'\n'+dist['integrity']+'\n','ascii')
url="https://repo.maven.apache.org/maven2/org/jsoup/jsoup/1.18.3/jsoup-1.18.3.jar"
data=read(url)
assert hashlib.sha1(data).hexdigest()==read(url+'.sha1').decode().strip()
pathlib.Path('.tools/jsoup.jar').write_bytes(data)
print('jsoup',len(data))
