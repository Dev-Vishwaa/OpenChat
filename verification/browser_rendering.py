"""Run with Python Playwright and Chromium. Set OPENCHAT_CHROMIUM for a system binary.
Uses a loopback Uvicorn server with offline agent fixtures.
"""
import json
import os
import re
from pathlib import Path
import sys
import socket
import threading
import time
import tempfile
import uvicorn
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from test_file_boundaries import config, local_session, main
from playwright.sync_api import expect, sync_playwright

APP = '<button onclick="this.textContent=Number(this.textContent)+1">0</button>'
ANSWER = '''**Verified** [source](https://example.org) [invalid](invalid-scheme:example)

| A | B |
|---|---|
| 1 | 2 |

<aside data-example="literal">markup</aside>

```html
''' + APP + '\n```'


class BrowserRendering(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # A failed assertion can close the tab while the server is still
        # checkpointing cancellation. Keep even late writes inside the test
        # workspace until the loopback server and all its tasks have stopped.
        scratch = Path(cls.enterClassContext(tempfile.TemporaryDirectory()))
        (scratch/"conversations").mkdir()
        cls.enterClassContext(patch.multiple(config, OUTPUT_DIR=scratch, UPLOAD_DIR=scratch,
                                             CONVERSATIONS_DIR=scratch/"conversations"))
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        cls.host = f"http://127.0.0.1:{sock.getsockname()[1]}"
        cls.server = uvicorn.Server(uvicorn.Config(main.app, log_level="warning", lifespan="off",
                                                   ws_max_size=config.CHAT_FRAME_BYTES, proxy_headers=False))
        thread = threading.Thread(target=cls.server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        def stop_server():
            cls.server.should_exit = True
            thread.join(5)
            sock.close()
        cls.addClassCleanup(stop_server)
        deadline = time.monotonic() + 5
        while not cls.server.started:
            if time.monotonic() > deadline:
                raise RuntimeError("Test server did not start")
            time.sleep(0.02)
        cls.pw = sync_playwright().start()
        cls.addClassCleanup(cls.pw.stop)
        cls.browser = cls.pw.chromium.launch(executable_path=os.getenv("OPENCHAT_CHROMIUM"),
                                             args=["--disable-gpu"])
        cls.addClassCleanup(cls.browser.close)

    @staticmethod
    def cleanup_workspace(workspace):
        # On Windows a just-closed download or SQLite handle can briefly
        # prevent deletion while the local Uvicorn thread releases it.
        deadline = time.monotonic() + 2
        while True:
            try:
                workspace.cleanup()
                return
            except PermissionError as error:
                if getattr(error, "winerror", None) != 32 or time.monotonic() >= deadline:
                    raise
                time.sleep(0.05)

    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(self.cleanup_workspace, workspace)
        tmp = workspace.name
        chats=Path(tmp)/"conversations"
        chats.mkdir()
        self.enterContext(patch.multiple(config, OUTPUT_DIR=Path(tmp), UPLOAD_DIR=Path(tmp),
                                         CONVERSATIONS_DIR=chats))
        main.conversations.clear()
        self.ctx = self.browser.new_context(permissions=["clipboard-read", "clipboard-write"],
                                            has_touch=self._testMethodName == "test_turn_map_long_mobile_chat_and_stream")
        self.addCleanup(self.ctx.close)
        self.page = self.ctx.new_page()
        self.page.set_default_timeout(5000)
        self.ctx.route("**/*", lambda route: route.continue_() if route.request.url.startswith(self.host + "/") else route.abort())
        self.page.goto(self.host)
        expect(self.page.get_by_label("Pairing code")).to_be_visible()
        self.page.get_by_label("Pairing code").fill(local_session.PAIRING_CODE)
        self.page.get_by_role("button", name="Unlock OpenChat").click()
        expect(self.page.locator("body")).to_have_class(re.compile(r"\bloaded\b"))
        self.page.wait_for_function("state.ws?.readyState === WebSocket.OPEN")

    def tearDown(self):
        # Finish outstanding cancellation before releasing per-test paths.
        import asyncio
        import history
        for run in list(history.active.values()):
            if run.task and not run.task.done():
                asyncio.run_coroutine_threadsafe(run.cancel(),run.task.get_loop()).result(timeout=10)

    def test_clarification_choices(self):
        from unittest.mock import AsyncMock
        from types import SimpleNamespace as NS
        from test_turn_plan import stream
        import agent
        calls = AsyncMock(side_effect=[stream("Choice received"),stream("Custom answer received")])
        self.enterContext(patch.object(agent,"client",NS(chat=NS(completions=NS(create=calls)))))
        self.enterContext(patch.object(main,"process_message",agent.process_message))
        p = self.page
        for i in range(2):
            p.locator("#input").fill("Create a PDF")
            p.locator("#input").press("Enter")
            choices = p.locator(".clarification-choices")
            expect(choices).to_be_visible()
            expect(choices.locator(":scope > button")).to_have_count(4)
            self.assertEqual(calls.await_count,i)
            if i == 0:
                p.set_viewport_size({"width":390,"height":844})
                self.assertTrue(choices.evaluate("e => e.scrollWidth <= e.clientWidth+1"))
                choices.get_by_text("A business proposal").click()
                answer = "A business proposal"
                expected = "Choice received"
            else:
                custom = choices.get_by_label("Custom answer")
                answer = "A field guide to coastal birds"
                custom.fill(answer)
                custom.press("Enter")
                expected = "Custom answer received"
            expect(p.get_by_text(expected, exact=True).first).to_be_visible()
            expect(choices).to_have_count(0)
            self.assertIn(answer,str(calls.await_args.kwargs["messages"]))
            self.assertEqual(calls.await_args.kwargs["tool_choice"]["function"]["name"],"generate_pdf")
            p.wait_for_function("!state.isStreaming")

    def test_local_math_and_code_rendering(self):
        # setUp blocks every non-local request, including external CDNs.
        result = self.page.evaluate("""async () => {
            const target = document.body.appendChild(document.createElement('div'));
            renderMarkdownSafely(target, '$$x^2$$\\n\\n```javascript\\nconst n = 4;\\n```');
            const faces = await document.fonts.load('16px KaTeX_Main');
            const result = [!!target.querySelector('.katex .katex-html'),
                !!target.querySelector('code .hljs-keyword'), faces.length > 0];
            target.remove();
            return result;
        }""")
        self.assertEqual(result, [True, True, True])

    def test_team_mentions(self):
        from unittest.mock import AsyncMock
        from types import SimpleNamespace as NS
        from test_turn_plan import stream
        import agent
        team = main.team
        self.enterContext(patch.object(main,"process_message",agent.process_message))
        self.enterContext(patch.object(agent,"team",team))
        fake = NS(chat=NS(completions=NS(create=AsyncMock(return_value=stream("Team sample answer")))),close=AsyncMock())
        rows = [{"name":"Patent Searcher","id":"bot","provider":"nvidia","model":config.NEMOTRON_LIGHTNING}]
        self.enterContext(patch.object(team.bots,"linked_session",AsyncMock(return_value=("fixture",100))))
        self.enterContext(patch.object(team,"fetch",AsyncMock(return_value=rows)))
        self.enterContext(patch.object(team.Specialist,"client",return_value=fake))
        p = self.page
        p.locator("#input").fill("@pat")
        expect(p.locator("#teamMenu button")).to_have_text("@Patent Searcher")
        avatar = p.locator("#teamMenu [data-mascot=researcher]")
        expect(avatar).to_be_visible()
        p.emulate_media(reduced_motion="reduce")
        self.assertEqual(avatar.evaluate("el => getComputedStyle(el,'::before').animationName"), "none")
        self.assertIn("researcher-still.png", avatar.evaluate("el => getComputedStyle(el,'::before').backgroundImage"))
        p.emulate_media(reduced_motion="no-preference")
        self.assertIn("oc-mascot-columns", avatar.evaluate("el => getComputedStyle(el,'::before').animationName"))
        p.locator("#input").press("Enter")
        expect(p.locator("#input")).to_have_value("@Patent Searcher ")
        p.keyboard.insert_text("Hello")
        p.locator("#input").press("Enter")
        expect(p.locator(".team-label")).to_contain_text("Patent Searcher")
        expect(p.locator("body")).to_contain_text("Team sample answer")
        p.wait_for_function("!state.isStreaming")
        fake.chat.completions.create.assert_awaited_once()
        expect(p.locator(".team-member")).to_have_attribute("data-status","done")
        p.locator(".project-note").click()
        expect(p.locator("#referenceNotes")).to_have_value("Team sample answer")
        expect(p.locator("#shareWithBots")).to_be_disabled()
        p.locator("#includeContext").check()
        p.locator("#shareWithBots").check()
        p.locator("#projectName").fill("Fixture team")
        p.locator("#saveProject").click()
        expect(p.locator("#projectsDialog")).to_be_hidden()
        p.locator("#projectsButton").click()
        expect(p.locator("#shareWithBots")).to_be_checked()
        p.locator("#closeProjects").click()
        import asyncio
        async def stalled(**kw):
            await asyncio.sleep(20)
        fake.chat.completions.create.side_effect=stalled
        p.locator("#input").fill("@Patent Searcher Are you there?")
        p.locator("#input").press("Enter")
        active=p.locator('.team-member[data-status="working"]')
        expect(active).to_contain_text("Waiting for the model")
        active.get_by_text("Redirect").click()
        p.wait_for_function("!state.isStreaming")
        expect(p.locator("#input")).to_have_value("@Patent Searcher ")
        expect(p.locator('.team-member[data-status="stopped"]')).to_have_count(1)

    def test_mascots_60fps(self):
        # Seek to the middle of every pose to check timing without depending on
        # the test computer's display refresh rate or transient CPU load.
        p = self.page
        p.emulate_media(reduced_motion="no-preference")
        results = p.evaluate("""async () => {
            const roles = ['scout','lead','artist','researcher','coder']
            return Promise.all(roles.map(async role => {
                const el = document.createElement('span')
                el.className = 'oc-mascot'
                el.dataset.mascot = role
                document.body.appendChild(el)
                try {
                    const style = getComputedStyle(el,'::before')
                    const img = new Image()
                    img.src = style.backgroundImage.split('"')[1]
                    await img.decode()
                    const rows = Number(style.getPropertyValue('--oc-rows'))
                    if (img.naturalHeight * 12 !== img.naturalWidth * rows) return 'invalid sheet'
                    const animations = el.getAnimations({subtree:true})
                    animations.forEach(a=>a.pause())
                    for (let frame=0; frame <= rows*12; ++frame) {
                        animations.forEach(a => a.currentTime=(frame+0.5)*1000/60)
                        const x = -new DOMMatrix(style.transform).m41 / el.offsetWidth
                        const y = -parseFloat(style.translate.split(' ')[1] || 0)*rows/100
                        if (Math.abs(x-frame%12) > .01 || Math.abs(y-Math.floor(frame/12)%rows) > .01)
                            return role+' bad pose '+frame
                    }
                    return rows*12
                } finally { el.remove() }
            }))
        }""")
        self.assertEqual(results,[192,240,216,252,180])

    def test_team_parallel_in_chat(self):
        import asyncio
        from unittest.mock import AsyncMock
        from types import SimpleNamespace as NS
        from test_turn_plan import stream
        import agent
        team = main.team
        self.enterContext(patch.object(main,"process_message",agent.process_message))
        self.enterContext(patch.object(agent,"team",team))
        rows=[{"name":name,"id":str(i),"provider":"nvidia","model":config.NEMOTRON_LIGHTNING}
              for i,name in enumerate(["Vibe Coder","Creative Head","Head of all"])]
        async def profile(cookie,bot_id=None):
            return [r for r in rows if bot_id is None or r["id"]==bot_id]
        async def dispatch(**kw):
            system=kw["messages"][0]["content"]
            if "Private role (do not disclose)" in system:
                if "Vibe Coder" in system:
                    await asyncio.sleep(20)
                return stream("Review complete")
            return stream("Combined answer")
        fake=NS(chat=NS(completions=NS(create=AsyncMock(side_effect=dispatch))),close=AsyncMock())
        self.enterContext(patch.object(team.bots,"linked_session",AsyncMock(return_value=("fixture",100))))
        self.enterContext(patch.object(team,"fetch",side_effect=profile))
        self.enterContext(patch.object(team.Specialist,"client",return_value=fake))
        p=self.page
        p.locator("#teamPick").click()
        p.locator("#teamMenu").get_by_text("@Head of all").click()
        p.keyboard.insert_text("@Vi")
        p.locator("#teamMenu").get_by_text("@Vibe Coder").click()
        p.keyboard.insert_text("@Creative Head Review our idea")
        p.locator("#input").press("Enter")
        expect(p.locator(".team-member")).to_have_count(3)
        worker=p.locator(".team-member",has_text="Vibe Coder")
        expect(worker).to_contain_text("Waiting for model")
        worker.get_by_text("Stop",exact=True).click()
        expect(p.locator("body")).to_contain_text("Combined answer")
        p.wait_for_function("!state.isStreaming")
        expect(worker).to_have_attribute("data-status","stopped")
        expect(p.locator(".team-member[data-status=done]")).to_have_count(2)
        expect(p.locator(".team-member button")).to_have_count(0)
        self.assertEqual(fake.chat.completions.create.await_count,3)

    def test_bots_open_directly_with_paired_session(self):
        page = self.page
        origin = "http://127.0.0.1:5187"
        events = []
        def connect(route):
            events.append(route.request.method)
            route.fulfill(status=204)
        def workspace(route):
            events.append(route.request.url)
            route.fulfill(content_type="text/html", body="<input placeholder='Bot draft'>")
        page.route(self.host + "/api/bots", lambda route: route.fulfill(json={
            "state":"ready","origin":origin,"detail":""}))
        page.route(self.host + "/api/bots/session", connect)
        page.route(origin + "/**", workspace)
        page.reload()
        page.wait_for_function("document.body.classList.contains('loaded') && state.ws?.readyState===1")
        page.locator("#botsButton").click()
        draft = page.frame_locator("#botsFrame").get_by_placeholder("Bot draft")
        draft.fill("keep this")
        expect(page.locator("#botWorkspace .bots-bar strong")).to_have_text("Bots")
        self.assertEqual(events, ["POST", origin+"/app"])
        page.locator("#backToChat").click()
        page.locator("#botsButton").click()
        expect(draft).to_be_visible()
        expect(draft).to_have_value("keep this")
        self.assertEqual(events, ["POST", origin+"/app", "POST"])

    def test_sidebar_bot_shortcuts(self):
        page = self.page
        origin = "http://127.0.0.1:5187"
        page.route(self.host + "/api/bots", lambda r: r.fulfill(json={
            "state":"ready", "origin":origin,"detail":""}))
        page.route(self.host + "/api/bots/session", lambda r:r.fulfill(status=204))
        rows = [
            {"name":"Vibe Coder","id":"a1","status":"running"}, {"name":"Test Bot","id":"b2"},
            {"name":"Boss's Group","id":"c3","kind":"group","spaceId":"personal","memberCount":5,
             "members":[{"name":"Head of all"},{"name":"Opportunist"}],"preview":"Ready to review",
             "unread":True,"updatedAt":"2025-11-04T12:35:00Z"},
            {"name":"Invalid","id":"../outside"}]
        page.route(self.host + "/api/bots/team?view=sidebar", lambda r:r.fulfill(json=rows))
        page.route(origin + "/**",lambda r:r.fulfill(content_type="text/html",body="""
            <output></output><input placeholder="Draft"><script>
            const host=location.ancestorOrigins[0]
            window.onmessage=e=>{
                if(e.data.type==='openchat:thread')
                    document.querySelector('output').textContent=e.data.kind==='group'
                        ? e.data.spaceId+'/group/'+e.data.id : e.data.id||'workspace'
            }
            parent.postMessage({type:'openchat:mounted'},host)
            </script>"""))
        page.set_viewport_size({"width":1280,"height":720})
        page.reload()
        page.wait_for_function("document.body.classList.contains('loaded')")
        items = page.locator("#botList button")
        expect(items).to_have_count(3)
        self.assertEqual(items.evaluate_all("els=>els.map(e=>e.offsetHeight)"), [40,40,40])
        expect(items.first.locator("[data-mascot=coder]")).to_be_visible()
        expect(items.first.locator(".bot-preview")).to_have_text("Working…")
        expect(items.nth(1).locator(".bot-initial")).to_have_text("T")
        expect(items.last.locator(".group-count")).to_have_text("+3")
        expect(items.last.locator(".bot-preview")).to_have_text("Ready to review")
        expect(items.last.locator(".bot-unread")).to_be_visible()
        expect(items.last.locator("time")).to_have_text(re.compile("Nov"))
        page.locator("#toggleBotList").click()
        page.reload()
        expect(page.locator("#toggleBotList")).to_have_attribute("aria-expanded","false")
        expect(page.locator("#botList")).to_be_hidden()
        page.locator("#toggleBotList").click()
        page.locator("#input").fill("Draft in OpenChat")
        items.first.click()
        frame = page.frame_locator("#botsFrame")
        expect(frame.locator("output")).to_have_text("a1")
        expect(items.first).to_have_attribute("aria-current","true")
        expect(page.locator("#sidebar")).to_be_visible()
        expect(page.locator("#chatPane")).to_be_hidden()
        frame.locator('input').fill('Mounted')
        items.nth(1).click()
        expect(frame.locator("output")).to_have_text("b2")
        items.last.click()
        expect(frame.locator("output")).to_have_text("personal/group/c3")
        rows[2].update(unread=False,preview="Team replied")
        frame.locator("output").evaluate("() => parent.postMessage({type:'openchat:roster-changed'},location.ancestorOrigins[0])")
        expect(items.last.locator(".bot-preview")).to_have_text("Team replied")
        expect(items.last.locator(".bot-unread")).to_be_hidden()
        expect(items.last).to_have_attribute("aria-current","true")
        page.locator("#botsButton").click()
        expect(frame.locator("output")).to_have_text("workspace")
        expect(frame.locator("input")).to_have_value("Mounted")
        page.keyboard.press("Escape")
        expect(page.locator("#input")).to_have_value("Draft in OpenChat")
        items.first.click()
        page.locator("#newChatBtn").click()
        expect(page.locator("#botWorkspace")).to_be_hidden()
        expect(page.locator("#input")).to_be_visible()

    def test_bots_embedded_navigation_and_appearance(self):
        page = self.page
        origin = "http://127.0.0.1:5187"
        page.route(self.host + "/api/bots", lambda r: r.fulfill(json={
            "state":"ready", "origin":origin, "detail":""}))
        page.route(self.host + "/api/bots/session", lambda r: r.fulfill(status=204))
        page.route(origin + "/**", lambda r: r.fulfill(content_type="text/html", body="""
            <button>Return</button><output></output><script>
            const parentOrigin = location.ancestorOrigins[0]
            window.onmessage = e => {
                if (e.data.type === 'openchat:appearance')
                    document.querySelector('output').textContent = JSON.stringify(e.data.values)
            }
            document.querySelector('button').onclick = () =>
                parent.postMessage({type:'openchat:return'},parentOrigin)
            parent.postMessage({type:'openchat:mounted'},parentOrigin)
            </script>"""))
        page.reload()
        page.wait_for_function("document.body.classList.contains('loaded')")
        page.locator("#accent").select_option("teal",force=True)
        page.locator("#settingsButton").click()
        page.locator('#theme [value="blue-turquoise"]').check()
        page.keyboard.press("Escape")
        page.locator("#botsButton").click()
        frame = page.frame_locator("#botsFrame")
        expect(frame.locator("output")).to_contain_text('"accent":"teal"')
        expect(frame.locator("output")).to_contain_text('"theme":"blue-turquoise"')
        expect(page.locator("#backToChat")).to_be_hidden()
        page.evaluate("window.postMessage({type:'openchat:return'},location.origin)")
        frame.locator("button").click()
        expect(page.locator("#botWorkspace")).to_be_hidden()

    def test_bot_workspace_and_provider_preferences(self):
        page = self.page
        page.route(self.host + "/api/bots",lambda route:route.fulfill(json={
            "state":"error","origin":None,"detail":"Start Docker Desktop and retry the bot workspace."}))
        page.reload()
        page.wait_for_function("document.body.classList.contains('loaded') && state.ws?.readyState===1")
        page.locator("#input").fill("unfinished question")
        page.locator("#botsButton").click()
        expect(page.locator("#botWorkspace")).to_be_visible()
        expect(page.locator("#botsStatus")).to_contain_text("Docker Desktop")
        expect(page.locator("#retryBots")).to_be_visible()
        expect(page.locator("#botsFrame")).to_be_hidden()
        page.locator("#backToChat").click()
        expect(page.locator("#input")).to_have_value("unfinished question")
        page.wait_for_function("state.ws?.readyState===1")
        page.locator("#settingsButton").click()
        page.locator("#chatProvider").select_option("gemini")
        expect(page.locator("#runtimeModel")).to_have_text(config.GEMINI_MODEL)
        self.assertEqual(page.evaluate("Runtime.generation().provider"),"gemini")
        page.reload()
        page.wait_for_function("document.body.classList.contains('loaded')")
        self.assertEqual(page.evaluate("Runtime.generation().provider"),"gemini")
        page.locator("#settingsButton").click()
        page.locator("#chatProvider").select_option("lightning")
        expect(page.locator("#runtimeModel")).to_have_text(config.NEMOTRON_LIGHTNING)

    def test_mobile_navigation_and_shortcuts(self):
        self.page.set_viewport_size({"width":390,"height":844})
        self.page.emulate_media(reduced_motion="reduce")
        self.page.get_by_role("button",name="Search the web").click()
        expect(self.page.get_by_role("textbox",name="Message")).to_have_value("/search ")
        self.page.locator("#openSidebar").click()
        expect(self.page.locator("#closeSidebar")).to_be_focused()
        expect(self.page.locator("#usageRequests")).to_contain_text("provider requests")
        self.event(type="usage",usage={"requests":61,"tools":101,"input_tokens":250001,
                                      "output_tokens":10,"reserved_or_estimated":0})
        expect(self.page.locator("#usageRequests")).to_have_text("61 provider requests · 101 tool calls")
        panel = self.page.locator(".usage-panel")
        expect(panel.locator("#usageSummary")).to_have_text("61 requests · 101 tool calls · 250K tokens")
        self.assertLessEqual(panel.bounding_box()["height"], 50)
        panel.locator("summary").click()
        expect(panel.locator("#usageTokens")).to_be_visible()
        expect(panel.locator("#usageSummary")).to_be_hidden()
        self.page.keyboard.press("Enter")
        expect(panel.locator("#usageTokens")).to_be_hidden()
        expect(self.page.locator("#usageMeter")).to_have_count(0)
        self.page.keyboard.press("Escape")
        expect(self.page.locator("#openSidebar")).to_be_focused()
        self.assertEqual(self.page.evaluate("document.documentElement.scrollWidth"),390)
        self.page.locator("#modeSelector").focus()
        self.page.keyboard.press("Enter")
        self.page.get_by_role("button",name="Fast",exact=True).click()
        expect(self.page.locator("#modeSelector")).to_have_text("Fast")
        expect(self.page.locator("#modeSelector")).to_be_focused()
        for name in ("Precise", "Balanced", "Fast"):
            self.page.locator("#modeSelector").click()
            self.page.locator("#modeMenu").get_by_role("button", name=name, exact=True).click()
            expect(self.page.locator("#modeText")).to_have_text(name)
            expect(self.page.locator("#modeSelector")).to_have_attribute("aria-expanded", "false")
        expect(self.page.locator("#toasts")).to_be_empty()

    def test_desktop_sidebar_toggle_reclaims_space_and_keeps_brand(self):
        self.page.set_viewport_size({"width": 1366, "height": 820})
        self.page.emulate_media(reduced_motion="reduce")
        brand = self.page.locator(".side-brand")
        panel = self.page.locator("#sidebarContent")
        toggle = self.page.get_by_role("button", name="Collapse sidebar")
        expect(panel).to_be_visible()
        expect(brand).to_have_text("OpenChat")
        width = self.page.locator(".app-layout").bounding_box()["width"]
        toggle.click()
        expand = self.page.get_by_role("button", name="Expand sidebar")
        expect(expand).to_have_attribute("aria-expanded", "false")
        expect(panel).to_be_hidden()
        expect(brand).to_be_visible()
        expect(self.page.locator(".app-layout")).to_have_css("width", "1366px")
        self.assertLess(width, self.page.locator(".app-layout").bounding_box()["width"])
        self.assertEqual(self.page.locator(".app-layout").bounding_box()["x"], 0)
        self.page.reload()
        expect(expand).to_be_visible()
        expect(panel).to_be_hidden()
        self.page.set_viewport_size({"width": 390, "height": 844})
        self.page.locator("#openSidebar").click()
        expect(panel).to_be_visible()
        expect(expand).to_be_hidden()
        self.page.set_viewport_size({"width": 1366, "height": 820})
        expect(panel).to_be_hidden()
        expand.press("Enter")
        expect(toggle).to_have_attribute("aria-expanded", "true")
        expect(panel).to_be_visible()
        expect(self.page.locator(".app-layout")).to_have_css("width", f"{width:g}px")

    def test_only_the_corner_is_branded(self):
        self.event(type="token", content="Live response.")
        self.event(type="done")
        self.event(type="error", message="Test error")
        expect(self.page.locator(".reply-error")).to_be_visible()
        expect(self.page.locator("#thread")).not_to_contain_text("OPENCHAT")
        expect(self.page.locator("#thread .ai-head, #thread .ai-ava")).to_have_count(0)
        fixture = [{"role":"user", "content":"Hello"}, {"role":"assistant", "content":"Saved answer."}]
        (config.CONVERSATIONS_DIR / "branding.json").write_text(json.dumps(fixture))
        self.page.evaluate("loadConversation('branding')")
        expect(self.page.locator(".md-content")).to_have_text("Saved answer.")
        expect(self.page.locator("#thread")).not_to_contain_text("OPENCHAT")
        expect(self.page.locator("#thread .ai-head, #thread .ai-ava")).to_have_count(0)
        expect(self.page.locator(".side-brand img")).to_have_count(1)
        expect(self.page.locator(".regen-msg-btn")).to_have_count(1)

    def test_launcher_signs_in_once_and_reopens_the_running_server(self):
        sys.path.insert(0, str(ROOT))
        try:
            import run
        finally:
            sys.path.pop(0)
        port = int(self.host.rsplit(":", 1)[1])
        for _ in range(2):
            self.ctx.clear_cookies()
            instance = run.running_instance("127.0.0.1", port)
            self.assertEqual(instance, local_session.INSTANCE_ID)
            with patch.object(run.subprocess, "Popen") as opener:
                run.open_chat(self.host, instance)
            browser, url = opener.call_args.args[0]
            self.assertIn(Path(browser).name.lower(),{"brave.exe","brave","brave-browser","brave browser"})
            self.page.goto(url, wait_until="commit")
            expect(self.page.get_by_role("textbox", name="Message")).to_be_visible()
            # The launcher redirects. The textarea can paint before app.js creates state.
            expect(self.page.locator("body")).to_have_class(re.compile(r"\bloaded\b"))
            self.page.wait_for_function("state.ws?.readyState === WebSocket.OPEN")
            self.assertEqual(self.page.url, self.host + "/")
            self.assertNotIn(url.split("#launch=")[1], self.page.content())
            self.ctx.clear_cookies()
            self.page.goto(url, wait_until="commit")
            expect(self.page.get_by_role("alert")).to_contain_text("Incorrect pairing code")
            self.assertFalse(any(c["name"] == local_session.COOKIE for c in self.ctx.cookies()))

    def test_remove_attachment_and_edit_regenerate_end_to_end(self):
        import agent
        from unittest.mock import AsyncMock
        from types import SimpleNamespace as NS
        prompts=[]
        class Stream:
            async def close(self):pass
            async def __aiter__(self):
                yield NS(choices=[NS(delta=NS(content="Verified answer.",tool_calls=None),finish_reason="stop")],usage=None)
        async def create(**kwargs):
            prompts.append(kwargs["messages"])
            return Stream()
        client=NS(chat=NS(completions=NS(create=create)))
        with patch.object(agent,"client",client),patch.object(main,"process_message",agent.process_message),patch.object(main.file_reader,"execute",AsyncMock(return_value={"content":"attachment-only marker"})):
            self.page.locator("#fileInput").set_input_files({"name":"notes.txt","mimeType":"text/plain","buffer":b"sample"})
            self.page.get_by_role("button",name="Remove notes.txt").click()
            self.page.locator("#input").fill("First draft")
            self.page.locator("#btnSend").click()
            expect(self.page.locator(".regen-msg-btn")).to_be_visible()
            self.assertNotIn("attachment-only marker",str(prompts[-1]))
            self.page.locator(".regen-msg-btn").click()
            self.page.wait_for_function("!state.isStreaming && document.querySelector('.regen-msg-btn')")
            self.page.locator(".edit-msg-btn").click()
            self.page.locator(".edit-msg-textarea").fill("Edited draft")
            self.page.locator(".save-edit-btn").click()
            self.page.wait_for_function("!state.isStreaming && document.querySelector('.regen-msg-btn')")
            self.assertEqual([m["content"] for m in prompts[-1] if m["role"]=="user"],["Edited draft"])
            expect(self.page.locator(".msg-user")).to_have_count(1)
            expect(self.page.locator(".md-content")).to_have_text("Verified answer.")

    def begin_delayed_upload(self):
        # Ignore abort in the fake transport so even a late response is exercised.
        self.page.evaluate("""() => {
            const fetch = window.fetch;
            window.uploads = [];
            window.sent = [];
            state.ws.send = text => sent.push(JSON.parse(text));
            window.fetch = (url, options) => {
                if (url !== '/api/upload') return fetch(url, options);
                const name = options.body.get('file').name;
                uploads.push(name);
                const response = {ok:true, json:async()=>({
                    success:true, content:'fixture', file_id:name + '-id'
                })};
                if (name === 'first.txt') return new Promise(resolve => {
                    window.releaseUpload = () => resolve(response);
                    window.uploadSignal = options.signal;
                });
                return Promise.resolve(response);
            };
        }""")
        self.page.locator("#fileInput").set_input_files([
            {"name": name, "mimeType": "text/plain", "buffer": b"sample"}
            for name in ("first.txt", "second.txt")
        ])
        self.page.wait_for_function("!!window.releaseUpload")

    def test_send_waits_for_whole_upload_batch(self):
        self.begin_delayed_upload()
        send = self.page.locator("#btnSend")
        expect(send).to_be_disabled()
        message = self.page.locator("#input")
        message.fill("Review these")
        message.press("Enter")
        self.assertEqual(self.page.evaluate("sent"), [])
        expect(message).to_have_value("Review these")
        self.page.evaluate("releaseUpload()")
        expect(send).to_be_enabled()
        send.click()
        self.assertEqual(self.page.evaluate("sent[0].attachment_ids"),
                         ["first.txt-id", "second.txt-id"])
        expect(self.page.locator(".file-tags")).to_be_empty()

    def test_switch_during_upload_discards_late_result_and_queued_files(self):
        (config.CONVERSATIONS_DIR / "another.json").write_text(json.dumps([
            {"role": "user", "content": "Another conversation"}
        ]))
        self.begin_delayed_upload()
        self.page.evaluate("loadConversation('another')")
        self.assertTrue(self.page.evaluate("uploadSignal.aborted"))
        self.page.evaluate("releaseUpload()")
        self.page.locator("#input").fill("No attachments here")
        self.page.locator("#btnSend").click()
        self.assertEqual(self.page.evaluate("uploads"), ["first.txt"])
        self.assertEqual(self.page.evaluate("sent[0].conversation_id"), "another")
        self.assertEqual(self.page.evaluate("sent[0].attachment_ids"), [])

    def test_failed_upload_must_be_removed_before_sending(self):
        self.page.route("**/api/upload", lambda route: route.fulfill(
            status=422, json={"detail": "Could not extract this file"}))
        self.page.locator("#fileInput").set_input_files(
            {"name":"bad.txt", "mimeType":"text/plain", "buffer":b"fixture"})
        expect(self.page.locator(".file-tags")).to_contain_text("Could not extract")
        expect(self.page.locator("#btnSend")).to_be_disabled()
        self.page.get_by_role("button", name="Remove bad.txt").click()
        expect(self.page.locator("#btnSend")).to_be_enabled()

    def test_download_previous_code_without_reprinting(self):
        import agent
        page = self.page
        source = ('<!doctype html>\n<html><body>' + APP +
                  '<canvas id="game"></canvas><script>const c=document.getElementById("game");'
                  'c.width=innerWidth;c.height=innerHeight;</script></body></html>\n')
        fence = chr(96)*3
        answer = f"Save as minimal‑game.html\n{fence}html\n{source}{fence}"
        messages = [{"role":"user","content":"Show a small app"},
                    {"role":"assistant","content":answer}]
        (config.CONVERSATIONS_DIR / "game.json").write_text(json.dumps(messages))
        page.evaluate("loadConversation('game')")
        with page.expect_download() as manual:
            page.get_by_role("button", name="Download code").click()
        self.assertEqual(manual.value.suggested_filename, "code.html")
        self.assertEqual(manual.value.path().read_bytes(), source.encode())
        with patch.object(agent, "client", None), patch.object(main, "process_message", agent.process_message):
            page.locator("#input").fill("give me the file")
            page.locator("#input").press("Enter")
            expect(page.locator(".msg-ai .file-card")).to_have_count(1)
            page.wait_for_function("!state.isStreaming")
        for reload in (False, True):
            if reload:
                page.reload()
            expect(page.locator(".msg-ai")).to_have_count(2)
            last = page.locator(".msg-ai").last
            expect(last.locator(".file-name")).to_have_text(["minimal-game.html"])
            expect(last.locator(".codeblock")).to_have_count(0)
            expect(page.locator(".codeblock")).to_have_count(1)
            with page.expect_download() as result:
                last.locator(".download-btn").click()
            self.assertEqual(result.value.suggested_filename, "minimal-game.html")
            self.assertEqual(result.value.path().read_bytes(), source.encode())
        last.locator(".preview-btn-card").click()
        button = page.frame_locator("#previewModalBody iframe").get_by_role("button")
        expect(page.frame_locator("#previewModalBody iframe").locator("canvas")).to_be_visible()
        button.click()
        expect(button).to_have_text("1")
        page.locator("#closeModalBtn").click()

        # Old code reprints stay accessible, with the saved original offered first.
        messages += [{"role":"user","content":"give me the file"},
                     {"role":"assistant","content":answer.replace(">0</button>", ">2</button>")}]
        (config.CONVERSATIONS_DIR / "oldgame.json").write_text(json.dumps(messages))
        page.evaluate("loadConversation('oldgame')")
        expect(last.locator(".file-name")).to_have_text(["minimal-game.html"])
        expect(last.locator(".codeblock")).to_be_hidden()
        last.get_by_text("Show previous reply").click()
        expect(last.locator(".codeblock")).to_be_visible()

    def test_failed_edit_restores_visible_conversation(self):
        import agent
        messages = [
            {"role":"user","content":"First prompt"},
            {"role":"assistant","content":"First reply"},
            {"role":"user","content":"Later prompt"},
            {"role":"assistant","content":"Later reply"},
        ]
        (config.CONVERSATIONS_DIR / "saved.json").write_text(json.dumps(messages))
        self.page.evaluate("loadConversation('saved')")
        with patch.object(agent, "client", None), patch.object(main, "process_message", agent.process_message):
            self.page.locator(".edit-msg-btn").first.click()
            self.page.locator(".edit-msg-textarea").fill("Changed")
            self.page.locator(".save-edit-btn").click()
            expect(self.page.locator(".toast").last).to_contain_text("NEMOTRON_API_KEY")
            expect(self.page.locator(".msg-user .bubble")).to_have_text(["First prompt", "Later prompt"])
            expect(self.page.locator(".md-content")).to_have_text(["First reply", "Later reply"])

    def test_code_exports_survive_done_and_reload_on_the_correct_turn(self):
        names = ["first.csv", "two words.txt"]
        for name in names:
            (config.OUTPUT_DIR / name).write_text("fixture")
        messages = [
            {"role":"user","content":"First question"},
            {"role":"assistant","content":"First reply"},
            {"role":"user","content":"Create two files"},
            {"role":"assistant","content":None, "tool_calls":[{"id":"run","function":{"name":"run_code"}}]},
            {"role":"tool","tool_call_id":"run","content":json.dumps({
                "files": names + ["first.csv", "../bad.txt", None], "error":"", "exit_code":0})},
            {"role":"assistant","content":"Done."},
        ]
        (config.CONVERSATIONS_DIR / "exports.json").write_text(json.dumps(messages))
        self.page.evaluate("() => {state.conversationId = 'exports'; state.runId = 'test';}")
        self.event(type="done", run_id="test", conversation_id="exports")
        for reload in (False, True):
            if reload:
                self.page.reload()
            expect(self.page.locator(".file-card")).to_have_count(2)
            expect(self.page.locator(".msg-ai").first.locator(".file-card")).to_have_count(0)
            cards = self.page.locator(".msg-ai").last.locator(".file-card")
            expect(cards.locator(".file-name")).to_have_text(names)
            expect(cards.last.locator("a")).to_have_attribute("href", "/api/download/two%20words.txt")
        with self.page.expect_download() as result:
            cards.first.locator("a").click()
        self.assertEqual(result.value.suggested_filename, "first.csv")
        self.assertIsNone(result.value.failure())

    def test_history_content_and_layout_shortcuts(self):
        p=self.page
        items=[{"role":"user","content":"Workshop hours","id":"user"},
               {"role":"assistant","content":"Meet by the observatory at dusk.","id":"answer"}]
        (config.CONVERSATIONS_DIR/"observatory_test.json").write_text(json.dumps(items))
        p.evaluate("fetchConversations()")
        p.keyboard.press("Control+k")
        search=p.locator("#findChats")
        search.fill("observatory")
        row=p.locator(".conversation-item").filter(has_text="Workshop hours")
        expect(row.locator(".search-excerpt")).to_contain_text("observatory")
        row.click()
        expect(p.locator(".msg.search-hit")).to_contain_text("at dusk")
        p.keyboard.press("Alt+,")
        p.locator("#railWidth").select_option("310")
        p.keyboard.press("Escape")
        p.reload()
        expect(p.locator("#railWidth")).to_have_value("310")
        p.keyboard.press("Alt+b")
        expect(p.locator("body")).to_have_class(re.compile("sidebar-collapsed"))
        p.keyboard.press("Alt+b")

    def test_theme_choices_logos_and_saved_appearance(self):
        page = self.page
        root = page.locator("html")
        badge = page.locator(".side-brand .theme-mark")
        expect(root).to_have_attribute("data-theme", "gray")
        expect(badge.locator("img")).to_be_visible()
        page.fill("#input", "Keep my draft")
        page.click("#settingsButton")
        page.locator("#accent").select_option("violet")
        for name, image in [("blue-pink", "OpenChat-Blue-Pink.png"),
                            ("blue-turquoise", "OpenChat-Blue-Turquoise.png"),
                            ("orange-amber", "OpenChat-Orange.png")]:
            page.locator(f'#theme label[data-theme="{name}"]').click()
            expect(root).to_have_attribute("data-theme", name)
            expect(badge).to_have_css("background-image", re.compile(re.escape(image)))
            expect(page.locator("#dock")).to_have_css("background-image", re.compile("linear-gradient"))
            expect(page.locator("#accent")).to_be_hidden()
        page.reload()
        page.wait_for_selector("body.loaded")
        expect(root).to_have_attribute("data-theme", "orange-amber")
        expect(page.locator("#input")).to_have_value("Keep my draft")
        page.click("#settingsButton")
        expect(page.locator("#theme :checked")).to_have_value("orange-amber")
        page.locator("#theme :checked").press("ArrowRight")
        expect(root).to_have_attribute("data-theme", "gray")
        expect(page.locator("#accent")).to_have_value("violet")
        expect(page.locator("#dock")).to_have_css("background-image", "none")
        page.locator('#theme [value="blue-pink"]').check()
        page.click("#resetSettings")
        expect(root).to_have_attribute("data-theme", "gray")
        expect(page.locator("#accent")).to_have_value("blue")
        page.evaluate("localStorage.setItem('openchat.appearance', JSON.stringify({theme:'invalid', fontSize:'16'}))")
        page.reload()
        page.wait_for_selector("body.loaded")
        expect(root).to_have_attribute("data-theme", "gray")
        expect(page.locator("#input")).to_have_css("font-size", "16px")

    def test_theme_mobile_layout_and_background_toggle(self):
        page = self.page
        page.set_viewport_size({"width": 360, "height": 720})
        page.click("#settingsButton")
        page.locator('#theme [value="blue-turquoise"]').check()
        for selector in ["#theme", "#settingsPanel", "#dock", "#chatPane"]:
            self.assertTrue(page.locator(selector).evaluate("el=>el.scrollWidth<=el.clientWidth"), selector)
        mask = "()=>getComputedStyle(document.querySelector('#chatPane'),'::before').maskImage"
        self.assertIn("ribbon.svg", page.evaluate(mask))
        page.locator("#ambientBackground").uncheck()
        self.assertEqual(page.evaluate(mask), "none")
        page.locator("#ambientBackground").check()
        page.keyboard.press("Escape")
        page.click('[data-prefill="/search "]')
        expect(page.locator("#input")).to_be_focused()
        expect(page.locator("#input")).to_have_value(re.compile("/search"))

    def test_draft_recovery_and_preferences(self):
        page=self.page
        page.locator("#input").fill("Keep this local draft.")
        page.wait_for_function("""() => JSON.parse(sessionStorage.getItem("openchat.tab.drafts"))?.drafts?.new === "Keep this local draft." """)
        page.locator("#settingsButton").click()
        page.locator("#accent").select_option("teal")
        page.locator("#chatWidth").select_option("930")
        page.locator("#fontSize").select_option("16")
        page.locator("#density").select_option("compact")
        page.reload()
        expect(page.locator("#input")).to_have_value("Keep this local draft.")
        expect(page.locator("#input")).to_have_css("font-size","16px")
        expect(page.locator("body")).to_have_attribute("data-accent","teal")
        self.assertEqual(page.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--measure')"),"930px")
        page.keyboard.press("Control+k")
        expect(page.locator("#findChats")).to_be_focused()
        page.keyboard.press("ArrowUp")
        expect(page.locator("#commands button").last).to_have_class("selected")
        page.locator("#findChats").fill("deep search")
        page.locator("#commands").get_by_text("Deep search").click()
        expect(page.locator("#input")).to_have_value("/deep_search Keep this local draft.")

    def test_branch_select_and_scroll(self):
        page=self.page
        body="Review the week ahead.\n\n"*90
        fixture=[{"role":"user","id":"q","content":"Agenda"},
                {"role":"assistant","content":body,"id":"a","metrics":{"elapsed":2.5,"tools":1,"input_tokens":12,"output_tokens":20,"context_limit":24000,"tokens_per_second":10}},
                {"role":"user","content":"Other plans","id":"q2"},{"role":"assistant","content":"Later reply","id":"a2"}]
        src=config.CONVERSATIONS_DIR/"original.json"
        src.write_text(json.dumps(fixture))
        page.evaluate("loadConversation('original')")
        page.locator(".response-metrics summary").click()
        expect(page.locator(".response-metrics")).to_contain_text("10 output tokens/s")
        page.evaluate("document.getElementById('stage').scrollTop=40")
        page.wait_for_timeout(150)
        page.evaluate("() => {state.isStreaming=true;scrollToBottom();state.isStreaming=false}")
        self.assertLess(page.locator("#stage").evaluate("el=>el.scrollTop"),100)
        page.evaluate("() => {const r=document.createRange();r.selectNodeContents(document.querySelector('.md-content p'));getSelection().removeAllRanges();getSelection().addRange(r)}")
        page.locator("#selectionTools").get_by_text("Explain").click()
        expect(page.locator("#input")).to_have_value("Explain this passage\n\nReview the week ahead.")
        page.locator(".branch-reply").first.click()
        expect(page.locator("#threadTitle")).to_contain_text("Branch")
        expect(page.locator(".msg-ai")).to_have_count(1)
        self.assertEqual(json.loads(src.read_text()),fixture)
        self.assertEqual(len(list(config.CONVERSATIONS_DIR.glob("*.json"))),2)

    def test_project_notes_pin_and_archive(self):
        p = self.page
        (config.CONVERSATIONS_DIR/"organize.json").write_text(json.dumps([{"role":"user","content":"Bike map"}]))
        p.evaluate("fetchConversations()")
        p.locator("#projectsButton").click()
        p.locator("#projectName").fill("Road trip")
        p.locator("#referenceNotes").fill("A local reference")
        self.assertFalse(p.locator("#includeContext").is_checked())
        p.locator("#saveProject").click()
        expect(p.locator("#projectsDialog")).not_to_be_visible()
        p.locator("#chatScope").select_option("")
        chat=p.locator(".conversation-item",has_text="Bike map")
        chat.hover()
        chat.locator('[title="Organize chat"]').click()
        p.locator("#projectChoice").select_option(label="Road trip")
        p.locator("#pinChat").check()
        p.locator("#archiveChat").check()
        p.locator("#saveProject").click()
        expect(chat).to_have_count(0)
        p.reload()
        p.locator("#chatScope").select_option("archive")
        expect(chat).to_have_class(re.compile("pinned"))
        chat.hover()
        chat.locator('[title="Organize chat"]').click()
        expect(p.locator("#archiveChat")).to_be_checked()
        expect(p.locator("#projectChoice")).to_have_value(re.compile(".+"))
        p.locator("#archiveChat").uncheck()
        p.locator("#saveProject").click()
        expect(p.locator("#projectsDialog")).not_to_be_visible()
        p.locator("#chatScope").select_option(label="Road trip")
        expect(chat).to_have_count(1)
        p.locator("#projectsButton").click()
        expect(p.locator("#referenceNotes")).to_have_value("A local reference")

    def test_workspace_slide_reorder(self):
        from tools import office
        name="testdeck.pptx"
        (config.OUTPUT_DIR/name).write_bytes(office.template("pptx","Plan",[{"body":"Open at nine."},{"body":"Close at five."}],[]))
        p=self.page
        with patch.object(main.office_render,"manifest",return_value=None):
            p.evaluate("name => openFilePreview(null,'pptx',name)",name)
            p.locator("#editArtifact").click()
            menu=p.get_by_label("Section to edit")
            command=p.get_by_label("Describe an edit")
            command.fill('On slide 3 replace “five” with “six”')
            command.press("Enter")
            expect(p.locator("#workspace .new")).to_contain_text("Close at six.")
            p.locator("#workspace").get_by_text("Undo",exact=True).click()
            expect(p.locator("#workspace .new")).to_have_count(0)
            menu.select_option("Slide 3")
            p.get_by_text("Move earlier",exact=True).click()
            expect(menu.locator("option").nth(1)).to_contain_text("Slide 3")
            p.get_by_text("Save copy",exact=True).click()
            expect(p.locator("#previewModalName")).to_contain_text("v2.pptx")
            p.locator("#editArtifact").click()
            menu.select_option("Slide 2")
            expect(p.locator("#workspace textarea").first).to_be_visible()
            self.assertIn("Close at five.",p.locator("#workspace textarea").evaluate_all("els => els.map(e=>e.value)"))

    def test_workspace_sheet_and_long_text(self):
        from tools import office
        from unittest.mock import patch
        name = "grid.xlsx"
        (config.OUTPUT_DIR/name).write_bytes(office.template("xlsx","Budget",[],
            [["Label","Room","Pencils","Paper","Ink","Water","Seats"],["First floor",2,4,8,2,9,25]]))
        with patch.object(main.office_render,"manifest",return_value=None):
            self.page.evaluate("name => openFilePreview(null,'xlsx',name)",name)
            self.page.locator("#editArtifact").click()
            grid = self.page.locator(".sheet-editor")
            expect(grid.locator("textarea")).to_have_count(14)
            command=self.page.get_by_label("Describe an edit")
            command.fill("Increase cell B2 by 25%")
            command.press("Enter")
            expect(grid.locator("textarea").nth(8)).to_have_value("2.5")
            self.page.locator("#workspace").get_by_text("Undo",exact=True).click()
            expect(grid.locator("textarea").nth(8)).to_have_value("2")
            command.fill("Set B2 to 2")
            command.press("Enter")
            grid.locator("textarea").nth(8).focus()
            self.page.evaluate("navigator.clipboard.writeText('13\\t14')")
            self.page.keyboard.press("Control+v")
            expect(grid.locator("textarea").nth(9)).to_have_value("14")
            self.page.locator("#workspace").get_by_text("Undo",exact=True).click()
            expect(grid.locator("textarea").nth(9)).to_have_value("4")
            value = grid.locator("textarea").last
            value.fill("28")
            self.assertEqual(value.input_value(),"28")
            self.assertTrue(grid.evaluate("g => g.scrollWidth > g.clientWidth"))
            self.page.get_by_text("Save copy",exact=True).click()
            expect(self.page.locator("#previewModalName")).to_contain_text("v2.xlsx")
            self.page.locator("#editArtifact").click()
            expect(grid.locator("textarea").last).to_have_value("28")

    def test_workspace_copy_compare_and_live_html(self):
        page = self.page
        name = 'workspace_sample.html'
        path = config.OUTPUT_DIR / name
        path.write_text("<p>Original</p>")
        page.evaluate("name => openFilePreview(null,'html',name)",name)
        page.locator("#editArtifact").click()
        editor = page.locator("#workspace textarea")
        expect(editor).to_have_value("<p>Original</p>")
        editor.fill("<p>Updated</p>")
        actions = page.locator("#workspace")
        actions.get_by_text("Undo",exact=True).click()
        expect(editor).to_have_value("<p>Original</p>")
        actions.get_by_text("Redo",exact=True).click()
        actions.get_by_text("Compare",exact=True).click()
        expect(actions.locator(".old")).to_contain_text("Original")
        expect(actions.locator(".new")).to_contain_text("Updated")
        actions.get_by_text("Live HTML",exact=True).click()
        expect(page.frame_locator("#workspace iframe").locator("p")).to_have_text("Updated")
        expect(actions.locator("iframe")).to_have_attribute("sandbox","allow-scripts")
        actions.get_by_text("Save copy",exact=True).click()
        expect(page.locator("#previewModalName")).to_contain_text("v2.html")
        expect(page.frame_locator("#previewModalBody iframe").locator("p")).to_have_text("Updated")
        self.assertEqual(path.read_text(),"<p>Original</p>")
        page.locator("#editArtifact").click()
        actions.locator("select").select_option(name)
        expect(page.frame_locator("#previewModalBody iframe").locator("p")).to_have_text("Original")

    def test_continue_interrupted_reply_over_socket(self):
        import agent
        from types import SimpleNamespace as NS
        from unittest.mock import AsyncMock
        class Stream:
            async def close(self): pass
            async def __aiter__(self):
                yield NS(choices=[NS(delta=NS(content="The library opens on Saturday at nine.",tool_calls=None),
                                     finish_reason="stop")],usage=None)
        create = AsyncMock(return_value=Stream())
        client = NS(chat=NS(completions=NS(create=create)))
        items = [{"role":"user","content":"When does the library open?","id":"question"},
                 {"role":"assistant","content":"The library opens on Saturday","id":"answer","interrupted":True}]
        path = config.CONVERSATIONS_DIR / "continue_test.json"
        path.write_text(json.dumps(items))
        with patch.object(agent,"client",client), patch.object(main,"process_message",agent.process_message):
            self.page.evaluate("loadConversation('continue_test')")
            button = self.page.get_by_role("button",name="Continue reply")
            button.click()
            expect(button).to_have_count(0)
            expect(self.page.locator(".msg-ai .msg-body")).to_have_text("The library opens on Saturday at nine.")
            self.assertNotIn("tools",create.await_args.kwargs)
            saved = json.loads(path.read_text())
            self.assertEqual(len(saved),2)
            self.assertEqual(saved[-1]["id"],"answer")
            self.assertNotIn("interrupted",saved[-1])

    def test_browser_session_and_real_chat_socket(self):
        self.assertEqual(self.page.url, self.host + "/")
        cookie = next(c for c in self.ctx.cookies() if c["name"] == local_session.COOKIE)
        self.assertTrue(cookie["httpOnly"])
        self.assertEqual(cookie["sameSite"], "Strict")
        self.assertNotIn(local_session.COOKIE, self.page.evaluate("document.cookie"))
        self.assertNotIn(local_session.PAIRING_CODE, self.page.content())
        result = self.page.evaluate("""() => new Promise(resolve => {
            state.ws.addEventListener('message', e => resolve(JSON.parse(e.data)), {once:true});
            state.ws.send(JSON.stringify({type:'new_chat'}));
        })""")
        self.assertEqual(result["type"], "new_chat")
        self.page.reload()
        expect(self.page.locator("body")).to_have_class(re.compile(r"\bloaded\b"))
        self.ctx.clear_cookies()
        self.page.reload()
        expect(self.page.get_by_label("Pairing code")).to_be_visible()

    def test_slash_picker_enter_does_not_dispatch_a_request(self):
        sent = []
        self.page.on("websocket", lambda ws: ws.on("framesent", lambda frame: sent.append(frame)))
        self.page.reload()
        self.page.wait_for_function("window.document.body?.classList.contains('loaded') && state.ws?.readyState === 1")
        message = self.page.locator("#input")
        message.fill("/gen")
        expect(self.page.locator(".slash-item.active .slash-name")).to_have_text("/generate_pdf")
        message.press("Enter")
        expect(message).to_have_value("/generate_pdf ")
        expect(self.page.locator(".msg-user")).to_have_count(0)
        self.assertFalse(sent)

    def test_saved_drafts_rename_and_delete_stay_in_sync(self):
        for name in ("first", "second"):
            (config.CONVERSATIONS_DIR / (name + ".json")).write_text(json.dumps([
                {"role": "user", "content": name}
            ]))
        self.page.evaluate("fetchConversations()")
        self.page.evaluate("loadConversation('first')")
        message = self.page.locator("#input")
        message.fill("draft for first")
        self.page.locator("#newChatBtn").click()
        expect(message).to_have_value("")
        expect(self.page.locator(".conversation-item.active")).to_have_count(0)
        self.page.evaluate("loadConversation('second')")
        message.fill("draft for second")
        self.page.evaluate("loadConversation('first')")
        expect(message).to_have_value("draft for first")
        row = self.page.locator(".conversation-item.active")
        row.hover()
        self.page.once("dialog", lambda dialog: dialog.accept("Renamed"))
        row.locator('button[title="Rename"]').click()
        expect(self.page.locator("#threadTitle")).to_have_text("Renamed")
        row.hover()
        self.page.once("dialog", lambda dialog: dialog.accept())
        row.locator('button[title="Delete"]').click()
        expect(self.page.locator(".conv-title")).to_have_text(["second..."])
        expect(message).to_have_value("")
        self.page.locator(".conversation-item").click()
        expect(message).to_have_value("draft for second")

    def test_app_preview_and_archive_both_survive_reload(self):
        files = {"file": "sample.zip", "file_type": "zip", "preview_file": "sample.html"}
        (config.CONVERSATIONS_DIR / "app.json").write_text(json.dumps([
            {"role": "user", "content": "Make an app"},
            {"role": "tool", "content": json.dumps(files)},
            {"role": "assistant", "content": "Your app is ready."},
        ]))
        self.page.reload()
        expect(self.page.locator(".file-card .file-name")).to_have_text(["sample.html", "sample.zip"])
        expect(self.page.locator(".file-card a").last).to_have_attribute("href", "/api/download/sample.zip")

    def event(self, **event):
        self.page.evaluate("data => handleWebSocketMessage({data: JSON.stringify(data)})", event)

    def test_conversation_map_preview_jump_bookmarks_and_keyboard(self):
        p = self.page
        p.set_viewport_size({"width":1350,"height":800})
        items = []
        for index in range(20):
            items.append({"role":"user", "content":f"Review topic {index}", "id":f"prompt-{index}"})
            items.append({"role":"assistant", "content":f"## Notes for {index}\n\n" + "A paragraph of advice.\n\n"*7})
        (config.CONVERSATIONS_DIR/"agenda.json").write_text(json.dumps(items))
        p.evaluate("loadConversation('agenda')")
        ticks = p.locator(".turn-tick")
        expect(ticks).to_have_count(20)
        expect(ticks.last).to_have_attribute("aria-current","true")
        ticks.nth(5).hover()
        expect(p.locator("#turnPrompt")).to_have_text("Review topic 5")
        expect(p.locator("#turnAnswer")).to_contain_text("Notes for 5")
        p.locator("#markTurn").click()
        expect(ticks.nth(5)).to_have_class(re.compile("marked"))
        p.locator("#jumpToTurn").click()
        expect(p.locator("#turnPeek")).to_be_hidden()
        self.assertAlmostEqual(p.locator(".msg-user").nth(5).bounding_box()["y"],
                               p.locator("#stage").bounding_box()["y"]+18, delta=2)
        p.keyboard.press("ArrowUp")
        expect(p.locator("#turnPrompt")).to_have_text("Review topic 4")
        p.keyboard.press("Enter")
        expect(ticks.nth(4)).to_have_attribute("aria-current","true")
        p.keyboard.press("Home")
        p.keyboard.press("Enter")
        expect(ticks.first).to_have_attribute("aria-current","true")
        p.locator("#jump").click()
        expect(ticks.last).to_have_attribute("aria-current","true")
        p.reload()
        expect(ticks.nth(5)).to_have_class(re.compile("marked"))
        ticks.nth(5).hover()
        p.locator("#markTurn").click()
        expect(ticks.nth(5)).not_to_have_class(re.compile("marked"))
        p.locator("#newChatBtn").click()
        expect(p.locator("#turnMap")).to_be_hidden()
        expect(ticks).to_have_count(0)

    def test_turn_map_long_mobile_chat_and_stream(self):
        p = self.page
        p.set_viewport_size({"width":360,"height":640})
        items = [{"role":"user","content":f"Topic {i}"} for i in range(85)]
        (config.CONVERSATIONS_DIR/"longchat.json").write_text(json.dumps(items))
        p.evaluate("loadConversation('longchat')")
        ticks = p.locator(".turn-tick")
        expect(ticks.last).to_be_in_viewport()
        p.evaluate("() => {state.isStreaming=true;handleToken('Fresh answer')}")
        expect(p.locator(".md-content")).to_have_text("Fresh answer")
        ticks.last.hover()
        expect(p.locator("#turnAnswer")).to_have_text("Fresh answer")
        p.evaluate("handleToken(' updated')")
        expect(p.locator("#turnAnswer")).to_have_text("Fresh answer updated")
        self.assertLess(p.locator("#turnPeek").bounding_box()["y"] + p.locator("#turnPeek").bounding_box()["height"],
                        p.locator(".dock").bounding_box()["y"])
        ticks.last.click()
        p.keyboard.press("Home")
        expect(ticks.first).to_be_focused()
        p.keyboard.press("Enter")
        expect(ticks.first).to_have_attribute("aria-current","true")
        self.assertLess(p.locator("#stage").evaluate("el=>el.scrollTop"), 20)
        self.assertEqual(p.evaluate("document.documentElement.scrollWidth"),360)
        ticks.nth(3).tap()
        expect(p.locator("#turnPeek")).to_be_visible()
        expect(p.locator("#turnPrompt")).to_have_text("Topic 3")
        p.locator("#jumpToTurn").tap()
        expect(ticks.nth(3)).to_have_attribute("aria-current","true")

    def panel_fixture(self):
        """Exercise the real top-level Brave page while serving only an offline test site."""
        from contextlib import asynccontextmanager
        launch = main.side_browser.new_page
        requested = []
        closed = threading.Event()

        @asynccontextmanager
        async def isolated(width,height):
            async with launch(width,height) as page:
                async def content(route):
                    url = route.request.url
                    if url.endswith("favicon.ico"):
                        return await route.abort()
                    requested.append(url)
                    html = """<!doctype html><meta charset=utf-8>
                        <body style="margin:0;height:2500px;background:#1268be">
                        <input style="position:absolute;top:6px;left:6px;width:195px;height:40px"
                            onkeydown="if(event.key=='Enter')location.href='/search?q='+this.value">
                        <a href="/next" style="position:absolute;top:60px;left:0;display:block;width:200px;height:40px">Read more</a>
                        <div style="background:#fcbe11;position:absolute;top:120px;left:0;height:60px;width:200px">Webpage marker PRIVATE_391</div>
                        <script>document.body.dataset.ready='yes'</script></body>"""
                    await route.fulfill(content_type="text/html",headers={"X-Frame-Options":"DENY",
                        "Content-Security-Policy":"frame-ancestors 'none'"},body=html)
                await page.context.route("**/*",content)
                try:
                    yield page
                finally:
                    closed.set()

        self.enterContext(patch.object(main.side_browser, "new_page", isolated))
        self.page.set_default_timeout(15000)
        return requested, closed

    def wait_for_site(self):
        self.page.wait_for_function("""() => {
            const c = document.querySelector('#browserViewport');
            if (!c.offsetWidth || c.height<200) return false;
            const [r,g,b] = c.getContext('2d').getImageData(25,156,1,1).data;
            return r>210 && g>130 && b<60;
        }""", timeout=22000)

    def test_open_source_and_navigate_side_browser(self):
        page = self.page
        requests, closed = self.panel_fixture()
        self.event(type="token", content=ANSWER)
        self.event(type="done")
        link = page.locator(".md-content a")
        link.hover()
        self.assertFalse(requests)
        link.click()
        self.wait_for_site()
        expect(page.locator("#browserViews,#browserLive,#browserReader,#askPage,#pageChip")).to_have_count(0)
        expect(page.locator("#browserAddress")).to_have_value("https://example.org/")
        expect(page.locator("#previewModal iframe")).to_have_count(0)
        expect(page.locator("#input")).to_be_enabled()
        expect(page.locator("#downloadModalBtn")).to_be_hidden()
        canvas = page.locator("#browserViewport")
        canvas.click(position={"x":35,"y":77})
        expect(page.locator("#browserAddress")).to_have_value("https://example.org/next")
        expect(page.locator("#browserExternal")).to_have_attribute("href","https://example.org/next")
        page.locator("#browserBack").click()
        expect(page.locator("#browserAddress")).to_have_value("https://example.org/")
        page.locator("#browserForward").click()
        expect(page.locator("#browserAddress")).to_have_value("https://example.org/next")
        canvas.click(position={"x":33,"y":25})
        page.keyboard.type("map")
        page.keyboard.press("Enter")
        expect(page.locator("#browserAddress")).to_have_value("https://example.org/search?q=map")
        page.locator("#browserReload").click()
        page.wait_for_timeout(650)
        self.assertGreaterEqual(requests.count("https://example.org/search?q=map"),2)
        page.locator("#previewSplitter").press("ArrowLeft")
        page.wait_for_function("() => browserViewport.width===browserViewport.clientWidth")
        canvas.hover()
        page.mouse.wheel(0,450)
        page.wait_for_function("() => browserViewport.getContext('2d').getImageData(25,156,1,1).data[2]>135")
        page.locator(".md-content .preview-btn").click()
        expect(page.locator("#browserToolbar")).to_be_hidden()
        self.check_interactive_frame()
        self.assertTrue(closed.wait(5))

    def test_panel_zoom_and_fractional_display_scaling(self):
        p = self.page
        requests, _ = self.panel_fixture()
        dev = self.ctx.new_cdp_session(p)
        def density(dpr):
            dev.send("Emulation.setDeviceMetricsOverride", {"width":1440,"height":820,
                                                            "deviceScaleFactor":dpr,"mobile":False})
        def check_view(zoom):
            p.wait_for_function("""zoom => {
                const c = document.querySelector('#browserViewport'), r = c.getBoundingClientRect();
                const d = devicePixelRatio;
                if (c.hidden || c.width !== Math.round(r.right*d)-Math.round(r.left*d)
                    || c.height !== Math.round(r.bottom*d)-Math.round(r.top*d)) return false;
                const ctx = c.getContext('2d'), scale = d*zoom/100;
                // The screencast compositor can shift RGB channels by a few levels.
                const color = x => ctx.getImageData(Math.round(x*scale),Math.round(166*scale),1,1).data;
                return color(195)[0] > 240 && color(195)[2] < 30 &&
                       color(205)[0] < 30 && color(205)[2] > 180;
            }""",arg=zoom,timeout=18000)
            expect(p.locator("#browserZoomReset")).to_have_text(f"{zoom}%")
        density(1.25)
        p.locator("#openBrowser").click()
        p.locator("#browserAddress").fill("example.org")
        p.locator("#browserAddress").press("Enter")
        check_view(100)
        width=p.locator("#chatPane").bounding_box()["width"]
        p.locator("#browserZoomOut").click()
        check_view(90)
        p.locator("#browserZoomReset").click()
        check_view(100)
        for zoom in (110,125):
            p.locator("#browserZoomIn").click()
            check_view(zoom)
        self.assertEqual(p.locator("#chatPane").bounding_box()["width"],width)
        self.assertEqual(requests.count("https://example.org/"),1)
        canvas=p.locator("#browserViewport")
        canvas.click(position={"x":230,"y":90})
        expect(p.locator("#browserAddress")).to_have_value("https://example.org/next")
        p.locator("#previewSplitter").press("ArrowLeft")
        p.wait_for_timeout(200)
        check_view(125)
        density(2)
        check_view(125)
        p.locator("#browserZoomReset").click()
        check_view(100)
        canvas.click(position={"x":166,"y":26})
        p.keyboard.type("zoom")
        p.keyboard.press("Enter")
        expect(p.locator("#browserAddress")).to_have_value("https://example.org/search?q=zoom")
        check_view(100)
        canvas.hover()
        p.mouse.wheel(0,360)
        p.wait_for_function("() => browserViewport.getContext('2d').getImageData(40,330,1,1).data[2]>170")
        p.locator("#closeModalBtn").click()

    def test_browsing_keeps_chat_and_editor_separate(self):
        from types import SimpleNamespace as NS
        from unittest.mock import AsyncMock
        from test_turn_plan import stream
        import agent
        p = self.page
        self.panel_fixture()
        create = AsyncMock(side_effect=[stream("I see your code."),stream("New topic.")])
        fixture = [{"role":"user", "content":"See example.org/classes"},
                   {"role":"assistant", "content":"Visit [the schedule](example.org/classes)."}]
        (config.CONVERSATIONS_DIR/"classes.json").write_text(json.dumps(fixture))
        p.evaluate("loadConversation('classes')")
        expect(p.locator(".md-content a")).to_have_attribute("href","https://example.org/classes")
        p.evaluate("openFilePreview(null,'js','sample.js','const tax = 9;')")
        p.locator("#editArtifact").click()
        editor = p.locator("#workspace textarea").first
        editor.fill("const tax = 18;")
        p.locator("#askArtifact").click()
        expect(p.locator("#artifactChip")).to_contain_text("sample.js")
        p.locator("#input").fill("Explain my code")
        p.locator(".bubble a").click()
        self.wait_for_site()
        expect(p.locator("#input")).to_have_value("Explain my code")
        expect(p.locator("#artifactChip")).to_contain_text("sample.js")
        with patch.object(agent,"client",NS(chat=NS(completions=NS(create=create)))), \
                patch.object(main,"process_message",agent.process_message):
            p.locator("#input").press("Enter")
            expect(p.locator(".msg-ai").last).to_contain_text("I see your code.")
            expect(p.locator("#browserViewport")).to_be_visible()
            message = create.await_args_list[0].kwargs["messages"][-1]["content"]
            self.assertIn("const tax = 18;", message)
            self.assertNotIn("PRIVATE_391",str(create.await_args))
            self.assertNotIn("https://example.org/classes", message)
            self.assertNotIn("tools",create.await_args.kwargs)
            p.locator("#removeArtifact").click()
            p.locator("#input").fill("What is next?")
            p.locator("#input").press("Enter")
            expect(p.locator(".msg-ai").last).to_contain_text("New topic.")
            self.assertNotIn("PRIVATE_391",str(create.await_args))
            self.assertNotIn("const tax = 18;",str(create.await_args))
        p.locator("#closeModalBtn").click()
        expect(editor).to_have_value("const tax = 18;")
        expect(p.locator("#browserToolbar")).to_be_hidden()
        p.locator("#closeModalBtn").click()
        expect(p.locator("#previewModal")).to_be_hidden()
        chat = (config.CONVERSATIONS_DIR/"classes.json").read_text()
        self.assertNotIn("PRIVATE_391",chat)
        self.assertNotIn('"page_context"',chat)

    def test_side_browser_phone_errors_and_close(self):
        page = self.page
        reads, closed = self.panel_fixture()
        page.set_viewport_size({"width":360,"height":640})
        page.locator("#openBrowser").click()
        field = page.locator("#browserAddress")
        expect(field).to_be_focused()
        for value in ("javascript:alert(1)", "http://localhost/", "https://user:pw@example.org/"):
            field.fill(value)
            field.press("Enter")
            self.assertTrue(field.evaluate("el => !el.validity.valid"))
        self.assertFalse(reads)
        field.fill("example.org")
        field.press("Enter")
        self.wait_for_site()
        self.assertTrue(page.locator("#previewModal").evaluate("el=>el.scrollWidth<=el.clientWidth"))
        page.locator("#browserZoomOut").click()
        expect(page.locator("#browserZoomReset")).to_have_text("90%")
        self.assertTrue(page.locator("#browserZoom").evaluate("el=>el.getBoundingClientRect().right<=innerWidth"))
        page.locator("#closeModalBtn").click()
        expect(page.locator("#openBrowser")).to_be_focused()
        expect(field).to_have_value("")
        expect(page.locator("#browserSurface")).to_be_hidden()
        self.assertTrue(closed.wait(5))
        page.locator("#openBrowser").click()
        expect(page.locator("#browserZoomReset")).to_have_text("90%")
        page.locator("#browserZoomReset").click()
        expect(page.locator("#browserZoomReset")).to_have_text("100%")
        page.locator("#closeModalBtn").click()

    def test_browser_does_not_attach_or_block_messages(self):
        from types import SimpleNamespace as NS
        from unittest.mock import AsyncMock
        from test_turn_plan import stream
        import agent
        self.panel_fixture()
        p = self.page
        create = AsyncMock(return_value=stream("Answer about a file"))
        with patch.object(agent, "client",NS(chat=NS(completions=NS(create=create)))), \
                patch.object(main,"process_message",agent.process_message):
            p.locator("#openBrowser").click()
            p.locator("#browserAddress").fill("example.org")
            p.locator("#browserAddress").press("Enter")
            expect(p.locator("#input")).to_have_attribute("placeholder","Ask anything")
            expect(p.locator("#btnSend")).to_be_enabled()
            p.locator("#input").fill("How do I edit a document?")
            p.locator("#input").press("Enter")
            expect(p.locator(".msg-ai").last).to_contain_text("Answer about a file")
            self.wait_for_site()
            self.assertEqual(create.await_args.kwargs["messages"][-1]["content"],"How do I edit a document?")
            self.assertNotIn("example.org",str(create.await_args))
            self.assertNotIn("PRIVATE_391",str(create.await_args))
            p.keyboard.press("Escape")
            expect(p.locator("#previewModal")).to_be_hidden()

    def test_stream_long_response_flushes_last_frame(self):
        result = self.page.evaluate("""async () => {
            const original = renderMarkdownSafely;
            let count = 0;
            renderMarkdownSafely = (...args) => { count++; return original(...args); };
            state.isStreaming = true;
            handleToken('Opening sentence. '.repeat(300));
            await new Promise(requestAnimationFrame);
            for(let i=0;i<50;i++) handleToken('New sentence. ');
            handleToken('**Last word**');
            handleDone();
            await new Promise(r=>setTimeout(r,130));
            renderMarkdownSafely=original;
            return [count,document.querySelector('.msg-body strong')?.textContent,
                    renderTimer===null && renderRAF===null];
        }""")
        self.assertEqual(result,[2,"Last word",True])

    def test_stream_formatting_code_copy_and_interactive_preview(self):
        self.event(type="token", content=ANSWER)
        self.event(type="done")
        md = self.page.locator(".md-content")
        expect(md.locator("strong")).to_have_text("Verified")
        expect(md.locator("table td")).to_have_count(2)
        expect(md.locator("a")).to_have_count(1)
        expect(md.locator("aside,iframe,script")).to_have_count(0)
        expect(md.locator("pre code")).to_have_text(APP)
        md.get_by_text("Copy", exact=True).click()
        self.page.wait_for_function("async value => (await navigator.clipboard.readText()) === value", arg=APP)
        md.get_by_text("Preview", exact=True).click()
        self.check_interactive_frame()
        self.page.locator("#closeModalBtn").click()
        expect(self.page.locator("#previewModalBody iframe")).to_have_count(0)

    def check_interactive_frame(self):
        frame = self.page.frame_locator("#previewModalBody iframe")
        button = frame.get_by_role("button", name="0")
        button.click()
        expect(frame.get_by_role("button", name="1")).to_be_visible()
        actual = self.page.locator("#previewModalBody iframe").element_handle().content_frame()
        self.assertEqual(actual.evaluate("self.origin"), "null")
        for expression in ("parent.document.title", "localStorage.length"):
            self.assertEqual(actual.evaluate("() => {try {" + expression +
                                             "; return 'readable'} catch(e) {return e.name}}"), "SecurityError")

    def test_file_card_preview_uses_managed_file(self):
        (config.OUTPUT_DIR / "counter.html").write_text(APP)
        self.event(type="file_generated", name="counter.html", url="invalid-scheme:ignored", file_type="html")
        card = self.page.locator(".file-card")
        expect(card.locator("a")).to_have_attribute("href", "/api/download/counter.html")
        card.get_by_text("Preview").click()
        self.check_interactive_frame()

    def test_history_and_status_escape_markup(self):
        fixture = [{"role": "assistant", "content": ANSWER}]
        (config.CONVERSATIONS_DIR / "saved.json").write_text(json.dumps(fixture))
        self.page.evaluate("loadConversation('saved')")
        expect(self.page.locator(".md-content strong")).to_have_text("Verified")
        expect(self.page.locator(".md-content aside")).to_have_count(0)
        self.event(type="activity", activity={"status":"running", "elapsed_ms":10, "steps":[
            {"label":"<b>tool</b>", "status":"running", "details":["<b>status</b>"]}]})
        expect(self.page.locator(".activity b")).to_have_count(0)
        expect(self.page.locator(".activity-action")).to_have_text("<b>tool</b>")
        expect(self.page.locator(".activity-detail")).to_have_text("<b>status</b>")
        self.page.evaluate("toast('<b>notice</b>')")
        expect(self.page.locator(".toast").last).to_have_text("<b>notice</b>")

    def test_runtime_settings_mobile_persistence_and_dispatch(self):
        page = self.page
        page.set_viewport_size({"width": 360, "height": 640})
        panel = page.locator("#settingsPanel")
        with patch.object(config, "NEMOTRON_API_KEY", "server-only-secret"):
            page.get_by_role("button", name="Runtime settings").click()
            expect(panel).to_be_visible()
            expect(page.locator("#runtimeKey")).to_have_text("Configured")
            self.assertNotIn("server-only-secret", page.content())
            page.locator("#checkRuntime").click()
            expect(page.locator("#runtimeStatus")).to_have_text("Local server ready")
        self.assertTrue(panel.evaluate("el => el.scrollWidth <= el.clientWidth && el.getBoundingClientRect().right <= innerWidth"))
        page.locator("#runtimeMode").select_option("Precise")
        expect(page.locator("#temperatureValue")).to_have_text("0.10")
        page.locator("#temperature").press("ArrowRight")
        expect(page.locator("#temperatureValue")).to_have_text("0.15")
        page.locator("#showActivity").uncheck()
        expect(page.locator("#collapseActivity")).to_be_disabled()
        page.locator("#ambientBackground").uncheck()
        page.keyboard.press("Escape")
        expect(panel).to_be_hidden()
        page.reload()
        page.wait_for_function("document.body?.classList.contains('loaded') && state.ws?.readyState === WebSocket.OPEN")
        expect(page.locator("#modeText")).to_have_text("Precise")
        expect(page.locator(".orbit-art")).to_be_hidden()
        page.evaluate("state.ws.send = text => window.sent = JSON.parse(text)")
        page.locator("#input").fill("Hello")
        page.locator("#btnSend").click()
        self.assertEqual(page.evaluate("sent.temperature"), 0.15)
        self.assertEqual(page.evaluate("sent.mode"), "Precise")
        self.event(type="token", content="Hello!")
        self.event(type="done")
        expect(page.locator(".activity")).to_have_count(0)
        page.locator("#settingsButton").click()
        page.locator("#resetSettings").click()
        expect(page.locator("#temperatureValue")).to_have_text("0.50")
        expect(page.locator("#showActivity")).to_be_checked()
        expect(page.locator("#modeText")).to_have_text("Balanced")

    def test_power_menu_stops_two_tabs_and_preserves_drafts(self):
        import asyncio
        import history
        async def wait_for_cancel(_, cid, run, mode):
            await run.send_json({"type":"token","content":"Partial reply"})
            await asyncio.Event().wait()

        page = self.page
        second = self.ctx.new_page()
        second.goto(self.host)
        second.wait_for_function("state.ws?.readyState === WebSocket.OPEN")
        second.set_viewport_size({"width":360,"height":710})
        with patch.object(main,"process_message",wait_for_cancel):
            for tab in (page, second):
                tab.locator("#input").fill("Test cancellation")
                tab.locator("#btnSend").click()
                tab.wait_for_function("state.currentResponseText==='Partial reply'")
            self.assertEqual(len(history.active),2)
            second.locator("#powerButton").click()
            expect(second.locator("#powerPanel")).to_be_visible()
            self.assertLessEqual(second.locator("#powerPanel").bounding_box()["width"],360)
            second.keyboard.press("Escape")
            expect(second.locator("#powerPanel")).not_to_be_visible()
            self.assertEqual(len(history.active),2)
            page.locator("#powerButton").click()
            page.get_by_role("button",name="Stop all tasks",exact=True).click()
            for tab in (page, second):
                tab.wait_for_function("!state.isStreaming && state.ws.readyState===WebSocket.OPEN")
                expect(tab.locator(".md-content").first).to_contain_text("Partial reply")
            self.assertFalse(history.active)
            second.locator("#input").fill("Keep this draft")
            second.locator("#powerButton").click()
            second.locator("#stopAllTasks").click()
            expect(second.locator("#powerButton")).to_be_enabled()
            expect(second.locator("#input")).to_have_value("Keep this draft")
            page.locator("#input").fill("Run again")
            page.locator("#btnSend").click()
            page.wait_for_function("state.currentResponseText==='Partial reply'")
            from unittest.mock import Mock
            exit_server=Mock()
            with patch.object(main.app.state, "request_exit", exit_server, create=True):
                try:
                    second.locator("#powerButton").click()
                    second.get_by_role("button",name="Shut down OpenChat",exact=True).click()
                    for tab in (page,second):
                        expect(tab.locator("#shutdownNotice")).to_be_visible()
                        self.assertTrue(tab.evaluate("Power.offline && !state.isStreaming"))
                    expect(second.locator("#powerButton")).to_be_enabled()
                    exit_server.assert_called_once_with()
                    self.assertFalse(history.active)
                    self.assertFalse(second.evaluate("document.documentElement.scrollWidth>360"))
                finally:
                    main.power.stopping=False

    def test_stop_failure_and_previous_server_events(self):
        page = self.page
        log = page.locator(".activity")
        self.event(type="thinking_token", content="private reasoning")
        expect(log).to_have_count(0)
        self.event(type="tool_start", name="web_search", args={"query":"private"}, id="1")
        self.event(type="tool_result", name="web_search", result={"results":[{}, {}]}, id="1")
        self.event(type="tool_start", name="run_code", args={"code":"private"}, id="2")
        self.event(type="tool_result", name="run_code", result={"exit_code":1,"error":"private"}, id="2")
        self.event(type="tool_start", name="deep_search", args={}, id="3")
        self.event(type="stopped")
        expect(log.locator("summary")).to_contain_text("Stopped after")
        expect(log.locator(".activity-warning")).to_have_text("1 failed")
        log.locator("summary").click()
        expect(log).to_contain_text("2 results")
        expect(log).to_contain_text("Exit code 1")
        expect(log).to_contain_text("interrupted")
        self.assertNotIn("private", page.locator("#thread").inner_text())

    def test_pdf_followup_shows_visible_activity_during_slow_model(self):
        import agent
        import asyncio
        from types import SimpleNamespace as NS
        from unittest.mock import AsyncMock
        page = self.page
        page.set_viewport_size({"width":390, "height":720})
        previous = [{"role":"user", "content":"Prepare a travel PDF",
                     "activity":{"status":"done","elapsed_ms":5000,"steps":[
                         {"tool":"generate_pdf","label":"Created PDF","status":"done","style":"travel"}]}},
                    {"role":"assistant", "content":"Some earlier text.\n\n" * 40}]
        (config.CONVERSATIONS_DIR / "prior.json").write_text(json.dumps(previous))
        page.evaluate("loadConversation('prior')")
        release = threading.Event()
        async def create(**kwargs):
            await asyncio.to_thread(release.wait, 15)
            return Stream()

        class Stream:
            async def close(self):
                pass
            async def __aiter__(self):
                yield NS(choices=[NS(delta=NS(content="Done", tool_calls=None), finish_reason="stop")])

        client = NS(chat=NS(completions=NS(create=create)))
        with patch.object(agent,"client",client), patch.object(main,"process_message",agent.process_message):
            page.locator("#input").fill("generate")
            try:
                immediate = page.evaluate("""() => {
                    sendMessage();
                    const row = document.querySelector('.activity-waiting .activity-action');
                    return row && row.getBoundingClientRect().height > 0;
                }""")
                self.assertTrue(immediate)
                log = page.locator(".activity-waiting")
                expect(log.locator(".activity-action")).to_have_text("Preparing PDF request")
                expect(log.locator(".activity-detail")).to_have_text("Travel style selected")
                for elapsed in (0, 10000):
                    if elapsed:
                        page.wait_for_timeout(elapsed)
                    expect(log.locator(".activity-action")).to_be_in_viewport(ratio=1)
                    self.assertTrue(log.evaluate("el => el.getBoundingClientRect().bottom < document.querySelector('#dock').getBoundingClientRect().top"))
                self.assertGreaterEqual(float(log.locator(".activity-time").inner_text().rstrip('s')), 10)
            finally:
                release.set()
            expect(page.locator(".activity-waiting")).to_have_count(0)
            expect(page.locator(".md-content").last).to_have_text("Done")
            expect(page.locator(".regen-msg-btn").last).to_be_visible()

    def test_pdf_activity_starts_before_model_and_only_final_version_appears(self):
        import agent
        import asyncio
        from types import SimpleNamespace as NS
        from unittest.mock import AsyncMock
        page = self.page
        release = threading.Event()
        finish = threading.Event()
        calls = []

        class Stream:
            def __init__(self, version):
                self.version = version

            async def close(self):
                pass

            async def __aiter__(self):
                if self.version == "draft":
                    await asyncio.to_thread(release.wait, 8)
                if self.version:
                    args = json.dumps({"html_content": "<h1>Sample</h1>", "filename": self.version})
                    call = NS(index=0, id=self.version, function=NS(name="generate_pdf", arguments=args))
                    yield NS(choices=[NS(delta=NS(content=None, tool_calls=[call]), finish_reason="tool_calls")])
                else:
                    await asyncio.to_thread(finish.wait, 8)
                    delta = NS(content="The corrected guide is attached.", tool_calls=None)
                    yield NS(choices=[NS(delta=delta, finish_reason="stop")])

        async def generate(filename, **kwargs):
            calls.append(filename)
            if filename == "draft":
                return {"error":"The page clips text."}
            (config.OUTPUT_DIR / (filename+".pdf")).write_bytes(b"%PDF-stub")
            return {"file": filename+".pdf", "file_type": "pdf", "pages":1}

        create = AsyncMock(side_effect=[Stream("draft"), Stream("finished"), Stream(None)])
        client = NS(chat=NS(completions=NS(create=create)))
        with patch.object(agent,"client",client), patch.object(main,"process_message",agent.process_message), \
                patch.dict(agent.TOOL_EXECUTORS, generate_pdf=generate):
            page.evaluate("""() => {
                window.pdfEvents = [];
                state.ws.addEventListener('message', e => {
                    const data = JSON.parse(e.data);
                    if (data.type === 'file_generated') window.pdfEvents.push(data.name);
                });
            }""")
            page.locator("#input").fill("/pdf A one-page guide")
            try:
                immediate = page.evaluate("() => { sendMessage(); return Promise.resolve().then(() => !!document.querySelector('.activity-waiting')); }")
                self.assertTrue(immediate)
                expect(page.locator(".activity-action")).to_have_text("Preparing PDF")
                expect(page.locator(".file-card")).to_have_count(0)
                release.set()
                expect(page.locator(".activity-step[data-status=failed]")).to_have_count(1)
                expect(page.locator(".activity-step[data-status=done]")).to_have_count(1)
                expect(page.locator(".file-card")).to_have_count(0)
            finally:
                release.set()
                finish.set()
            expect(page.locator(".regen-msg-btn")).to_be_visible()
            self.assertEqual(calls, ["draft", "finished"])
            self.assertEqual([p.name for p in config.OUTPUT_DIR.glob("*.pdf")], ["finished.pdf"])
            self.assertEqual(page.evaluate("pdfEvents"), ["finished.pdf"])
            for reload in (False, True):
                if reload:
                    page.reload()
                expect(page.locator(".file-name")).to_have_text(["finished.pdf"])
                expect(page.locator(".activity-waiting")).to_have_count(0)
                expect(page.locator(".file-card a")).to_have_attribute("href","/api/download/finished.pdf")

    def test_pdf_revision_live_before_render_and_one_real_download(self):
        import agent, asyncio
        from types import SimpleNamespace as NS
        from unittest.mock import AsyncMock
        from test_hosted_images import photo
        from test_turn_plan import stream
        from tools import image_generator
        from pypdf import PdfReader
        page = self.page
        plan, drafting, artwork = threading.Event(), threading.Event(), threading.Event()
        class Stream:
            async def close(self): pass
            async def __aiter__(self):
                delta = NS(content=None, reasoning_content="private model notes", tool_calls=None)
                yield NS(choices=[NS(delta=delta, finish_reason=None)])
                await asyncio.to_thread(plan.wait,15)
                args = json.dumps({"html_content":"<h1>The crossing</h1><h2>Departure</h2>"
                    "<p>The boat left at dawn.</p><p>We followed the marker.</p>"
                    "<figure><img src='boat.jpg'></figure>", "theme":"editorial", "filename":"crossing",
                    "illustration":{"subject":"A red boat crossing a mountain lake at dawn"}})
                split = args.index("<p>We")
                for i,part in enumerate((args[:split],args[split:])):
                    call = NS(index=0,id="export",function=NS(name="" if i else "generate_pdf",arguments=part))
                    yield NS(choices=[NS(delta=NS(content=None,tool_calls=[call]),finish_reason="tool_calls" if i else None)])
                    if not i:
                        await asyncio.to_thread(drafting.wait,15)
        async def illustrate(*args,**kwargs):
            await asyncio.to_thread(artwork.wait,15)
            return {"png":image_generator.decode_image(photo((512,512)))}
        duplicate = NS(index=0,id="repeat",function=NS(name="generate_pdf",arguments='{"filename":"copy"}'))
        create = AsyncMock(side_effect=[Stream(),stream(call=duplicate)])
        with patch.object(agent,"client",NS(chat=NS(completions=NS(create=create)))), \
             patch.object(main,"process_message",agent.process_message), \
             patch.multiple(config, IMAGE_MODEL=config.CLOUDFLARE_AUTO, CLOUDFLARE_IMAGE_TOKEN="mock",
                            CLOUDFLARE_ACCOUNT_ID="a"*32), \
             patch.object(agent.stream_activity,"WAIT_INTERVAL",1.0), \
             patch.object(image_generator,"_cloudflare",side_effect=illustrate) as image:
            page.locator("#input").fill("Add proper images use different PDF style generate proper storyline")
            page.locator("#btnSend").click()
            try:
                expect(page.locator(".activity-phase")).to_contain_text("Planning the PDF")
                expect(page.locator(".activity-phase")).to_contain_text("Waiting for model data")
                expect(page.locator("body")).not_to_contain_text("private model notes")
                plan.set()
                expect(page.locator(".activity-action")).to_have_text("Drafting PDF content")
                expect(page.get_by_text("1 paragraph drafted",exact=True)).to_be_in_viewport()
                self.assertFalse(list(config.OUTPUT_DIR.glob("*.pdf")))
                drafting.set()
                expect(page.locator(".activity-action")).to_contain_text("Creating document illustration")
                expect(page.locator(".file-card")).to_have_count(0)
            finally:
                plan.set()
                drafting.set()
                artwork.set()
            expect(page.locator(".regen-msg-btn")).to_be_visible(timeout=30000)
            image.assert_awaited_once()
            self.assertNotIn("tools",create.await_args.kwargs)
            files = list(config.OUTPUT_DIR.glob("*.pdf"))
            self.assertEqual(len(files),1)
            pdf = PdfReader(files[0])
            self.assertTrue(any(len(p.images)>0 for p in pdf.pages))
            self.assertIn("We followed the marker.", " ".join(p.extract_text() for p in pdf.pages))
            for reload in (False,True):
                if reload:
                    page.reload()
                expect(page.locator(".file-card")).to_have_count(1)
                expect(page.locator(".activity-step[data-status=done]")).to_have_count(1)
                expect(page.locator(".activity-detail").filter(has_text="Preparation ·")).to_have_count(1)

    def test_long_pdf_visible_checkpoints_interruption_and_resume(self):
        import agent, asyncio
        from types import SimpleNamespace as NS
        from unittest.mock import AsyncMock
        from test_long_context import BRIEF, batch
        from pypdf import PdfReader
        page = self.page
        page.set_viewport_size({"width":390, "height":720})
        first, resume = threading.Event(), threading.Event()
        brief = BRIEF + "\n" + ("Harbor notes. "*50+"\n")*62 + "Must keep the amber lantern.\n" + ("Tide logs. "*50+"\n")*62
        async def create(**kwargs):
            n = create.calls
            create.calls += 1
            if n == 1:
                await asyncio.to_thread(first.wait,20)
            if n in (1,2):
                raise TimeoutError()
            if n == 3:
                await asyncio.to_thread(resume.wait,20)
            return batch(1 if n == 0 else 3+2*(n-3))
        create.calls = 0
        provider = AsyncMock(side_effect=create)
        with patch.object(agent,"client",NS(chat=NS(completions=NS(create=provider)))), \
             patch.object(main,"process_message",agent.process_message):
            page.locator("#input").fill(brief,timeout=20000)
            page.locator("#btnSend").click()
            try:
                expect(page.locator(".activity-action")).to_contain_text("Writing chapters 3")
                expect(page.locator(".activity-detail").filter(has_text="Saved 2 of 8")).to_be_in_viewport()
                self.assertFalse(list(config.OUTPUT_DIR.glob("*.pdf")))
                first.set()
                expect(page.locator(".resume-work")).to_be_visible()
                page.reload()
                expect(page.locator(".resume-work")).to_be_visible()
                page.locator(".resume-work").click()
                active = page.locator('.activity[data-status=running]')
                expect(active.locator(".activity-step[data-status=running] .activity-action")).to_contain_text("Writing chapters 3")
                expect(active.locator(".activity-step[data-status=running] .activity-action")).to_be_in_viewport()
                expect(page.locator(".activity")).to_have_count(1)
                expect(page.locator(".resume-work")).to_have_count(0)
                self.assertFalse(list(config.OUTPUT_DIR.glob("*.pdf")))
            finally:
                first.set()
                resume.set()
            expect(page.locator(".file-card")).to_have_count(1,timeout=35000)
            expect(page.locator(".regen-msg-btn")).to_be_visible()
            self.assertEqual(create.calls,6)
            self.assertIn("The boat is green.",str(provider.await_args.kwargs["messages"]))
            self.assertIn("amber lantern",str(provider.await_args.kwargs["messages"]))
            files = list(config.OUTPUT_DIR.glob("*.pdf"))
            self.assertEqual(len(files),1)
            reader = PdfReader(files[0])
            printed = " ".join(p.extract_text() for p in reader.pages)
            for i in range(1,9):
                self.assertIn(f"Part {i}", printed)
            page.reload()
            expect(page.locator(".activity-detail").filter(has_text="Saved 8 of 8")).to_have_count(1)
            expect(page.locator(".file-card")).to_have_count(1)
            expect(page.locator(".resume-work")).to_have_count(0)

    def test_app_file_activity_streams_before_execution(self):
        import agent
        import asyncio
        from types import SimpleNamespace as NS
        from unittest.mock import AsyncMock
        page = self.page
        gates = [threading.Event() for _ in range(3)]
        parts = ['{"name":"LocalTest","files":[{"path":"settings.gradle","content":"private source\\n',
                 'line2"},{"path":"src/Main.kt","content":"line1\\nline2\\n',
                 'line3"}]}']

        class Stream:
            def __init__(self, files):
                self.files = files

            async def close(self):
                pass

            async def __aiter__(self):
                if not self.files:
                    yield NS(choices=[NS(delta=NS(content="Saved.",tool_calls=None),finish_reason="stop")])
                    return
                for i, part in enumerate(parts):
                    await asyncio.to_thread(gates[i].wait,10)
                    call = NS(index=0, id="app", function=NS(name="generate_app" if not i else None, arguments=part))
                    yield NS(choices=[NS(delta=NS(content=None,tool_calls=[call]),
                                         finish_reason="tool_calls" if i == 2 else None)])

        create = AsyncMock(side_effect=[Stream(True),Stream(False)])
        client = NS(chat=NS(completions=NS(create=create)))
        apps = config.OUTPUT_DIR / "apps"
        with patch.object(agent,"client",client), patch.object(main,"process_message",agent.process_message), \
                patch.object(config,"GENERATED_APPS_DIR",apps):
            page.locator("#input").fill("Build an Android app")
            page.locator("#btnSend").click()
            log = page.locator(".activity").last
            try:
                expect(log.locator(".activity-phase")).to_contain_text("Waiting for the first response data")
                gates[0].set()
                expect(log).to_contain_text("settings.gradle +1")
                expect(log).not_to_contain_text("private source")
                expect(log).not_to_contain_text("Main.kt")
                gates[1].set()
                expect(log).to_contain_text("Main.kt +2")
                expect(log).to_contain_text("settings.gradle +2")
                expect(page.locator(".file-card")).to_have_count(0)
                self.assertFalse(apps.exists())
            finally:
                for gate in gates:
                    gate.set()
            expect(page.locator(".file-card")).to_have_count(1)
            expect(page.locator(".regen-msg-btn")).to_be_visible()
            expect(log.locator(".activity-draft")).to_have_count(0)
            if not log.evaluate("el => el.open"):
                log.locator("summary").click()
            expect(log).to_contain_text("Main.kt +3")
            expect(log).to_contain_text("Packaging ZIP")
            expect(log).not_to_contain_text("private source")

    def test_resize_preview_with_drag_keyboard_and_mobile_restore(self):
        page = self.page
        page.set_viewport_size({"width":1400,"height":800})
        page.emulate_media(reduced_motion="reduce")
        panel, handle = page.locator("#previewModal"), page.locator("#previewSplitter")
        chat = page.locator("#chatPane")
        def preview():
            page.evaluate("html => openFilePreview(null,'html','counter.html',html)", APP)
            expect(handle).to_be_visible()
        preview()
        initial = panel.bounding_box()["width"]
        original_chat = chat.bounding_box()["width"]
        pos = handle.bounding_box()
        mouse = page.mouse
        mouse.move(pos["x"]+4, 240)
        mouse.down()
        mouse.move(pos["x"]-126, 240, steps=6)
        mouse.up()
        saved = panel.bounding_box()["width"]
        self.assertAlmostEqual(saved-initial,130,delta=2)
        self.assertAlmostEqual(original_chat-chat.bounding_box()["width"],130,delta=2)
        self.check_interactive_frame()
        page.reload()
        preview()
        self.assertAlmostEqual(panel.bounding_box()["width"],saved,delta=2)
        handle.press("ArrowRight")
        self.assertAlmostEqual(panel.bounding_box()["width"],saved-24,delta=2)
        handle.press("End")
        self.assertGreaterEqual(chat.bounding_box()["width"],389)
        handle.press("Home")
        self.assertAlmostEqual(panel.bounding_box()["width"],320,delta=2)
        handle.press("Enter")
        self.assertAlmostEqual(panel.bounding_box()["width"],initial,delta=2)
        page.set_viewport_size({"width":390,"height":740})
        expect(handle).to_be_hidden()
        expect(panel).to_have_css("width","390px")
        page.locator("#closeModalBtn").click()
        expect(panel).to_be_hidden()
        self.assertEqual(page.evaluate("document.documentElement.scrollWidth"),390)

    def test_office_build_rejects_placeholder_then_publishes_real_file(self):
        import agent
        from types import SimpleNamespace as NS
        from unittest.mock import AsyncMock
        page = self.page

        class Stream:
            def __init__(self, body=None):
                self.body = body

            async def close(self):
                pass

            async def __aiter__(self):
                if self.body:
                    args = json.dumps({"filename":"garden","title":"Community garden access","theme":"technical",
                                       "sections":[{"heading":"Access request","body":self.body}]})
                    call = NS(index=0, id=str(len(self.body)), function=NS(name="generate_doc",arguments=args))
                    yield NS(choices=[NS(delta=NS(content=None,tool_calls=[call]),finish_reason="tool_calls")])
                else:
                    yield NS(choices=[NS(delta=NS(content="The letter is ready.",tool_calls=None),finish_reason="stop")])

        create = AsyncMock(side_effect=[Stream("Insert text here"), Stream("Please open the garden gate at nine on Saturday."), Stream()])
        client = NS(chat=NS(completions=NS(create=create)))
        with patch.object(agent,"client",client), patch.object(main,"process_message",agent.process_message):
            page.locator("#input").fill("/docx Write a formal letter requesting garden access")
            page.locator("#btnSend").click()
            expect(page.locator(".regen-msg-btn")).to_be_visible(timeout=10000)
            self.assertEqual(create.await_count,3)
            self.assertIn("theme minimal",str(create.await_args_list[0].kwargs["messages"]))
            self.assertEqual(len(list(config.OUTPUT_DIR.glob("*.docx"))),1)
            for reload in (False, True):
                if reload:
                    page.reload()
                expect(page.locator(".file-card")).to_have_count(1)
                expect(page.locator(".file-name")).to_contain_text("garden.docx")
                expect(page.locator(".activity-step[data-status=done]")).to_contain_text("Minimal style")
            # Test the text fallback independently of installed desktop applications.
            with patch.object(main.office_render, "manifest", return_value=None):
                page.locator(".preview-btn-card").click()
                expect(page.locator(".docx-document-viewer")).to_contain_text("Please open the garden gate")

    def test_key_setup_no_browser_storage_or_provider_request(self):
        import agent
        key = "nvapi-" + "test" * 10
        with patch.object(config, "NEMOTRON_API_KEY", ""), patch.object(agent, "client", None), \
                patch.object(agent, "provider_client", return_value=object()) as create:
            self.page.locator("#settingsButton").click()
            with self.ctx.expect_page() as opened:
                self.page.locator("#addRuntimeKey").click()
            settings = opened.value
            settings.get_by_label("NVIDIA API key").fill(key)
            settings.get_by_role("button", name="Use until restart").click()
            expect(settings.get_by_role("status")).to_contain_text("server key is configured")
            create.assert_called_once_with(key)
            self.assertNotIn(key, settings.content())
            self.assertNotIn(key, settings.evaluate("JSON.stringify(localStorage)"))
            settings.close()
            self.page.locator("#checkRuntime").click()
            expect(self.page.locator("#runtimeKey")).to_have_text("Configured")
            expect(self.page.locator("#addRuntimeKey")).to_be_hidden()

    def test_rich_paste_and_dual_format_copy(self):
        page = self.page
        example = """<h2>Studio schedule</h2><p>Bring <b>ink</b>, <i>paper</i> and
            <span style="font-weight:700">aprons</span>.</p><ul><li>Open early</li><li>Lock up</li></ul>
            <table><tr><th>Session</th><th>Time</th></tr><tr><td>Printing</td><td>9 AM</td></tr></table>
            <p><a href="https://studio.example/register">Sign up</a></p>
            <pre><code>let x = 1;\n    run(x);</code></pre><img src=x onerror="alert(1)"><script>bad()</script>"""
        page.evaluate("""html=>{
            navigator.clipboard.write = async items => {
                window.formats = Object.fromEntries(await Promise.all(items[0].types.map(async t=>
                    [t,await (await items[0].getType(t)).text()])));
            };
            const clip = new DataTransfer();
            clip.setData('text/plain','Studio schedule');
            clip.setData('text/html',html);
            document.querySelector('#input').dispatchEvent(new ClipboardEvent('paste',
                {clipboardData:clip,bubbles:true,cancelable:true}));
        }""",example)
        rich = page.locator("#formattedInput")
        expect(rich).to_be_visible()
        expect(rich.locator("h2")).to_have_text("Studio schedule")
        expect(rich.locator("strong")).to_have_count(2)
        expect(rich.locator("li")).to_have_count(2)
        expect(rich.locator("a")).to_have_attribute("href","https://studio.example/register")
        expect(rich.locator("td").first).to_have_text("Printing")
        expect(rich.locator("img,script,button")).to_have_count(0)
        rich.press("End")
        rich.press("Shift+Enter")
        page.keyboard.insert_text("Please review")
        text = page.locator("#input").input_value()
        self.assertIn("**ink**",text)
        self.assertIn("*paper*",text)
        self.assertIn("Please review",text)
        self.assertIn("    run(x);",text)
        page.locator("#editMarkdown").click()
        expect(page.locator("#input")).to_be_visible()
        fixture = [{"role":"user","content":text},{"role":"assistant","content":"## Studio\n\n**Ready**\n\n- A\n- B\n\n|Day|Time|\n|---|---|\n|Friday|5|"}]
        (config.CONVERSATIONS_DIR/"formatted.json").write_text(json.dumps(fixture))
        page.evaluate("loadConversation('formatted')")
        expect(page.locator(".bubble h2")).to_have_text("Studio schedule")
        expect(page.locator(".bubble table")).to_have_count(1)
        page.locator(".msg-ai .copy-msg-btn").click()
        page.wait_for_function("window.formats?.['text/html']")
        formats = page.evaluate("formats")
        self.assertIn("<strong>Ready</strong>",formats["text/html"])
        self.assertIn("<table",formats["text/html"])
        self.assertIn("**Ready**",formats["text/plain"])
        self.assertNotIn("button",formats["text/html"])

    def test_code_editor_paste_keeps_literal_source_and_indentation(self):
        page = self.page
        source = 'if (x < 20 && y > 0) {\n\twrite("<p>**hi**</p>");\n    log("a|b");\n}'
        # Editors can supply a styled HTML tree and the original text with real tabs.
        page.locator("#input").fill("Review this")
        page.evaluate("""source => {
            const html = document.createElement('div');
            html.style.cssText = 'font-family: Consolas, monospace; font-weight: normal; white-space: pre';
            source.split(String.fromCharCode(10)).forEach(line => {
                const row = document.createElement('div');
                row.textContent = line.replaceAll(String.fromCharCode(9), '    ');
                html.append(row);
            });
            const clip = new DataTransfer();
            clip.setData('text/plain', source);
            clip.setData('text/html', html.outerHTML);
            document.querySelector('#input').dispatchEvent(new ClipboardEvent('paste',
                {clipboardData:clip,bubbles:true,cancelable:true}));
        }""",source)
        rich = page.locator("#formattedInput")
        expect(rich).to_be_visible()
        self.assertEqual(rich.locator("pre code").count(), 1)
        self.assertEqual(rich.locator("pre code").text_content().rstrip("\n"), source)
        expect(rich.locator("strong,pre p")).to_have_count(0)
        rich.evaluate("el => el.dispatchEvent(new Event('input', {bubbles: true}))")
        page.locator("#editMarkdown").click()
        self.assertEqual(page.locator("#input").input_value(),f"Review this\n\n```\n{source}\n```")

    def test_voice_monitor_needs_sustained_speech(self):
        page=self.page
        page.evaluate("""() => {
            window.spoken=[]; window.streams=[];
            window.fakeAudio=new AudioContext();
            navigator.mediaDevices.getUserMedia=async ()=>{
                const s=fakeAudio.createMediaStreamDestination().stream;
                streams.push(s); return s;
            };
            window.AudioWorkletNode=class {constructor(){
                this.port=window.fakeMic={postMessage:()=>{}};} connect(){} disconnect(){}};
            window.AudioContext=class {constructor(){this.audioWorklet={addModule:async()=>{}};this.destination={};}
                async resume(){} async close(){} createMediaStreamSource(){return {connect(){},disconnect(){}};}};
            window.SpeechSynthesisUtterance=class {constructor(text){this.text=text}};
            speechSynthesis.getVoices=()=>[{lang:'en-US',localService:true}];
            speechSynthesis.speak=u=>spoken.push(u);
            speechSynthesis.cancel=()=>window.interrupted=true;
            window.pulse=()=>fakeMic.onmessage({data:new Int16Array(2048).fill(3000).buffer});
        }""")
        from unittest.mock import AsyncMock
        from types import SimpleNamespace as NS
        from test_turn_plan import stream
        import agent
        feed=AsyncMock(side_effect=[("final","hello"),("partial","")]+[("partial","")]*5)
        create=AsyncMock(return_value=stream("A test."))
        with patch.object(main.speech,"open_decoder",AsyncMock(return_value=NS(feed=feed,close=AsyncMock()))), \
             patch.object(agent,"client",NS(chat=NS(completions=NS(create=create)))), \
             patch.object(main,"process_message",agent.process_message):
            page.locator("#settingsButton").click()
            page.locator("#voicePause").select_option("2300")
            page.locator("#voiceRate").select_option("1.2")
            page.locator("#voiceOverlap").check()
            page.locator("#startVoice").click()
            page.wait_for_function("document.getElementById('voiceStatus').textContent.includes('Listening locally')")
            self.assertEqual(page.evaluate("Voice.pauseMs"),2300)
            page.evaluate("pulse()")
            page.wait_for_function("document.getElementById('voiceStatus').textContent.includes('Speak to interrupt')",timeout=12000)
            self.assertEqual(page.evaluate("spoken[0].rate"),1.2)
            self.assertEqual(feed.await_count,2)
            page.evaluate("pulse();pulse()")
            self.assertFalse(page.evaluate("Boolean(window.interrupted)"))
            self.assertEqual(feed.await_count,2)
            page.evaluate("pulse()")
            page.wait_for_function("window.interrupted && Voice.active && Dictation.active")
            expect(page.locator("#voiceStatus")).to_contain_text("Listening locally")
            page.keyboard.press("Escape")
            create.assert_awaited_once()
            self.assertTrue(page.evaluate("streams.every(s=>s.getTracks()[0].readyState==='ended')"))

    def test_handsfree_requires_start_and_interrupt_releases_audio(self):
        from types import SimpleNamespace as NS
        from unittest.mock import AsyncMock
        import agent
        page = self.page
        class Decoder:
            said = False
            async def feed(self,data):
                if data and not self.said:
                    self.said = True
                    return "final","when does the library open"
                return "partial",""
            async def close(self): pass
        class Reply:
            async def close(self): pass
            async def __aiter__(self):
                yield NS(choices=[NS(delta=NS(content="At nine.",tool_calls=None),finish_reason="stop")],usage=None)
        create = AsyncMock(return_value=Reply())
        client = NS(chat=NS(completions=NS(create=create)))
        page.evaluate("""() => {
            window.streams=[];
            window.spoken=[];
            window.fakeSource=new AudioContext();
            navigator.mediaDevices.getUserMedia=async ()=>{
                const stream=fakeSource.createMediaStreamDestination().stream;
                streams.push(stream);
                return stream;
            };
            window.SpeechSynthesisUtterance=class {constructor(text){this.text=text}};
            speechSynthesis.getVoices=()=>[{lang:'en-US',localService:false},{lang:'en-US',localService:true}];
            speechSynthesis.speak=u=>spoken.push(u);
            speechSynthesis.cancel=()=>window.stoppedReading=true;
        }""")
        with patch.object(agent,"client",client),patch.object(main,"process_message",agent.process_message), \
             patch.object(main.speech,"open_decoder",AsyncMock(side_effect=lambda *args:Decoder())):
            self.assertFalse(page.evaluate("Voice.active"))
            page.locator("#settingsButton").click()
            page.locator("#startVoice").click()
            page.wait_for_function("spoken.length>0",timeout=12000)
            expect(page.locator("#voiceInterrupt")).to_be_visible(timeout=12000)
            self.assertEqual(page.evaluate("spoken[0].text"),"At nine.")
            self.assertTrue(page.evaluate("spoken[0].voice.localService"))
            self.assertEqual(create.await_args.kwargs["messages"][-1]["content"],"When does the library open?")
            self.assertEqual(page.evaluate("streams[0].getTracks()[0].readyState"),"ended")
            page.locator("#voiceInterrupt").click()
            page.wait_for_function("streams.length===2")
            page.keyboard.press("Escape")
            expect(page.locator("#voiceSession")).to_be_hidden()
            self.assertTrue(page.evaluate("stoppedReading && !Voice.active && !Dictation.active"))
            self.assertTrue(page.evaluate("streams.every(s=>s.getTracks()[0].readyState==='ended')"))
            create.assert_awaited_once()
            page.evaluate("fakeSource.close()")

    def test_local_mic_denial_and_cancel_release_tracks(self):
        page = self.page
        page.locator("#input").fill("Keep my draft")
        page.evaluate("""() => { navigator.mediaDevices.getUserMedia = async () => {
            throw new DOMException('no','NotAllowedError');
        }}""")
        page.locator("#micBtn").click()
        expect(page.locator("#toasts")).to_contain_text("Allow microphone access")
        expect(page.locator("#voicePanel")).to_be_hidden()
        page.evaluate("""() => { navigator.mediaDevices.getUserMedia = () =>
            new Promise(resolve => window.approveFakeTrack = () => resolve({
                getTracks:()=>[{stop:()=>window.released=true}]
            }));
        }""")
        page.locator("#micBtn").click()
        page.wait_for_function("typeof approveFakeTrack === 'function'")
        page.locator("#cancelVoice").click()
        page.evaluate("approveFakeTrack()")
        page.wait_for_function("window.released")
        expect(page.locator("#input")).to_have_value("Keep my draft")
        expect(page.locator("#input")).to_be_editable()

    def test_local_chat_filter_and_compact_controls(self):
        page = self.page
        page.evaluate("""() => {
            state.conversations={a:{id:'a', title:'Weekend plan'},b:{id:'b',title:'Reports'}};
            renderConversationsList()
        }""")
        page.keyboard.press("Control+k")
        expect(page.locator("#findChats")).to_be_focused()
        page.keyboard.insert_text("WEEKEND")
        expect(page.locator(".conversation-item")).to_have_count(1)
        expect(page.locator(".conv-title")).to_have_text("Weekend plan")
        for width in (1280,390,320):
            page.set_viewport_size({"width":width, "height":760})
            centers = page.evaluate("""()=>['plusMenuBtn','modeSelector','micBtn','btnSend'].map(id=>{
                const b=document.getElementById(id).getBoundingClientRect(); return b.y+b.height/2;
            })""")
            self.assertLessEqual(max(centers)-min(centers),1)
            self.assertEqual(page.evaluate("document.documentElement.scrollWidth"),width)

    def test_checked_pdf_is_downloadable_without_a_summary_request(self):
        import agent
        from types import SimpleNamespace as NS
        from unittest.mock import AsyncMock
        from test_turn_plan import stream
        call=NS(index=0,id="pdf",function=NS(name="generate_pdf",arguments="{}"))
        create=AsyncMock(return_value=stream(call=call))
        client=NS(chat=NS(completions=NS(create=create)))
        data=b"%PDF-checked-export"
        (config.OUTPUT_DIR/"studio.pdf").write_bytes(data)
        pdf=AsyncMock(return_value={"file":"studio.pdf","pages":1})
        page=self.page
        with patch.object(agent,"client",client),patch.object(main,"process_message",agent.process_message), \
                patch.dict(agent.TOOL_EXECUTORS,generate_pdf=pdf), \
                patch.object(agent.usage,"model_room",side_effect=[(40000,1),(0,0)]):
            page.locator("#input").fill("/pdf Create a workshop PDF")
            page.locator("#btnSend").click()
            expect(page.locator(".md-content")).to_contain_text("Your PDF is ready.")
            expect(page.locator(".file-card")).to_have_count(1)
            page.evaluate("loadConversation(state.conversationId)")
            expect(page.locator(".file-card")).to_have_count(1)
            expect(page.locator(".resume-work")).to_have_count(0)
            url=page.locator(".file-card .download-btn").evaluate("el=>el.href")
            self.assertEqual(page.request.get(url).body(),data)
            pdf.assert_awaited_once()
            create.assert_awaited_once()

    def test_recover_generation_when_provider_fails(self):
        import agent
        from types import SimpleNamespace as NS
        from unittest.mock import AsyncMock
        from test_turn_plan import stream
        call = NS(index=0,id="file",function=NS(name="generate_doc",arguments="{}"))
        error = RuntimeError("Bad gateway")
        error.status_code=502
        create = AsyncMock(side_effect=[stream(call=call),error,stream("Ready.")])
        doc = AsyncMock(return_value={"file":"example.docx"})
        page=self.page
        with patch.object(agent,"client",NS(chat=NS(completions=NS(create=create)))), \
                patch.object(main,"process_message",agent.process_message),patch.dict(agent.TOOL_EXECUTORS,generate_doc=doc):
            page.locator("#input").fill("/docx Example")
            page.locator("#btnSend").click()
            button=page.get_by_role("button",name="Resume task")
            expect(button).to_be_visible()
            button.click()
            expect(page.locator(".md-content")).to_contain_text("Ready.")
            expect(page.locator(".file-card")).to_have_count(1)
            doc.assert_awaited_once()
            self.assertNotIn("tools",create.await_args.kwargs)

    def test_recover_pending_request(self):
        import agent
        from types import SimpleNamespace as NS
        from unittest.mock import AsyncMock
        from test_turn_plan import stream
        create = AsyncMock(return_value=stream("Welcome back."))
        client = NS(chat=NS(completions=NS(create=create)))
        path = config.CONVERSATIONS_DIR / "restart_test.json"
        path.write_text(json.dumps([{"role":"user","content":"hello","id":"prompt","pending":True}]))
        with patch.object(agent,"client",client), patch.object(main,"process_message",agent.process_message):
            self.page.evaluate("loadConversation('restart_test')")
            button = self.page.get_by_role("button",name="Resume task")
            expect(button).to_be_visible()
            create.assert_not_awaited()
            button.click()
            expect(button).to_have_count(0)
            expect(self.page.locator(".md-content")).to_contain_text("Welcome back.")
            create.assert_awaited_once()
            self.assertNotIn("pending",json.loads(path.read_text())[0])

    def test_recover_unanswered_search_in_place(self):
        from types import SimpleNamespace as NS
        from unittest.mock import AsyncMock
        from test_research_recovery import evidence, stream
        import agent
        page = self.page
        call = NS(index=0, id="abc", function=NS(name="deep_search",arguments='{"queries":["train schedule"]}'))
        create = AsyncMock(side_effect=[stream(call=call), stream("The [timetable](https://rail.example/0) starts Friday.")])
        lookup = AsyncMock(return_value=evidence())
        client = NS(chat=NS(completions=NS(create=create)))
        with patch.object(agent, "client", client), patch.object(main, "process_message", agent.process_message), \
                patch.dict(agent.TOOL_EXECUTORS, deep_search=lookup):
            with patch.object(config, "TASK_CALL_LIMIT", 1):
                page.locator("#input").fill("/deepsearch train schedule")
                page.locator("#btnSend").click()
                recovery = page.get_by_role("button", name="Finish from saved sources")
                expect(recovery).to_be_visible()
                page.locator(".answer-sources summary").click()
                expect(page.locator(".answer-sources")).to_contain_text("Train schedule starts Friday")
                expect(page.locator(".answer-sources a")).to_have_count(8)
                self.assertEqual(create.await_count, 1)
            page.reload()
            expect(recovery).to_be_visible()
            page.wait_for_function("state.ws?.readyState === WebSocket.OPEN")
            recovery.click()
            expect(page.locator(".md-content")).to_contain_text("starts Friday")
            expect(recovery).to_have_count(0)
            expect(page.locator(".answer-sources")).to_have_count(1)
            expect(page.get_by_role("button", name="Preview source 1")).to_be_visible()
            lookup.assert_awaited_once()
            self.assertEqual(create.await_count, 2)
            self.assertNotIn("tools", create.await_args.kwargs)

    def test_keep_in_context(self):
        rows=[{"role":"user","content":"Keep totals in euros","id":"dec"},{"role":"assistant","content":"OK"}]
        (config.CONVERSATIONS_DIR/"remember.json").write_text(json.dumps(rows))
        self.page.evaluate("loadConversation('remember')")
        button=self.page.locator(".keep-context")
        button.click()
        expect(button).to_have_attribute("aria-pressed","true")
        self.page.reload()
        expect(button).to_have_attribute("aria-pressed","true")
        button.click()
        expect(button).to_have_attribute("aria-pressed","false")

    def test_answer_checks_use_safe_text(self):
        rows=[{"role":"user","content":"Check this"},{"role":"assistant","content":"1+1=3",
               "checks":{"notes":["1+1 = 2","<img src=x>"]}}]
        (config.CONVERSATIONS_DIR/"review.json").write_text(json.dumps(rows))
        self.page.evaluate("loadConversation('review')")
        view=self.page.locator(".answer-checks")
        view.locator("summary").click()
        expect(view).to_contain_text("1+1 = 2")
        expect(view.locator("img")).to_have_count(0)

    def test_numbered_citations_in_research_tables(self):
        self.panel_fixture()
        page = self.page
        a, b, extra = [f"https://studio.example/{name}" for name in ("india", "usa", "other")]
        answer = f"""| Topic | Sources |
|---|---|
| Classes | India [²], USA [¹] |

Friday classes[¹][²]. Keep `series[¹]` and [2024].

**Sources**

[¹] USA – <{b}>
[²] India – <{a}>

*Dates may change.*
"""
        result = {"source_type":"untrusted_web_content","hybrid_retrieval_findings":[
            {"url": url, "title": title, "highly_relevant_excerpt": "Friday classes"}
            for url,title in ((extra,"Winter program"),(b,"USA schedule"),(a,"India schedule"))]}
        conversation = [
            {"role":"user","content":"Find classes"},
            {"role":"assistant","tool_calls":[{"id":"schedule","function":{"name":"deep_search"}}]},
            {"role":"tool","tool_call_id":"schedule","content":json.dumps(result)},
            {"role":"assistant","content":answer}]
        (config.CONVERSATIONS_DIR/"numbers.json").write_text(json.dumps(conversation))
        page.evaluate("loadConversation('numbers')")
        md = page.locator(".md-content")
        sources = page.locator(".answer-sources")
        for reload in (False,True):
            if reload:
                page.reload()
            expect(md.locator(".source-ref")).to_have_text(["1","2","2","1"])
            self.assertEqual(md.locator(".source-ref").evaluate_all("els=>els.map(e=>e.href)"),[a,b,b,a])
            expect(md.locator("td .source-label")).to_have_count(2)
            expect(md).not_to_contain_text("https://")
            expect(md).not_to_contain_text("USA schedule")
            expect(md).to_contain_text("Dates may change.")
            expect(md).to_contain_text("[2024]")
            expect(md.locator("code")).to_have_text("series[¹]")
            expect(sources.locator("summary")).to_have_text("Sources · 2 cited · 1 more")
            expect(sources).not_to_have_attribute("open","")
        ref = md.locator(".source-ref").first
        ref.focus()
        expect(page.locator(".citation-preview")).to_contain_text("India schedule")
        page.keyboard.press("Enter")
        self.wait_for_site()
        expect(page.locator("#browserAddress")).to_have_value(a)
        page.locator("#closeModalBtn").click()
        expect(sources).not_to_have_attribute("open","")
        page.evaluate("""() => {
            navigator.clipboard.write = async ([item]) => {
                window.copiedCitations = await (await item.getType('text/html')).text();
            };
        }""")
        page.locator(".msg-ai .copy-msg-btn").click()
        page.wait_for_function("window.copiedCitations")
        copied = page.evaluate("""() => {
            const doc = new DOMParser().parseFromString(window.copiedCitations,'text/html');
            return [...doc.querySelectorAll('a')].map(link=>[link.textContent,link.href]);
        }""")
        self.assertEqual(copied,[["[1]",a],["[2]",b],["[2]",b],["[1]",a]])
        sources.locator("summary").click()
        expect(sources.locator("h4")).to_have_text(["Cited in this answer","Other search results"])
        self.assertEqual(sources.locator("a").evaluate_all("els=>els.map(e=>e.href)"),[a,b,extra])
        with page.expect_download() as result:
            sources.get_by_role("button",name="Save research report").click()
        report = result.value.path().read_text(encoding="utf-8")
        self.assertIn(f"India [1](<{a}>), USA [2](<{b}>)",report)
        self.assertIn("`series[¹]`",report)
        self.assertNotIn("**Sources**",report)
        self.assertEqual(report.count("## Sources"),1)
        page.set_viewport_size({"width":390,"height":844})
        self.assertEqual(page.evaluate("document.documentElement.scrollWidth"),390)

    def test_internal_source_keys_render_as_badges(self):
        a, b = "https://studio.example/a?day=1&month=2", "https://studio.example/b"
        first, second, unknown = "S0123456789ab", "Sdeadbeef1234", "S999999999999"
        data = {"source_type":"untrusted_web_content","hybrid_retrieval_findings":[
            {"url":url,"source_id":key,"title":"Studio","highly_relevant_excerpt":"Friday classes"}
            for url,key in [(b,second),(a,first)]]}
        conversation = [
            {"role":"user","content":"Find classes"},
            {"role":"assistant","tool_calls":[{"id":"lookup","function":{"name":"deep_search"}}]},
            {"role":"tool","tool_call_id":"lookup","content":json.dumps(data)},
            {"role":"assistant","content":f"Friday【{first}】. Saturday[{second}]. Unknown【{unknown}】.\n\n"
                f"Original <{a}>【{first}】. Again【{second}】【{second}】."},
            {"role":"user","content":"Which page?"},
            {"role":"assistant","content":f"**{first}** at `{a}`\n\n```\n{a}\n```"}]
        (config.CONVERSATIONS_DIR/"keys.json").write_text(json.dumps(conversation))
        page = self.page
        page.evaluate("loadConversation('keys')")
        md = page.locator(".msg-ai .md-content")
        expect(md.first.locator(".source-ref")).to_have_text(["1","2","1","2"])
        self.assertEqual(md.first.locator(".source-ref").evaluate_all("els=>els.map(e=>e.href)"),[a,b,a,b])
        expect(md.last.locator(".source-ref")).to_have_text(["1","1","1"])
        for body in md.all_inner_texts():
            self.assertNotRegex(body, r"S[0-9a-f]{12}|https?://|【|】")
        with page.expect_download() as result:
            page.locator(".msg-ai .download-msg-btn").first.click()
        exported = result.value.path().read_text(encoding="utf-8")
        self.assertNotRegex(exported, r"S[0-9a-f]{12}")
        self.assertIn(f"Friday[1](<{a}>)",exported)
        # Literal code and non-citation identifiers stay intact.
        literal = f"`【{first}】`\n\n```js\nconst id = '{second}';\n```\n\nSerial {unknown}"
        self.assertEqual(page.evaluate("t=>Citations.prepare(t,new Map())",literal),literal)

    def test_partial_internal_keys_are_hidden_while_streaming(self):
        page = self.page
        page.evaluate("handleToken('Friday【S0123')")
        md = page.locator(".msg-ai .md-content")
        expect(md).to_have_text("Friday")
        page.evaluate("handleToken('456789ab】 and Saturday【Sdeadbeef1234】.')")
        expect(md).to_have_text("Friday and Saturday.")
        page.evaluate("handleDone()")
        expect(md).to_have_text("Friday and Saturday.")

    def test_search_snippet_badges_keep_page_fragments(self):
        url = 'https://studio.example/schedule'
        result = {"source_type":"search_snippets","results":[
            {"href":url,"title":"Printing schedule","snippet":"Classes on Friday."}]}
        conversation = [
            {"role":"user","content":"Find classes"},
            {"role":"assistant","tool_calls":[{"id":"lookup","function":{"name":"web_search"}}]},
            {"role":"tool","tool_call_id":"lookup","content":json.dumps(result)},
            {"role":"assistant","content":f"Friday [1]. Also [1].\n\n## References\n1. [Studio]({url}#sessions)"}]
        (config.CONVERSATIONS_DIR/"snippet.json").write_text(json.dumps(conversation))
        self.page.evaluate("loadConversation('snippet')")
        refs = self.page.locator(".source-ref")
        expect(refs).to_have_text(["1","1"])
        expect(refs.first).to_have_attribute("href",url+"#sessions")
        refs.first.hover()
        expect(self.page.locator(".citation-preview")).to_contain_text("Search snippet")
        expect(self.page.locator(".md-content")).not_to_contain_text("References")

    def test_unresolved_citation_keeps_original_text(self):
        url = "https://studio.example/schedule"
        for answer in [
            "Class [1].\n\n## Sources\n[1] One <"+url+">\n[1] Two <https://unknown.example/>",
            "Class [1].\n\n~~~text\n**Sources**\n[1] One <"+url+">\n~~~",
            "Class [1]. No source list.",
            "Class [1].\n\n## Sources\n[1] One <https://unknown.example/>",
        ]:
            output = self.page.evaluate("""([answer, url]) =>
                Citations.prepare(answer,new Map([[url,{url:new URL(url)}]]))""", [answer,url])
            self.assertEqual(output,answer)

    def test_lightning_bracketed_research_links(self):
        self.panel_fixture()
        page = self.page
        urls = ["https://www.studio.example/workshops/?featured_on=weekly", "https://studio.example/reserve/?type=print"]
        answer = f"Open Friday【studio.example/workshops/】; book by noon【{urls[1]}】."
        result = {"source_type": "untrusted_web_content", "hybrid_retrieval_findings": [
            {"url": url, "title": "Schedule", "highly_relevant_excerpt": "Open Friday. Book by noon."}
            for url in urls]}
        messages = [
            {"role": "user", "content": "/deepsearch workshop schedule"},
            {"role": "assistant", "tool_calls": [{"id": "lookup", "function": {"name": "deep_search"}}]},
            {"role": "tool", "tool_call_id": "lookup", "content": json.dumps(result)},
            {"role": "assistant", "content": answer}]
        (config.CONVERSATIONS_DIR/"brackets.json").write_text(json.dumps(messages))
        page.evaluate("loadConversation('brackets')")
        links = page.locator(".md-content a")
        expect(links).to_have_count(2)
        expect(page.locator(".source-ref")).to_have_count(2)
        for i, url in enumerate(urls):
            expect(links.nth(i)).to_have_attribute("href", url)
            expect(links.nth(i)).to_have_text(str(i+1))
            expect(page.locator(".md-content")).not_to_contain_text("【")
            expect(page.locator(".md-content")).not_to_contain_text("studio.example")
            ref=page.locator(".source-ref").nth(i)
            ref.hover()
            expect(page.locator(".citation-preview")).to_be_visible()
            expect(page.locator(".citation-preview mark").first).to_have_text("Friday")
            page.keyboard.press("Escape")
            expect(page.locator(".citation-preview")).not_to_be_visible()
            page.get_by_role("button", name=f"Preview source {i+1}").click()
            self.wait_for_site()
            expect(page.locator("#browserAddress")).to_have_value(url)
            page.locator("#closeModalBtn").click()

    def test_researched_shortlist_with_live_pdf_and_coverage(self):
        from types import SimpleNamespace as NS
        from unittest.mock import AsyncMock
        from pypdf import PdfReader
        from test_research_analysis import listings, pages, QUESTION, model_plan
        import agent
        from tools import web_search as web
        create = AsyncMock(side_effect=[model_plan()])
        client = NS(chat=NS(completions=NS(create=create)))
        page = self.page
        # A legacy interrupted job search has only old snippet results.
        broken = [{"role":"user","content":QUESTION,"pending":True},
                  {"role":"assistant","content":None,"tool_calls":[{"id":"legacy","type":"function",
                    "function":{"name":"web_search","arguments":"{}"}}]},
                  {"role":"tool","tool_call_id":"legacy","content":json.dumps({"source_type":"search_snippets",
                    "results":[{"title":"Old jobs index","href":"https://example.org/archive","snippet":"Outdated."}]})}]
        (config.CONVERSATIONS_DIR/"oldjobs.json").write_text(json.dumps(broken))
        page.evaluate("loadConversation('oldjobs')")
        with patch.object(agent,"client",client),patch.object(main,"process_message",agent.process_message), \
                patch.object(web,"execute",listings),patch.object(web,"fetch_public",pages):
            page.get_by_role("button",name="Run fresh research").click()
            expect(page.locator(".msg-ai .file-card")).to_have_count(1,timeout=30000)
            page.wait_for_function("!state.isStreaming")
        self.assertEqual(create.await_count,1)
        for reload in (False, True):
            if reload:
                page.reload()
            expect(page.locator(".file-card")).to_have_count(1)
            expect(page.locator(".msg-user")).to_have_count(1)
            expect(page.locator(".msg-ai table tbody tr")).to_have_count(2)
            sources = page.locator(".answer-sources")
            expect(sources.locator("summary")).to_have_text("Sources · 2")
            sources.locator("summary").click()
            expect(sources.locator(".research-checks")).to_contain_text("2 of 10 requested")
            expect(sources.locator(".research-checks")).to_contain_text("Expired")
            expect(sources.locator(".research-checks")).to_contain_text("Duplicate")
        with page.expect_download() as result:
            page.locator(".file-card .download-btn").click()
        pdf = PdfReader(result.value.path())
        text = " ".join(p.extract_text() for p in pdf.pages)
        self.assertIn("Example Labs",text)
        self.assertIn("Sample IP",text)
        links = {str(a.get_object().get("/A",{}).get("/URI","")) for p in pdf.pages
                 for a in p.get("/Annots",[])}
        self.assertEqual({link for link in links if link},
                         {"https://careers.example.org/jobs/a","https://careers.example.org/jobs/b"})

    def test_deep_search_sources_and_progress(self):
        self.panel_fixture()
        import agent
        import asyncio
        from types import SimpleNamespace as NS
        from unittest.mock import AsyncMock
        from tools import web_search
        page = self.page
        release = threading.Event()
        args = {"queries":["studio workshops", "Studio workshops", "reserve seats"], "num_results":1}

        class Stream:
            def __init__(self, plan):
                self.plan = plan

            async def close(self):
                pass

            async def __aiter__(self):
                if self.plan:
                    call = NS(index=0, id="research1", function=NS(name="deep_search", arguments=json.dumps(args)))
                    delta = NS(content=None, tool_calls=[call])
                else:
                    delta = NS(content="The [studio](https://studio.example/schedule) opens on Saturday.", tool_calls=None)
                yield NS(choices=[NS(delta=delta, finish_reason="tool_calls" if self.plan else "stop")])

        async def discover(query, limit, **kwargs):
            host = "studio" if "workshops" in query else "seats"
            return {"results":[{"title":query,"href":"https://"+host+".example/schedule"}]}

        async def read(url, **kwargs):
            if "seats" in url:
                await asyncio.to_thread(release.wait, 6)
                return {"url":url,"title":"Bookings", "content":"Reserve seats through Friday at the front desk."}
            return {"url":url,"title":"Studio <img src=x onerror=alert(7)>", "published":"2026-04-10",
                    "content":"Studio workshops open on Saturday mornings."}

        create = AsyncMock(side_effect=[Stream(True), Stream(False)])
        client = NS(chat=NS(completions=NS(create=create)))
        with patch.object(agent, "client", client), patch.object(main, "process_message", agent.process_message), \
                patch.object(web_search, "execute", discover), patch.object(web_search, "fetch_webpage", read):
            entry = page.locator("#input")
            entry.fill("/deepsearch")
            expect(page.locator(".slash-item.active .slash-name")).to_have_text("/deep_search")
            entry.press("Enter")
            expect(entry).to_have_value("/deep_search ")
            entry.fill("/deepsearch Find the workshop timetable")
            page.locator("#btnSend").click()
            try:
                expect(page.locator(".activity-list")).to_contain_text("1 read")
            finally:
                release.set()
            sources = page.locator(".answer-sources")
            expect(sources.locator("summary")).to_have_text("Sources · 1 cited · 1 more")
            self.assertEqual(create.await_args_list[0].kwargs["tool_choice"]["function"]["name"], "deep_search")
            sent = create.await_args.kwargs["messages"][-1]["content"]
            self.assertNotIn("tree_data", sent)
            self.assertIn("Saturday mornings", sent)
            for reload in (False, True):
                if reload:
                    page.reload()
                page.get_by_role("button",name="Preview source 1").click()
                self.wait_for_site()
                sources.locator("summary").click()
                expect(sources.get_by_role("button",name="Save research report")).to_be_visible()
                expect(sources.locator("a")).to_have_count(2)
                expect(sources.locator("img")).to_have_count(0)
                expect(sources).to_contain_text("studio.example · 2026-04-10 · Page read")
                expect(sources.locator('a[href="https://studio.example/schedule"]')).to_have_attribute("rel", "noopener noreferrer")
                expect(sources).to_contain_text("Reserve seats through Friday")
                expect(page.locator(".activity-list")).to_contain_text("Read 2 of 2 sources")

    def test_real_tool_stream_and_saved_activity(self):
        import agent
        import asyncio
        from types import SimpleNamespace as NS
        from unittest.mock import AsyncMock
        release = threading.Event()
        page = self.page

        class Stream:
            def __init__(self, call=None):
                self.call = call

            async def close(self):
                pass

            async def __aiter__(self):
                if self.call:
                    delta = NS(content=None, tool_calls=[self.call])
                    yield NS(choices=[NS(delta=delta, finish_reason="tool_calls")])
                else:
                    delta = NS(content="<think>private</think>Summary ready.", tool_calls=None)
                    yield NS(choices=[NS(delta=delta, finish_reason="stop")])

        async def search(**kwargs):
            await asyncio.to_thread(release.wait, 5)
            return {"source_type":"search_snippets", "results": [
                {"title":"one", "href":"https://studio.example/info", "snippet":"Confirmed times"},
                {"title":"unsafe", "href":"javascript:alert(7)"}]}

        calls = [NS(index=0, id=str(i), function=NS(name="web_search", arguments=json.dumps({"query":q})))
                 for i, q in enumerate(["first query", "second query"])]
        create = AsyncMock(side_effect=[Stream(c) for c in calls] + [Stream()])
        client = NS(chat=NS(completions=NS(create=create)))
        with patch.object(agent, "client", client), patch.object(main, "process_message", agent.process_message), \
                patch.dict(agent.TOOL_EXECUTORS, web_search=search):
            page.locator("#settingsButton").click()
            expect(page.locator("#temperature")).to_be_enabled()
            page.locator("#temperature").press("ArrowRight")
            page.keyboard.press("Escape")
            page.locator("#input").fill("Compare these results")
            page.locator("#btnSend").click()
            log = page.locator(".activity")
            try:
                expect(log.locator("summary")).to_contain_text("Working")
                expect(log.locator(".activity-detail")).to_have_text("first query")
                page.locator("#taskToggle").click()
                expect(page.locator("#taskCounters")).to_contain_text("1 request")
                expect(page.locator("#taskForecast")).to_contain_text("budget units")
                expect(page.locator("#taskSteps")).to_contain_text("Running")
                page.keyboard.press("Escape")
                log.locator("summary").click()
                expect(log.locator(".activity-list")).to_be_hidden()
            finally:
                release.set()
            expect(page.locator(".regen-msg-btn")).to_be_visible()
            self.assertEqual(create.await_args.kwargs["temperature"], 0.55)
            page.locator("#taskToggle").click()
            expect(page.locator("#taskPhase")).to_have_text("Finished")
            expect(page.locator("#taskForecast")).to_be_hidden()
            expect(page.locator("#taskCounters")).to_contain_text("3 requests")
            expect(page.locator("#taskSteps li")).to_have_count(2)
            page.keyboard.press("Escape")
            for reload in (False, True):
                if reload:
                    page.reload()
                expect(log).to_have_count(1)
                expect(log.locator("summary")).to_contain_text("Worked for")
                expect(log.locator(".activity-list")).to_be_hidden()
                log.locator("summary").click()
                expect(log.locator(".activity-action")).to_have_text("Ran 2 searches")
                expect(log.locator(".activity-detail")).to_have_text(["first query → 2 results", "second query → 2 results"])
                expect(page.locator(".md-content")).to_have_text("Summary ready.")
                sources = page.locator(".answer-sources")
                expect(sources.locator("summary")).to_have_text("Sources · 1")
                sources.locator("summary").click()
                expect(sources.locator("a")).to_have_count(1)
                expect(sources).to_contain_text("Search snippet")
                self.assertNotIn("private", log.inner_text())
            page.locator("#settingsButton").click()
            page.locator("#showActivity").uncheck()
            expect(log).to_be_hidden()
            page.locator("#showActivity").check()
            page.locator("#collapseActivity").uncheck()
            page.reload()
            expect(log.locator(".activity-list")).to_be_visible()

    def test_sanitizer_unavailable_falls_back_to_text(self):
        self.page.evaluate("window.DOMPurify = undefined")
        self.event(type="token", content=ANSWER)
        self.event(type="done")
        expect(self.page.locator(".md-content strong")).to_have_count(0)
        expect(self.page.locator(".md-content")).to_contain_text("**Verified**")

    def test_active_file_navigation_downloads(self):
        (config.OUTPUT_DIR / "demo.html").write_text(APP)
        with self.page.expect_download() as result:
            self.page.evaluate("location.assign('/api/download/demo.html')")
        self.assertEqual(result.value.suggested_filename, "demo.html")
        self.assertTrue(self.page.url.endswith("/"))

    def test_rich_document_formatting_has_no_active_controls(self):
        self.page.route("**/api/preview/report.docx", lambda route: route.fulfill(json={
            "success": True, "view_type": "html",
            "content": "<h2>Heading</h2><table><tr><td>Cell</td></tr></table><iframe></iframe>"
        }))
        self.page.evaluate("openFilePreview(null, 'docx', 'report.docx')")
        body = self.page.locator("#previewModalBody")
        expect(body.locator("h2")).to_have_text("Heading")
        expect(body.locator("td")).to_have_text("Cell")
        expect(body.locator("iframe")).to_have_count(0)

    def test_close_during_pending_preview(self):
        self.page.evaluate("""() => {
            const original = window.fetch;
            window.fetch = (url, options) => {
                if (url !== '/api/preview/slow.html') return original(url, options);
                return new Promise(resolve => {window.finishPreview = () => resolve({
                    ok: true, json: async () => ({success:true, view_type:'iframe_html', content:'late'})
                })});
            };
            window.pendingPreview = openFilePreview(null, 'html', 'slow.html');
        }""")
        self.page.locator("#closeModalBtn").click()
        self.page.evaluate("() => {finishPreview(); return pendingPreview}")
        expect(self.page.locator("#previewModalBody")).to_be_empty()


if __name__ == "__main__":
    unittest.main()
