"""Render an in-memory web bundle in a disposable, offline Brave profile.

The CLI takes JSON on stdin. Its output is limited to structured diagnostics.
Never open the source on disk, or let a page choose a filesystem path.
"""
import hashlib
import io
import json
import mimetypes
import os
import re
import shutil
from html.parser import HTMLParser
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote, urlsplit

ORIGIN = "https://openchat.invalid"
POLICY = ("sandbox allow-scripts allow-same-origin; default-src 'none'; "
          "script-src 'self' 'unsafe-inline' blob:; style-src 'self' 'unsafe-inline'; "
          "img-src 'self' data: blob:; font-src 'self' data:; media-src 'self' data: blob:; "
          "connect-src 'self'; form-action 'none'; base-uri 'none'; frame-src 'none'; object-src 'none'")
LIMIT = 8 * 1024 * 1024
GUIDE = (
    "For a standalone web app, deliver complete self-contained HTML, with responsive desktop and "
    "phone layouts and functional controls. Include a short, real interaction test inside the HTML "
    "as <script type=\"application/json\" id=\"openchat-checks\"> with a JSON ARRAY then </script>. "
    "The array must have separate objects for an action and its expected result. "
    "Example only: [{\"click\":\"buttonId\"},{\"expect\":\"displayId\",\"text\":\"changed text\"}]. "
    "Replace every example ID and text with values from your HTML. For a keyboard action use {\"key\":\"ArrowRight\"}. "
    "Use actual element IDs without #. Up to 8 steps. Also supported: {\"fill\":\"id\",\"value\":\"text\"}. "
    "Use only steps appropriate to this specific app. Assert an actual visible outcome of the action. "
    "For games this test is required. Play a move, verify its effect, and test reset or advancing "
    "when possible. Avoid full-screen overlays over controls. Count each user action just once. "
    "Use one source of truth for game state. Update counters and disabled controls after every move, "
    "cancel pending timers on reset, and verify turn changes and end conditions. Use Array.from() "
    "before map/filter on querySelectorAll. Quote CSS var() strings in JS. "
    "Brave checks the delivered page locally before release. If validation fails, correct the source "
    "and retry, preserving requested features. Fix the reported line in the same file. Do not keep listing "
    "files or repeat an unchanged attachment. Stop after one successful attachment."
)

# Geometry and contrast diagnostics use fixed identifiers, not page text or instructions.
LAYOUT = r"""() => {
 const errors = [], w = document.documentElement.clientWidth;
 if (document.documentElement.scrollWidth > w + 3) errors.push('horizontal overflow');
 const seen = [];
 const style = el => getComputedStyle(el);
 const rgb = v => v.match(/^rgb\((\d+), (\d+), (\d+)\)$/)?.slice(1).map(Number);
 function lum(c) {
   const [r,g,b] = c.map(x => x/255 <= .04045 ? x/3294.6 : ((x/255+.055)/1.055)**2.4);
   return .2126*r + .7152*g + .0722*b;
 }
 for(const el of Array.from(document.querySelectorAll('button,input:not([type=hidden]),select,textarea,[role=button],h1,h2,p,label')).slice(0,150)) {
   const r=el.getBoundingClientRect(), s=style(el), tag=el.localName;
   if (!r.width || !r.height || s.visibility!=='visible' || s.opacity==='0') continue;
   if (!/^h[12]$|^p$|^label$/.test(tag)) {
     if (r.left < -3 || r.right > w+3) {
       const name = el.id ? '#'+el.id : el.classList[0] ? '.'+el.classList[0] : '';
       const label = /^[.#][a-zA-Z][a-zA-Z0-9_-]{0,30}$/.test(name) ? name : '';
       errors.push(tag+' outside viewport'+(label ? ' ('+label+')' : '')+'. Use a wrapping grid or fit the controls to the available width.');
     }
     if (el.scrollWidth > el.clientWidth+4 && s.overflowX==='hidden' && s.textOverflow!=='ellipsis') errors.push('clipped '+tag);
     if (r.top>=0 && r.bottom<=innerHeight && !el.disabled && s.pointerEvents!=='none') {
       const hit=document.elementFromPoint(r.x+r.width/2,r.y+r.height/2);
       if (hit && !el.contains(hit) && !hit.contains(el) && !hit.closest('dialog,[aria-modal=true],label') &&
           !el.closest('[inert],[aria-hidden=true]')) seen.push(tag);
     }
   }
   if (!el.textContent.trim() || el.disabled || s.textShadow!=='none') continue;
   const fg=rgb(s.color);
   for(let p=el;fg && p;p=p.parentElement) {
     const b=style(p);
     if (b.backgroundImage!=='none') break;
     const bg=rgb(b.backgroundColor);
     if(bg){
       const a=lum(fg)+.05, z=lum(bg)+.05;
       if(Math.max(a/z,z/a)<2.5) errors.push('low text contrast on '+tag);
       break;
     }
     if (b.backgroundColor!=='rgba(0, 0, 0, 0)') break;
   }
 }
 if(seen.length) errors.push('possible overlay on '+seen.length+' controls');
 if([...document.images].some(e=>e.currentSrc && e.complete && !e.naturalWidth && e.loading!=='lazy')) errors.push('missing image');
 return [...new Set(errors)].slice(0,6);
}"""


class _InlineScripts(HTMLParser):
    """Keep source positions without re-serializing the document or executing scripts."""
    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.active = False
        self.scripts = []

    def handle_starttag(self, tag, attrs):
        if tag == "script":
            attrs = dict(attrs)
            kind = (attrs.get("type") or "").strip().lower()
            self.active = "src" not in attrs and kind in ("", "text/javascript", "application/javascript", "module")
            self.module = kind == "module"

    def handle_endtag(self, tag):
        if tag == "script":
            self.active = False

    def handle_data(self, data):
        if self.active and data.strip():
            self.scripts.append((*self.getpos(), data, self.module))


def prepare_inline(html):
    """Parse only. Quote bare CSS values in DOM style assignments at parser-confirmed errors.

    The review worker returns only byte positions of inserted quotes, never source.
    All changes are rechecked and the exact delivered bytes must pass Brave.
    """
    node = shutil.which("node")
    if not node:
        return html, []
    parser = _InlineScripts()
    parser.feed(html)
    parser.close()
    starts = [0] + [m.end() for m in re.finditer("\n", html)]
    quotes = []
    for row, col, original, module in parser.scripts[:8]:
        start = starts[row-1] + col
        code = original
        local = []
        while True:
            try:
                result = subprocess.run([node, "--check", "--input-type="+("module" if module else "commonjs"), "-"],
                    input=code.encode(), stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                    env={k:v for k,v in os.environ.items() if k.upper() in ("PATH","SYSTEMROOT","WINDIR")},
                    timeout=4, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            except (OSError, subprocess.TimeoutExpired):
                return html, []
            if not result.returncode:
                break
            error = result.stderr.decode("utf8", "replace").replace("\r\n", "\n")
            match = re.match(r"\[stdin\]:(\d+)\n([^\n]*)\n([ \t]*)\^", error)
            if not match:
                raise ValueError(f"Invalid inline JavaScript starting at HTML line {row}. Check closing braces and strings.")
            line = int(match[1])
            lines = code.split("\n")
            index = len(match[3])
            prefix = match[2][:index]
            css = re.match(r"var\(--[a-zA-Z_][\w-]{0,80}\)", match[2][index:])
            if (css and len(local)+len(quotes)<16 and line <= len(lines)
                    and lines[line-1].rstrip("\r") == match[2]
                    and re.search(r"\.style\.\w+\s*=(?!=)[^;{}]*$", prefix)
                    and "SyntaxError: Unexpected token 'var'" in error):
                pos = sum(len(x)+1 for x in lines[:line-1]) + index
                # V8 reports errors left to right. Never map a second edit across a prior one.
                at = start + pos - len(local)
                if (not local or at > local[-1]) and html.startswith(css[0], at):
                    local.extend((at, at+len(css[0])))
                    code = code[:pos] + "'" + css[0] + "'" + code[pos+len(css[0]):]
                    continue
            hint = "Check the previous expression, quotes, brackets and commas."
            if css:
                hint = "Use a string like 'var(--color)' in DOM styles. Use getComputedStyle for canvas."
            elif "SyntaxError: Unexpected end" in error:
                hint = "Complete the script and close all open strings and brackets."
            elif "has already been declared" in error:
                hint = "Remove duplicate declarations in this scope."
            elif "Unexpected token" in error:
                hint = "Unexpected token. " + hint
            raise ValueError(f"Invalid inline JavaScript at HTML line {row+line-1}, column "
                             f"{index+1+(col if line==1 else 0)} (script line {line}). {hint}")
        quotes.extend(local)
    if not quotes:
        return html, []
    data = html.encode()
    offsets = [len(html[:q].encode()) for q in quotes]
    for offset in reversed(offsets):
        data = data[:offset] + b"'" + data[offset:]
    return data.decode(), offsets


def script_problem(error, entry):
    # A page can throw arbitrary text. Only expose known categories and numeric positions.
    name = error.name if error.name in ("ReferenceError", "TypeError", "SyntaxError", "RangeError") else "script error"
    where = re.search(re.escape(ORIGIN+"/"+entry)+r":(\d{1,7}):(\d{1,7})", error.stack or "")
    detail = f" at HTML line {where[1]}, column {where[2]}" if where else " during page load or interaction"
    method = re.search(r"\.(map|filter|reduce|find|some|every|slice|sort) is not a function", error.message)
    if name == "TypeError" and method:
        detail += f". Use an array for .{method[1]}(). Convert querySelectorAll results with Array.from() first."
    elif name == "TypeError" and "null" in error.message:
        detail += ". Verify element IDs and run initialization after the DOM is ready."
    elif name == "ReferenceError":
        missing = re.fullmatch(r"([a-zA-Z_$][\w$]{0,35}) is not defined", error.message)
        if missing:
            detail += f". {missing[1]} is undefined. Bind listeners in the same scope as the function instead of using inline onclick."
        else:
            detail += ". Check missing declarations, scope and handler names."
    return name + detail


def review(files, entry="index.html", brief=""):
    """Parent-side boundary for the main OpenChat generation tool."""
    from side_browser import brave_binary
    exe = brave_binary()
    if not exe:
        raise ValueError("Brave is unavailable. The app has not been released.")
    env = {k: v for k, v in os.environ.items() if k.upper() in (
        "PATH", "WINDIR", "SYSTEMROOT", "COMSPEC", "TMP", "TEMP", "TMPDIR", "HOME", "USERPROFILE")}
    packet = json.dumps({"files": files, "entry": entry, "brief": brief,
                         "game": bool(brief)}, ensure_ascii=False).encode()
    if len(packet) > LIMIT:
        raise ValueError("Web bundle exceeds the 8 MB browser review limit.")
    try:
        proc = subprocess.run([sys.executable, "-I", "-B", str(Path(__file__).resolve()), exe],
                              input=packet, capture_output=True, timeout=38, env=env,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        report = json.loads(proc.stdout)
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        raise ValueError("Brave review could not finish. Check for a page that freezes on load.") from exc
    if not report.get("passed"):
        raise ValueError("Brave review failed. " + "; ".join(report["issues"]) +
                         ". Fix the source and submit the complete corrected app again.")
    return report


def interact(page):
    """Use a small, non-executable test format. Never evaluate generated test code."""
    import re
    tests = page.locator('script#openchat-checks[type="application/json"]')
    if not tests.count():
        # Older generated files may not carry a test. Exercise a real primary action.
        control = page.locator("button:visible:enabled, [role=button]:visible").first
        if not control.count():
            if page.locator("canvas:visible").count():
                page.keyboard.press("ArrowRight")
                page.wait_for_timeout(250)
                return 1
            return 0
        control.hover(timeout=1500)
        page.wait_for_timeout(160)
        before = page.screenshot(timeout=2000)
        control.click(timeout=1500)
        page.wait_for_timeout(350)
        if before == page.screenshot(timeout=2000):
            raise ValueError("primary button produced no visible change; add a working action and outcome check")
        return 1
    try:
        steps = json.loads(tests.first.text_content() or "")
    except ValueError:
        raise ValueError("invalid JSON in openchat-checks") from None
    if not isinstance(steps, list) or not 2 <= len(steps) <= 8:
        raise ValueError('Use a JSON array of 2 to 8 separate steps: [{"click":"ID"},{"expect":"ID","text":"VALUE"}]. Use your actual IDs.')

    def counters():
        # Only report small game counters. Never echo arbitrary page text or HTML.
        return page.evaluate(r"""() => {
            const results = {};
            for (const el of Array.from(document.querySelectorAll('[id]')).slice(0,250)) {
                if (!/^(?:moves?|score|turns?|level|steps?|count|remaining|total)(?:[-_]?(?:counter|count|value|display|number))?$/i.test(el.id)
                    || !el.getClientRects().length || getComputedStyle(el).visibility !== 'visible') continue;
                const value = el.innerText?.trim();
                if (/^(?:(?:moves?|score|turns?|level|steps?)\s*:?\s*)?\d{1,6}$/i.test(value)) results[el.id]=value;
            }
            return results;
        }""")

    def outcome_error(message):
        for name, value in counters().items():
            if name in before_action and value != before_action[name]:
                return ValueError(f"{message}. Changed #{name} to {value}. Check the actual result after one action.")
        return ValueError(message)

    # Help the writer correct an invalid plan in one repair, even when
    # an early action would otherwise hide the later assertion errors.
    for step in steps:
        if isinstance(step, dict) and "expect" in step and re.match(
                r"^(?:should (?:show|be|display|read)|expect(?:ed)? (?:value|result)|must (?:show|be))\b",
                str(step.get("text", "")).strip(), re.I):
            raise ValueError("Use literal screen text in expect, not a description. Play one move and assert the exact number or label it produces.")
    before_action = {}
    observed = None
    actions = 0
    checked = False
    initial = {}
    last_action = None
    pressed_before = None
    for step in steps:
        target = step.get("expect") if isinstance(step, dict) else None
        if isinstance(target,str) and re.fullmatch(r"[A-Za-z0-9_-]{1,80}",target):
            el = page.locator(f'[id="{target}"]')
            if el.count() == 1 and el.is_visible():
                initial[target] = el.inner_text(timeout=1200)
    changed = False
    for index, step in enumerate(steps, 1):
        if not isinstance(step, dict) or len(set(step) & {"fill", "click", "expect", "key"}) != 1:
            raise ValueError(f"Use one action per step ({index}). Follow it with a separate expect step with keys expect and text.")
        if "expect" not in step:
            before_action = counters()
        if "key" in step:
            key = step["key"]
            if not isinstance(key, str) or not re.fullmatch(r"Arrow(?:Left|Up|Down|Right)|Space|Enter|Escape|Tab|[a-zA-Z0-9]", key):
                raise ValueError(f"unsupported key at step {index}")
            page.keyboard.press(key)
        else:
            target = step.get("click", step.get("fill", step.get("expect")))
            if not isinstance(target, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", target):
                raise ValueError(f"use bare element ID at step {index}")
            el = page.locator(f'[id="{target}"]')
            from playwright.sync_api import TimeoutError as BrowserTimeout
            try:
                el.wait_for(state="visible", timeout=1500)
            except BrowserTimeout:
                hint = ""
                if not el.count():
                    if page.locator(f'[class~="{target}"]').count():
                        hint = f". .{target} is a class. Give each control a unique id and use the first playable ID."
                    else:
                        hint = ". Use a real id from the HTML."
                raise outcome_error(f"Step {index} needs visible #{target}"+hint) from None
            if "click" in step:
                last_action = target
                pressed_before = el.get_attribute("aria-pressed")
                if page.evaluate("navigator.maxTouchPoints > 0"):
                    el.tap(timeout=1500)
                else:
                    el.click(timeout=1500)
            elif "fill" in step:
                el.fill(str(step.get("value", ""))[:250], timeout=1500)
            else:
                value = step.get("text")
                if not isinstance(value, str) or not value.strip() or len(value)>180:
                    raise ValueError(f"invalid expected text at step {index}")
                from playwright.sync_api import expect, Error as BrowserError
                # Icon-only toggle buttons express their state via aria-pressed.
                # Assert the requested value, never infer a pass from a click alone.
                flag = str(value).strip().lower()
                if (target == last_action and pressed_before in ("true","false") and
                        flag in ("true","false","on","off","bright","dark","lit","unlit","active","inactive")
                        and not el.inner_text().strip()):
                    desired = "true" if flag in ("true","on","bright","lit","active") else "false"
                    actual = el.get_attribute("aria-pressed")
                    if actual != desired or actual == pressed_before:
                        observed_state = actual if actual in ("true","false") else "missing"
                        raise ValueError(f"Toggle #{target} changed from {pressed_before} to {observed_state}. "
                                         "Use the correct starting state and intended move. Check a changed counter and reset.")
                    changed = checked = True
                    continue
                try:
                    expect(el).to_contain_text(value, use_inner_text=True, timeout=1500)
                except (AssertionError, BrowserError):
                    if not el.inner_text().strip():
                        raise outcome_error(f"#{target} has no text. Assert a visible counter after a real move.") from None
                    raise outcome_error(f"expected visible outcome missing at step {index} on #{target}") from None
                changed |= initial.get(target) != el.inner_text(timeout=1200)
                if not changed and observed is None:
                    observed = outcome_error("Your assertion checked unchanged text")
                checked = True
                continue
        actions += 1
        checked = False
        page.wait_for_timeout(220)
    if not checked or not actions or not changed:
        if observed is not None and not changed:
            raise observed
        raise ValueError("exercise the main interaction then assert a visible result that changed")
    return actions


def scoring_rules(brief):
    """Recognize only short one-point games with an explicit goal and repeatable click."""
    text = str(brief or "")[:4096].lower()
    target = re.search(r"\b(?:at|reach(?:ing)?|first to|score|after|get(?:ting)?|collect(?:ing)?)\s+([1-9]|10)\s+points?\b", text)
    if not target or not re.search(r"\b(?:click|tap|press)\w*\b", text):
        return None
    if not re.search(r"(?:\b(?:one|1) point\b|\+1\b)", text) or not re.search(r"\bwin\w*\b", text):
        return None
    if re.search(r"\b(?:opponent|enemies|multiplayer|turns|lose|miss|timer|penalty|levels|randomly|combo|avoid)\b", text):
        return None
    return (int(target[1]), bool(re.search(r"\b(?:move|jump|hop|shift)\w*\b.{0,68}\bcorners?\b", text, re.S)),
            "you win" in text, bool(re.search(r"\b(reset|restart)\b", text)))


def check_scoring_goal(page, rules):
    """Play independently of the model's choice of where to stop checking."""
    from playwright.sync_api import expect
    goal, corners, literal_win, needs_reset = rules
    page.reload(wait_until="load", timeout=4500)
    steps = json.loads(page.locator('script#openchat-checks').text_content())
    target = next((s.get("click") for s in steps if s.get("click")), None)
    counter = next((s.get("expect") for s in steps if s.get("expect") and
                    re.search(r"\b1\b", str(s.get("text", "")))), "score")
    if not target or not all(re.fullmatch(r"[A-Za-z0-9_-]{1,80}", key) for key in [target, counter]):
        raise ValueError("Start the check with a click on the scoring button, then expect score 1.")
    button = page.locator(f'[id="{target}"]')
    score = page.locator(f'[id="{counter}"]')
    touch = page.evaluate("navigator.maxTouchPoints > 0")

    def points(n):
        try:
            expect(score).to_have_text(re.compile(r"^\D*" + str(n) + r"(?!\d)", re.S),
                                       use_inner_text=True, timeout=800)
        except AssertionError:
            raise ValueError(f"Expected {n} points in #{counter}. Update the score exactly once per click or Enter.") from None

    def center():
        rect = button.bounding_box(timeout=800)
        if not rect:
            raise ValueError("The moving target disappeared before the goal.")
        return rect["x"] + rect["width"]/2, rect["y"] + rect["height"]/2

    def activate(el):
        if touch:
            el.tap(timeout=1250)
        else:
            el.click(timeout=1250)
        page.wait_for_timeout(180)

    def distance(a, b):
        return max(abs(a[i] - b[i]) for i in (0, 1))

    points(0)
    positions = [center()] if corners else []
    for n in range(1, goal+1):
        if not button.is_visible() or not button.is_enabled():
            raise ValueError(f"Keep the scoring button enabled until {goal} points.")
        if n == 2 and not touch and button.evaluate("e=>e.tagName==='BUTTON'"):
            button.press("Enter", timeout=1200)
            page.wait_for_timeout(180)
        else:
            activate(button)
        points(n)
        if corners and n < goal:
            here = center()
            if distance(positions[-1], here) < 16 or (n < 4 and any(distance(p, here) < 16 for p in positions)):
                raise ValueError("Target did not move to a new corner. Position it absolute in a relative square and advance before drawing.")
            if n == 4:
                if distance(positions[0], here) > 8:
                    raise ValueError("Four moves must return the target to its starting corner.")
                xs, ys = zip(*positions)
                if min(max(xs)-min(xs), max(ys)-min(ys)) < 16 or any(
                    min(abs(x-min(xs)), abs(x-max(xs))) > 8 or min(abs(y-min(ys)), abs(y-max(ys))) > 8
                    for x,y in positions
                ):
                    raise ValueError("Use all four corners of the board.")
            positions.append(here)
    if literal_win and not re.search(r"\byou\s+win\b", page.locator("body").inner_text(), re.I):
        raise ValueError(f"Display the requested You win message at {goal} points.")
    actions = goal
    if button.is_visible() and button.is_enabled():
        activate(button)
        actions += 1
        points(goal)
    if needs_reset:
        reset = page.get_by_role("button", name=re.compile(r"reset|restart|play again", re.I)).first
        if not reset.is_visible():
            reset = page.locator('button[id*="reset" i],button[id*="restart" i]').first
        if not reset.is_visible():
            raise ValueError("Give the reset button an accessible Reset label and show it after winning.")
        activate(reset)
        actions += 1
        points(0)
        if not button.is_visible() or not button.is_enabled() or (corners and distance(center(), positions[0]) > 8):
            raise ValueError("Reset must restore the initial target position and enable scoring.")
        if literal_win and re.search(r"\byou\s+win\b", page.locator("body").inner_text(), re.I):
            raise ValueError("Clear the win message on reset.")
    return actions


def check_toggle_board(page):
    """Exercise small independent two-state boards once the declared plan has passed."""
    buttons = page.locator("button[aria-pressed]")
    reset = page.locator('button[id="reset" i],button[id="restart" i],button[id="resetBtn" i]')
    if reset.count() != 1 or not 2 <= buttons.count() <= 12 or not reset.is_visible() or not reset.is_enabled():
        return 0
    def states():
        return buttons.evaluate_all("els=>els.map(el=>el.getAttribute('aria-pressed'))")
    def activate(control):
        if page.evaluate("navigator.maxTouchPoints > 0"):
            control.tap(timeout=1200)
        else:
            control.click(timeout=1200)
        page.wait_for_timeout(160)
    activate(reset)
    initial = states()
    if any(v not in ("true", "false") for v in initial) or not buttons.first.is_enabled():
        return 1
    activate(buttons.first)
    if states() == initial:
        raise ValueError("Pressed state did not change after activating the first toggle.")
    activate(reset)
    if states() != initial:
        raise ValueError("Reset did not restore the initial toggle states.")
    return 3


def inspect_bundle(bundle, executable):
    """Retry unchanged bytes once on a transient browser timeout, within the parent deadline."""
    import time
    started = time.monotonic()
    report = _inspect_once(bundle, executable)
    if (report["issues"] and all("timed out during" in s for s in report["issues"])
            and time.monotonic() - started < 15):
        report = _inspect_once(bundle, executable)
        report["retried"] = True
    return report


def _inspect_once(bundle, executable):
    from playwright.sync_api import sync_playwright, Error as BrowserError, TimeoutError as BrowserTimeout
    from PIL import Image
    files, entry = bundle["files"], bundle["entry"]
    if entry not in files or not entry.lower().endswith((".htm", ".html")):
        raise ValueError("missing HTML entry point")
    issues, views = [], []
    rules = scoring_rules(bundle.get("brief")) if bundle.get("game") else None
    if bundle.get("game") and re.search(r"""@import\s+(?:url\()?\s*["']?https?://""", files[entry], re.I):
        return {"passed": False, "issues": ["Remove external CSS imports. Use system fonts and inline styles."], "views": []}
    with sync_playwright() as engine:
        browser = engine.chromium.launch(
            executable_path=executable, headless=True, chromium_sandbox=True, timeout=9000,
            args=["--disable-background-networking", "--disable-extensions",
                  "--disable-sync", "--disable-component-update", "--no-first-run",
                  "--host-resolver-rules=MAP * ~NOTFOUND",
                  "--force-webrtc-ip-handling-policy=disable_non_proxied_udp"])
        try:
            for width, height in ((1366, 768), (390, 844)):
                context = browser.new_context(viewport={"width": width, "height": height},
                    has_touch=width < 500, is_mobile=width < 500, offline=True,
                    service_workers="block", accept_downloads=False, permissions=[])
                problems = []
                def serve(route):
                    u = urlsplit(route.request.url)
                    path = unquote(u.path.lstrip("/"))
                    if u.scheme != "https" or u.netloc != "openchat.invalid" or path not in files:
                        problems.append("external or missing resource")
                        return route.abort()
                    mime = "text/html" if path == entry else mimetypes.guess_type(path)[0] or "text/plain"
                    route.fulfill(body=files[path].encode(), content_type=mime+"; charset=utf-8",
                                  headers={"Content-Security-Policy": POLICY, "X-Content-Type-Options": "nosniff"})
                context.route("**/*", serve)
                context.route_web_socket("**/*", lambda ws: ws.close())
                page = context.new_page()
                page.set_default_timeout(2200)
                page.on("popup", lambda popup: popup.close())
                page.on("pageerror", lambda e: problems.append(script_problem(e, entry)))
                stage = "page load"
                try:
                    page.goto(ORIGIN+"/"+entry, wait_until="load", timeout=4500)
                    page.wait_for_timeout(350)
                    if bundle.get("game"):
                        if page.evaluate("""() => {
                            const ids = [...document.querySelectorAll('body [id]')].map(el=>el.id).filter(Boolean);
                            return new Set(ids).size !== ids.length;
                        }"""):
                            problems.append("duplicate element IDs. Render only one copy of the board and controls.")
                        if page.locator('script#openchat-checks[type="application/json"]').count() != 1:
                            problems.append("place one openchat-checks JSON script in the HTML, not in a JS comment")
                    if width < 500 and not page.locator('meta[name="viewport" i]').count():
                        problems.append("missing mobile viewport meta tag")
                    elif page.evaluate("innerWidth") > width + 5:
                        problems.append("horizontal overflow")
                    stage = "screen capture"
                    pixels = Image.open(io.BytesIO(page.screenshot(timeout=3600))).convert("L")
                    low, high = pixels.getextrema()
                    if high-low < 18:
                        hidden = page.evaluate("""() => {
                            const el = [...document.querySelectorAll('body > *')].find(e =>
                                e.querySelector('button,canvas,input') && getComputedStyle(e).display === 'none');
                            return el ? (/^[a-zA-Z][\\w-]{0,50}$/.test(el.id) ? '#' + el.id : 'main container') : '';
                        }""")
                        problems.append("blank or unreadable initial screen" + (
                            f". {hidden} has display:none. Check CSS selector specificity and initial visibility."
                            if hidden else ""))
                    stage = "initial layout check"
                    warnings = page.evaluate(LAYOUT)
                    try:
                        stage = "interaction plan"
                        count = interact(page)
                        if bundle.get("game") and count:
                            stage = "toggle and reset check"
                            count += check_toggle_board(page)
                            if rules:
                                stage = "scoring, victory and reset"
                                count += check_scoring_goal(page, rules)
                        page.wait_for_timeout(120)
                        if count:
                            stage = "final layout check"
                            warnings.extend(page.evaluate(LAYOUT))
                    finally:
                        # Preserve initial layout findings when a later interaction fails.
                        # Overlays such as a start screen are legitimate. Keep them as notes.
                        for item in warnings:
                            if isinstance(item, str) and not item.startswith("possible overlay"):
                                problems.append(item[:145])
                    views.append({"width": width, "height": height, "actions": count,
                                  "test": "interaction plan" if page.locator('script#openchat-checks[type="application/json"]').count() else "smoke",
                                  "notes": list(dict.fromkeys(x for x in warnings if x.startswith("possible overlay")))})
                except BrowserTimeout:
                    problems.append(f"timed out during {stage}; check visible element IDs and overlays")
                except BrowserError as exc:
                    # The browser may quote arbitrary generated page content. Keep diagnostics bounded.
                    reason = next((msg for msg in ("strict mode violation", "not attached", "not visible",
                        "not enabled", "not an HTMLElement", "intercepts pointer events", "Target closed",
                        "SyntaxError", "TypeError", "ReferenceError") if msg in str(exc)), "operation failed")
                    problems.append(f"{reason} during {stage}")
                except ValueError as exc:
                    problems.append(str(exc)[:190])
                finally:
                    context.close()
                issues.extend(f"{width}px: {problem}" for problem in dict.fromkeys(problems))
        finally:
            browser.close()
    return {"passed": not issues, "browser": "Brave", "executable": Path(executable).name,
            "engine_version": browser.version,
            "entry_sha256": hashlib.sha256(files[entry].encode()).hexdigest(),
            "views": views, "issues": issues[:8]}


if __name__ == "__main__":
    try:
        raw = sys.stdin.buffer.read(LIMIT+1)
        if len(raw)>LIMIT:
            raise ValueError("web bundle exceeds the 8 MB review limit")
        packet = json.loads(raw)
        if packet.get("prepare"):
            entry = packet["entry"]
            try:
                packet["files"][entry], offsets = prepare_inline(packet["files"][entry])
            except ValueError as exc:
                result = {"passed": False, "issues": [str(exc)]}
            else:
                result = inspect_bundle(packet, sys.argv[1])
                if offsets:
                    result["quote_offsets"] = offsets
        else:
            result = inspect_bundle(packet, sys.argv[1])
    except Exception:
        result = {"passed": False, "issues": ["Brave review unavailable or invalid input"]}
    print(json.dumps(result, ensure_ascii=True))
