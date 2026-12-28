"""Copy only the PC interface assets and SDK tools used in the independent APK."""
from pathlib import Path
import ast, hashlib, json, shutil, zipfile
base=Path(__file__).resolve().parent
parent=base.parent
for arch,sha,target in [
 ('build-tools_r36_windows.zip','f16ccffd34de8790dede813a6c7d8e2c11a27b50','build-tools'),
 ('platform-36_r02.zip','2c1a80dd4d9f7d0e6dd336ec603d9b5c55a6f576','platform'),
 ('platform-tools_r37.0.3-win.zip','7fea85bc18d0480bc81d3603952d666f49496e5a','sdk')]:
 src=parent/'android/.tools'/arch
 assert hashlib.sha1(src.read_bytes()).hexdigest()==sha
 with zipfile.ZipFile(src) as z:
  for name in z.namelist():
   if target!='platform' or name.endswith('/android.jar'): z.extract(name,base/'.tools'/target)
for name in ['assets','assets/mascots','assets/vendor','src','res/drawable','res/xml','tests/results','.build']:
 (base/name).mkdir(exist_ok=True, parents=True)
for path in (parent/'frontend/mascots').iterdir():
 if path.name.endswith(('-60.png','-still.png','.css')):shutil.copyfile(path,base/'assets/mascots'/path.name)
shutil.copyfile(parent/'frontend/logo.jpg',base/'assets/logo.jpg')
shutil.copyfile(parent/'android/res/drawable/orbit.xml',base/'res/drawable/orbit.xml')
shutil.copytree(parent/'frontend/vendor',base/'assets/vendor',dirs_exist_ok=True)
themes={}
for node in ast.walk(ast.parse((parent/'backend/visual_themes.py').read_text(encoding='utf8'))):
 if isinstance(node,ast.Dict):
  for key,value in zip(node.keys,node.values):
   if isinstance(value,ast.Call) and getattr(value.func,'id','')=='Direction':
    themes[ast.literal_eval(key)]=dict(zip(['ink','accent','paper','highlight','heading','body','cues','art','brief'],[ast.literal_eval(x) for x in value.args]))
print('Local themes',list(themes))
(base/'assets/themes.js').write_text('window.THEMES='+json.dumps(themes)+';\n',encoding='utf8')
