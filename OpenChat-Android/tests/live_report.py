"""Write a local release report after validating that each artifact came from this APK."""
import hashlib, json, pathlib, re
root=pathlib.Path(__file__).resolve().parents[1]
results=root/'tests/results/live'
apk=root/'OpenChat-Standalone.apk'
digest=hashlib.sha256(apk.read_bytes()).hexdigest()
names={'coder':'Vibe Coder','scout':'Opportunist','lead':'Head of all','artist':'Creative Head','researcher':'Patent Searcher'}
controls=(results/'controls.txt').read_bytes()
assert controls.count('PASS game controls'.encode('utf-16le'))==2 or controls.count(b'PASS game controls')==2
lines=['# Live Android verification','', 'The Android 15 emulator ran the installed OpenChat APK. Each bot received a fresh, nonprivate brief through its own chat. An isolated instrumentation package selected the bot and captured the app’s saved file and activity log. Chat and file generation used live NVIDIA Nemotron 3.5 Lightning responses. Patent research used the public Europe PMC index. The bot fixtures from the separate offline checks were disabled.','', 'APK SHA-256  ','`'+digest+'`','', '| Bot | Output | Model calls | Bot time | Trace |','|---|---|---:|---:|---|']
for bot,name in names.items():
 p=results/bot
 info=json.loads((p/'result.json').read_text('utf8'))
 file=p/(bot+pathlib.Path(info['filename']).suffix)
 assert not info.get('error') and info['files']==1 and info['release']==digest
 assert info['sha256']==hashlib.sha256(file.read_bytes()).hexdigest()
 lines.append(f"| {name} | [{info['filename']}]({bot}/{file.name}) | {info['usage']['requests']} | {info['elapsedMs']/1000:.1f} s | [Task and activity]({bot}/result.json) |")
lines.extend(['','Times include on-device generation and checks for each successful final run. Development retries also used provider calls. Model outputs and latency can vary.','', 'The browser test independently opened the returned HTML in offline Brave. It checked touch, the win condition, reset, replay and number keys at two sizes. See [controls](controls.txt) and [mobile preview](coder/game-390.png).','', 'The structured files were read back with openpyxl, pypdf, python-pptx and python-docx. See [results](verified.txt). These checks do not certify the completeness of patent coverage or every statement in a generated report. The general Brave Search API and Gemini were not part of this run.'])
(results/'README.md').write_text('\n'.join(lines)+'\n',encoding='utf8')
