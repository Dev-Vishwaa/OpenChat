"""Exercise the single HTML file received from the phone in offline Brave."""
from playwright.sync_api import sync_playwright
from pathlib import Path
import re
root=Path(__file__).resolve().parents[1]
folder=root/'tests/results/live/coder'
app=(folder/'coder.html').read_text('utf8').strip()
assert app.lower().startswith('<!doctype html>') and app.lower().endswith('</html>')
errors=[]
with sync_playwright() as p:
    b=p.chromium.launch(executable_path=r'C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe',headless=True,args=['--disable-background-networking','--disable-sync','--no-first-run'])
    for width,height in [(390,844),(1024,844)]:
        page=b.new_page(viewport={'width':width,'height':height},has_touch=True,color_scheme='dark',offline=True,service_workers='block')
        page.on('pageerror',lambda e:errors.append(str(e)))
        page.route('**/*',lambda r:r.abort())
        page.set_default_timeout(2500)
        page.set_content(app)
        page.wait_for_timeout(450)
        page.screenshot(path=folder/f'game-{width}.png')
        print('screen',width,page.locator('body').inner_text()[:180])
        print('document size',page.evaluate('[document.documentElement.scrollWidth,document.documentElement.scrollHeight]'))
        tiles=page.locator('[aria-pressed]')
        if tiles.count()!=9:tiles=page.locator('[role=gridcell]')
        assert tiles.count()==9
        def state():
            return tiles.evaluate_all("items=>items.map(t=>(t.getAttribute('aria-pressed')==='true'||t.classList.contains('lit')||t.classList.contains('on'))?1:0)")
        initial=[1,0,1,0,0,0,1,0,1]
        assert page.evaluate('document.documentElement.scrollWidth<=innerWidth+2 && document.documentElement.scrollHeight<=innerHeight+2')
        assert state()==initial,state()
        def restart():
            for text in [r'play again|restart|new game|try again',r'reset']:
                candidates=page.get_by_role('button',name=re.compile(text,re.I))
                for i in range(candidates.count()):
                    x=candidates.nth(i)
                    if x.is_visible():
                        try:x.click(timeout=750);page.wait_for_timeout(250)
                        except Exception:continue
                        if state()==initial:return
            raise AssertionError('Reset did not restore corners')
        tiles.nth(0).tap()
        page.wait_for_timeout(330)
        assert state()==[0,1,1,1,0,0,1,0,1],state()
        restart()
        tiles.nth(4).click()
        page.wait_for_timeout(650)
        print('win',page.locator('body').inner_text()[-160:])
        assert state()==[1]*9
        assert re.search('win|won|lit|congrat|solved|victory|success|complete',page.locator('body').inner_text(),re.I)
        page.screenshot(path=folder/f'win-{width}.png')
        restart()
        for i in range(9):
            page.keyboard.press(str(i+1));page.wait_for_timeout(240)
            want=[v^int(abs(i//3-j//3)+abs(i%3-j%3)<=1) for j,v in enumerate(initial)]
            assert state()==want,(i+1,state(),want)
            restart()
        print('PASS game controls, win state, 9 keyboard moves and replay',width)
        page.close()
    assert not errors,errors
    b.close()
