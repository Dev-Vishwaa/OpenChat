"""Regression test for the recorded first-load mismatch in a generated HTML game."""
from pathlib import Path
from playwright.sync_api import sync_playwright
root=Path(__file__).resolve().parents[1]
failed=(root/'.build/replay-regression.html').read_text('utf8')
gate=(root/'assets/review.js').read_text('utf8')
logic=(root/'assets/constraints.js').read_text('utf8')
with sync_playwright() as pw:
    browser=pw.chromium.launch(executable_path=r'C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe',headless=True,args=['--disable-background-networking','--disable-sync','--no-first-run'])
    def inspect(html,nested=False):
        p=browser.new_page(offline=True,viewport={'width':390,'height':844},color_scheme='dark',service_workers='block')
        p.route('**/*',lambda route:route.abort())
        p.set_content(html)
        p.evaluate('window.__qaAdjacent=true;window.__qaKeys=true;window.__qaCorners=true;window.__qaNoScroll=true')
        if nested:
            p.evaluate("""() => {
               for(const tile of document.querySelectorAll('[aria-pressed]')){
                 let icon=document.createElement('span');
                 icon.className='tile';
                 icon.hidden=true;
                 tile.appendChild(icon)
               }
            }""")
        p.evaluate(gate)
        result=p.evaluate('window.__ocResult')
        print(result)
        p.close()
        return result
    first=inspect(failed)
    reason=' '.join(first['faults'])
    assert 'out of sync' in reason
    work=browser.new_page(offline=True)
    corrected=work.evaluate('args=>{const [html,message]=args;'+logic+'\nreturn repairGameStartup(html,message)}',[failed,reason])
    last=inspect(corrected)
    assert not last['faults'] and last['actions']>=6
    # Extra, malformed metadata must neither block working gameplay nor hide a real failure.
    extra='<script type="application/json" id="openchat-checks">{"plan":["tap"]}</script>'
    assert not inspect(extra+corrected,nested=True)['faults']
    assert any('out of sync' in e for e in inspect(extra+failed)['faults'])
    clipped=(root/'.build/label-regression.html').read_text('utf8')
    why=' '.join(inspect(clipped)['faults'])
    assert 'Reset label is wider' in why
    fixed=work.evaluate('args=>{const [html,message]=args;'+logic+'\nreturn repairGameStartup(html,message)}',[clipped,why])
    assert not inspect(fixed)['faults']
    print('PASS button padding and label bounds, original game repaired')
    browser.close()
    print('PASS first-move regression, local reset fix and replay')
