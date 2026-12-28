"""Display-only telemetry for streamed tool JSON. Never execute partial arguments."""
import asyncio
import json
from time import monotonic

from activity import filename

STAGES = {
    "generate_app": "Drafting app files",
    "generate_doc": "Drafting Word content",
    "generate_excel": "Preparing workbook data",
    "generate_ppt": "Drafting slides",
    "generate_image": "Drafting image prompt",
    "generate_pdf": "Drafting PDF content",
    "run_code": "Writing code",
}

WAIT_INTERVAL = 5.0


class PdfStream:
    """Progress before a model emits structured arguments, including buffered streams."""
    def __init__(self, websocket, phase):
        self.websocket = websocket
        self.phase = phase
        self.updates = 0
        self.last = None

    async def status(self, label):
        await self.websocket.send_json({"type":"model_status", "label":label, "live":True})

    async def planning(self):
        # Count stream events only. Never copy reasoning text into UI or history.
        self.updates += 1
        now = monotonic()
        if self.last is None or now - self.last >= .75:
            self.last = now
            await self.status(f"{self.phase} · {self.updates:,} model update" + ("s" if self.updates != 1 else ""))

    async def wait(self, response, timeout):
        # The provider timeout covers the whole wait, not each status tick.
        task = asyncio.ensure_future(asyncio.wait_for(response, timeout))
        start = monotonic()
        try:
            while not (await asyncio.wait({task}, timeout=WAIT_INTERVAL))[0]:
                self.last = None
                await self.status(f"Waiting for model data · {monotonic()-start:.0f}s since last update")
            return task.result()
        finally:
            if not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)


class DraftProgress:
    """Track JSON keys, file boundaries and counts across arbitrarily split chunks.

    Never buffer source text, prompts or cell values here. Only decoded app file
    basenames and counts are allowed to reach activity events.
    """
    def __init__(self, tool):
        self.tool = tool
        self.stack = []
        self.key = None
        self.in_string = self.escape = self.is_key = False
        self.capture = None
        self.size = self.rows = self.sections = 0
        self.paragraphs = 0
        self.tag = ""
        self.files = []
        self.current = None
        self.last = None

    def feed(self, chunk):
        self.size += len(chunk)
        changed = False
        for c in chunk:
            if self.in_string:
                if self.escape or c != '"':
                    if self.tool == "generate_pdf" and self.key == "html_content":
                        # Count only closing tags, even if split across chunks.
                        # Retain a possible tag prefix, never the surrounding text.
                        tag = self.tag + c.lower()
                        if tag in ("</p>", "</h2>"):
                            self.paragraphs += int(tag == "</p>")
                            self.sections += int(tag == "</h2>")
                            changed = True
                        self.tag = tag if tag in ("<", "</", "</p", "</h", "</h2") else ("<" if c == "<" else "")
                    if self.capture is not None:
                        self.capture = self.capture + c if len(self.capture) < 512 else None
                    if self.current and self.key in ("content","html"):
                        self.current["started"] = True
                        if self.escape and c == "n":
                            self.current["lines"] += 1
                            self.current["newline"] = True
                        elif c != "\\" or self.escape:
                            self.current["newline"] = False
                    self.escape = not self.escape and c == "\\"
                    continue
                self.in_string = False
                if self.is_key:
                    self.key = self.capture
                elif self.current and self.key == "path" and self.capture:
                    try:
                        self.current["name"] = filename(json.loads('"' + self.capture + '"'))
                        changed = True
                    except ValueError:
                        pass
                if not self.is_key:
                    self.key = None
                self.capture = None
                continue
            if c == '"':
                self.in_string = True
                self.is_key = bool(self.stack and self.stack[-1][0] == "{" and self.key is None)
                if self.tool == "generate_app" and len(self.stack) == 1 and self.key == "html":
                    self.current = {"name":"index.html","lines":0,"started":False,"newline":False}
                    self.files.append(self.current)
                    changed = True
                self.capture = "" if self.is_key or (self.current and self.key == "path") else None
            elif c in "[{":
                parent = self.stack[-1][1] if self.stack else None
                if parent == "files" and c == "{" and self.tool == "generate_app":
                    self.current = {"name":"", "lines":0, "started":False, "newline":False}
                    self.files.append(self.current)
                elif parent == "sections" and c == "{":
                    self.sections += 1
                    changed = True
                elif parent == "rows" and c == "[":
                    self.rows += 1
                self.stack.append((c, self.key))
                self.key = None
            elif c in "]}":
                if self.stack:
                    self.stack.pop()
                    if self.stack and self.stack[-1][1] == "files":
                        self.current = None
                        changed = True
                self.key = None
            elif c == ",":
                self.key = None

        now = monotonic()
        if self.last is not None and not changed and now - self.last < .22:
            return None
        self.last = now
        items = []
        if self.files:
            if len(self.files) > 8:
                items.append(f"{len(self.files)-8} earlier files")
            for i, item in enumerate(self.files[-8:], max(1, len(self.files)-7)):
                name = item["name"] or f"File {i}"
                n = item["lines"] + int(item["started"] and not item["newline"])
                items.append(f"{name}  +{n}" if n else name)
        if self.sections:
            items.append(f"Heading {self.sections}" if self.tool == "generate_pdf" else f"Section {self.sections}")
        if self.paragraphs:
            items.append(f"{self.paragraphs} paragraph" + ("s" if self.paragraphs != 1 else "") + " drafted")
        if self.rows:
            items.append(f"Row {self.rows}")
        items.append(f"{self.size:,} characters received")
        return {"type":"generation_progress", "stage":STAGES[self.tool], "draft":items}
