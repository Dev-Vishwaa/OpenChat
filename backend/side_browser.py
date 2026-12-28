"""A local top-level Brave page. Only pixels and browser controls cross the socket."""
import asyncio
import base64
from contextlib import asynccontextmanager, suppress
import json
import math
import os
from pathlib import Path
import shutil
import sys
from urllib.parse import urlsplit

from fastapi import WebSocket, WebSocketDisconnect
from playwright.async_api import async_playwright, Error as BrowserError

from browser_network import public_network
from retrieval import canonical


def brave_binary():
    candidates = [os.getenv("OPENCHAT_CHROMIUM"), shutil.which("brave-browser"), shutil.which("brave")]
    if sys.platform == "win32":
        import winreg
        for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            with suppress(OSError):
                with winreg.OpenKey(hive, r"Software\Microsoft\Windows\CurrentVersion\App Paths\brave.exe") as key:
                    candidates.append(winreg.QueryValue(key, None))
        for key in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
            if os.getenv(key):
                candidates.append(Path(os.environ[key]) / "BraveSoftware/Brave-Browser/Application/brave.exe")
    elif sys.platform == "darwin":
        candidates.append("/Applications/Brave Browser.app/Contents/MacOS/Brave Browser")
    for path in candidates:
        if (path and Path(path).name.lower() in {"brave.exe","brave","brave-browser","brave browser"}
                and Path(path).is_file()):
            return str(path)
    raise FileNotFoundError("Brave is unavailable")


def public_url(url):
    # Validate without canonicalizing signed parameters, anchors or query order.
    return bool(canonical(url)) and urlsplit(url).scheme in ("https","http")


def number(value, lo, hi):
    if type(value) not in (int,float) or not lo <= value <= hi:
        raise ValueError
    return int(value)


def viewport(msg):
    """Bound the physical stream and compute the website's CSS layout separately."""
    width = number(msg["width"], 120, 3840)
    height = number(msg["height"], 50, 2160)
    scale = msg.get("scale", 1)
    if type(scale) not in (int, float) or not .25 <= scale <= 8:
        raise ValueError
    css_width, css_height = math.ceil(width/scale), math.ceil(height/scale)
    if css_width > 7680 or css_height > 4320:
        raise ValueError
    return width, height, scale, css_width, css_height


@asynccontextmanager
async def new_page(width, height):
    executable = brave_binary()
    async with public_network() as proxy, async_playwright() as engine:
        browser = await engine.chromium.launch(
            headless=True, executable_path=executable, chromium_sandbox=True,
            proxy=proxy, args=["--disable-background-networking", "--disable-quic", "--force-device-scale-factor=1",
                              "--force-webrtc-ip-handling-policy=disable_non_proxied_udp", "--mute-audio"])
        try:
            context = await browser.new_context(viewport={"width":width,"height":height},
                                                accept_downloads=False, permissions=[])
            page = await context.new_page()
            page.set_default_navigation_timeout(25000)
            yield page
        finally:
            await browser.close()


class Panel:
    def __init__(self, socket, page):
        self.socket = socket
        self.page = page
        self.lock = asyncio.Lock()
        self.tasks = set()
        self.closed = False
        self.history = {}
        self.pointer = False
        self.last_url = ""
        self.metrics = None

    def schedule(self, coro):
        if self.closed:
            coro.close()
            return
        async def safe():
            with suppress(BrowserError, RuntimeError, WebSocketDisconnect, OSError):
                await coro
        work = asyncio.create_task(safe())
        self.tasks.add(work)
        work.add_done_callback(self.tasks.discard)

    async def notify(self, **event):
        async with self.lock:
            await self.socket.send_json(event)

    async def frame(self, value):
        # Acknowledge only after delivery so a slow tab cannot accumulate frames.
        try:
            async with self.lock:
                await self.socket.send_bytes(base64.b64decode(value["data"]))
        finally:
            await self.cdp.send("Page.screencastFrameAck", {"sessionId":value["sessionId"]})

    async def resize(self, metrics):
        if self.metrics == metrics:
            return
        width, height, scale, css_width, css_height = metrics
        # A deviceScaleFactor alone changes screenshots but Brave's screencast
        # still uses the size of the host surface. Match that surface pixel for pixel.
        await self.cdp.send("Emulation.setDeviceMetricsOverride", {
            "width":css_width, "height":css_height, "deviceScaleFactor":scale,
            "scale":scale, "mobile":False, "dontSetVisibleSize":True})
        await self.cdp.send("Emulation.setVisibleSize", {"width":width,"height":height})
        self.metrics = metrics

    async def update(self):
        data = await self.cdp.send("Page.getNavigationHistory")
        entries = data["entries"]
        index = data["currentIndex"]
        current = entries[index]["url"]
        if not public_url(current):
            return
        self.last_url = current
        self.history = {name:entries[i]["id"] for name, i in [("back",index-1),("forward",index+1)]
                        if 0 <= i < len(entries) and public_url(entries[i]["url"])}
        await self.notify(url=current, back="back" in self.history,
                          forward="forward" in self.history, loading=False)

    async def navigate(self, url):
        if not public_url(url):
            await self.notify(error="Enter a public web address.")
            return
        self.last_url = url
        await self.notify(url=url, loading=True)
        try:
            await self.page.goto(url, wait_until="commit")
            await self.update()
        except BrowserError:
            if self.last_url == url:
                await self.notify(error="Brave could not open this page. Retry or open it in a separate tab.")

    async def popup(self, tab):
        # Keep target=_blank links in the same address bar and history.
        try:
            if tab.url == "about:blank":
                await tab.wait_for_url(lambda url: public_url(url), wait_until="commit", timeout=5000)
            if public_url(tab.url):
                await self.navigate(tab.url)
        finally:
            await tab.close()

    async def dispatch(self, msg):
        action = msg.get("action")
        if action == "open":
            self.schedule(self.navigate(msg.get("url")))
        elif action in ("back","forward") and action in self.history:
            await self.cdp.send("Page.navigateToHistoryEntry", {"entryId":self.history[action]})
        elif action == "reload" and self.last_url:
            if self.page.url != self.last_url:
                self.schedule(self.navigate(self.last_url))
            else:
                await self.notify(loading=True)
                await self.cdp.send("Page.reload")
        elif action == "resize":
            metrics = viewport(msg)
            if metrics != self.metrics:
                await self.resize(metrics)
                # Static pages may not repaint on a scale-only change.
                image = await self.cdp.send("Page.captureScreenshot", {"format":"png"})
                async with self.lock:
                    await self.socket.send_bytes(base64.b64decode(image["data"]))
        elif action in ("move","down","up","wheel"):
            mouse = self.page.mouse
            await mouse.move(number(msg["x"],0,3840),number(msg["y"],0,2160))
            if action == "wheel":
                await mouse.wheel(number(msg["dx"],-5000,5000),number(msg["dy"],-5000,5000))
            elif action == "down":
                await mouse.down(click_count=number(msg.get("count",1),1,3))
                self.pointer = True
            elif action == "up" and self.pointer:
                await mouse.up(click_count=number(msg.get("count",1),1,3))
                self.pointer = False
        elif action == "key":
            key = msg["key"]
            if key in {"Enter","Backspace","Delete","ArrowUp","ArrowDown","ArrowLeft","ArrowRight",
                       "Home","End","PageUp","PageDown","Tab","Escape","Control+a","Control+z","Shift+Tab"}:
                await self.page.keyboard.press(key)
        elif action == "text" and isinstance(msg.get("text"),str):
            value = msg["text"][:8000]
            if len(value)==1 and value.isascii() and value.isprintable():
                await self.page.keyboard.type(value)
            else:
                await self.page.keyboard.insert_text(value)
        elif action == "copy":
            selected = await self.page.evaluate("() => window.getSelection().toString().slice(0, 65536)")
            if isinstance(selected,str):
                await self.notify(selection=selected[:65536])

    async def run(self, url, metrics):
        self.cdp = await self.page.context.new_cdp_session(self.page)
        self.cdp.on("Page.screencastFrame", lambda data:self.schedule(self.frame(data)))
        self.page.on("framenavigated", lambda f:self.schedule(self.update()) if f == self.page.main_frame else None)
        self.page.on("load", lambda:self.schedule(self.update()))
        self.page.on("popup", lambda tab:self.schedule(self.popup(tab)))
        self.page.on("download", lambda download:self.schedule(
            self.notify(error="Use Open in Brave to save this download.")))
        await self.cdp.send("Page.enable")
        await self.resize(metrics)
        await self.cdp.send("Page.startScreencast", {"format":"png","everyNthFrame":1})
        self.schedule(self.navigate(url))
        try:
            while True:
                data = await self.socket.receive_text()
                if len(data) > 32768:
                    continue
                try:
                    command = json.loads(data)
                    if isinstance(command,dict):
                        await self.dispatch(command)
                except (KeyError, TypeError, ValueError, RecursionError):
                    continue
        finally:
            self.closed = True
            for task in self.tasks:
                task.cancel()
            await asyncio.gather(*self.tasks,return_exceptions=True)


_active = set()


async def browser_socket(websocket: WebSocket):
    # LocalSessionMiddleware requires the app's cookie, local peer and exact Origin.
    await websocket.accept()
    if len(_active) >= 4:
        await websocket.send_json({"error":"Close another browser panel and try again."})
        return await websocket.close()
    _active.add(websocket)
    try:
        start = await asyncio.wait_for(websocket.receive_json(),10)
        if not isinstance(start,dict) or not public_url(start.get("url")):
            raise ValueError
        metrics = viewport(start)
        async with new_page(metrics[0],metrics[1]) as page:
            await Panel(websocket,page).run(start["url"], metrics)
    except WebSocketDisconnect:
        pass
    except (BrowserError, RuntimeError, OSError, ValueError, KeyError, TypeError, asyncio.TimeoutError):
        with suppress(WebSocketDisconnect, OSError, RuntimeError):
            await websocket.send_json({"error":"Could not start the Brave panel. Open the address in Brave or retry."})
            await websocket.close()
    finally:
        _active.discard(websocket)
