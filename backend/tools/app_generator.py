"""Build app bundles only inside fresh, confined project directories."""
import asyncio
import re
import json
import posixpath
from urllib.parse import urlsplit

import generation_styles as styles
import shutil
import uuid
import zipfile
from pathlib import Path

import config
from file_store import confined_path, output_path, validate_id, open_new


def single_page_request(brief):
    """Use a flat source field only where the request calls for one HTML document."""
    if re.search(r"\b(?:multi[- ]?file|separate files|android|apk|ios project|package\.json)\b", brief, re.I):
        return False
    return bool(re.search(
        r"\b(?:one|single|self[- ]?contained|standalone|single[- ]file)\b[^.\n]{0,45}"
        r"\b(?:html|index\.html|web ?page|browser game)\b|\b(?:html|index\.html)\b[^.\n]{0,25}\b(?:single file|self[- ]?contained)\b",
        brief, re.I))


def single_page_spec(repair=False):
    # Some providers re-encode arrays as strings and truncate the inner JSON.
    spec = {"type":"function","function":{
        "name":"generate_app",
        "description":"Submit one complete offline index.html to Brave for testing and delivery.",
        "parameters":{"type":"object","required":["name","html"],"properties":{
            "name":{"type":"string","description":"Short project name using letters, digits and hyphens."},
            "html":{"type":"string","description":"Complete HTML with inline CSS, JavaScript and openchat-checks. No Markdown or file list."}
        }}
    }}
    if repair:
        props = spec["function"]["parameters"]["properties"]
        props["html"]["description"] = "Use an empty string for a repair. The rejected HTML is retained."
        props["edits"] = {"type":"array","maxItems":16,
            "description":"Fix only the broken parts of the last draft with exact, unique text replacements. Keep real gameplay checks.",
            "items":{"type":"object","required":["find","replace"],"properties":{
                "find":{"type":"string"},"replace":{"type":"string"}}}}
        spec["function"]["description"] = "Repair the retained HTML using edits and submit it to Brave again. Only rewrite html if necessary."
    return spec


def edit_page(source, edits):
    if not source or not isinstance(edits, list) or not 1 <= len(edits) <= 16:
        raise ValueError("Supply 1 to 16 edits to the rejected draft.")
    for edit in edits:
        if not isinstance(edit, dict) or not isinstance(edit.get("replace"), str):
            raise ValueError("Each edit needs find and replace strings.")
        old = edit.get("find")
        if not isinstance(old, str) or not old or source.count(old) != 1:
            raise ValueError("Match one unique fragment of the previous draft. No edits applied.")
        source = source.replace(old, edit["replace"], 1)
        if len(source) > 8*1024*1024:
            raise ValueError("Edited document exceeds browser review size.")
    return source


def check_inline_app(html):
    """Static syntax check before optional isolated browser review."""
    from bs4 import BeautifulSoup
    page = BeautifulSoup(html, "html.parser")
    if page.select_one("script[src]"):
        return html
    scripts = [s for s in page.find_all("script") if str(s.get("type","")).strip().lower()
               in ("", "text/javascript", "application/javascript", "module") and s.string]
    if not scripts:
        return html
    # Recover a CSS custom property mistakenly used as a JS paint variable.
    # Only rewrite an unambiguous, otherwise unused name in a standalone script.
    if len(scripts)==1 and page.canvas:
        script = str(scripts[0].string)
        styles = "\n".join(s.get_text() for s in page.find_all("style"))
        def paint(m):
            name = m["name"]
            if len(re.findall(rf"\b{re.escape(name)}\b",script)) != 1:
                return m[0]
            key = "--" + name[4:].replace("_","-")
            if not re.search(rf"(?<![\w-]){re.escape(key)}\s*:", styles):
                raise ValueError(f"Declare {name} before drawing or use a defined CSS color.")
            return m["prefix"] + f'getComputedStyle(document.documentElement).getPropertyValue("{key}").trim();'
        fixed = re.sub(r"(?m)^(?P<prefix>[ \t]*\w+\.(?:fillStyle|strokeStyle|shadowColor)\s*=\s*)"
                       r"(?P<name>var_\w{1,60})\s*;(?=[ \t]*$)", paint, script)
        if fixed != script and html.count(script)==1:
            html = html.replace(script,fixed,1)
            scripts[0].string = fixed
    from brave_review import prepare_inline
    return prepare_inline(html)[0]


async def execute(name: str = "app", files: list = None, description: str = "", **kwargs) -> dict:
    if isinstance(files, str):
        try:
            files = json.loads(files)
        except ValueError:
            return {"error":"Invalid files array. Submit the complete source using the tool schema."}
    if kwargs.get("_single_page"):
        if isinstance(kwargs.get("html"), str) and files is None:
            files = [{"path":"index.html","content":kwargs["html"]}]
        if not (isinstance(files,list) and len(files)==1 and isinstance(files[0],dict)
                and files[0].get("path")=="index.html"):
            return {"error":"Send the entire index.html directly in the html string."}
    theme = kwargs.get("theme")
    if theme not in styles.APP:
        theme = styles.choose("generate_app", str(description))
    websocket = kwargs.get("websocket")
    if websocket:
        await websocket.send_json({"type":"generation_progress", "stage":"Checking app files",
                                   "style":theme if theme in styles.APP else None})

    # Write files off the event loop. Report milestones as the worker reaches
    # them, keeping websocket sends ordered on the main loop.
    loop = asyncio.get_running_loop()
    updates = asyncio.Queue()

    def report(stage, detail=None):
        if websocket:
            loop.call_soon_threadsafe(updates.put_nowait, (stage, detail))

    def generate():
        project_dir = None
        created_outputs = []
        try:
            # A display name can contain spaces. Only its safe slug is used on disk.
            project_name = re.sub(r" +", "-", name.strip(" ")) if isinstance(name, str) else name
            validate_id(project_name)
            if len(project_name) > 80:
                raise ValueError("App name must be at most 80 characters")
            if not isinstance(files, list) or not 1 <= len(files) <= 200:
                raise ValueError("Provide between 1 and 200 app files")
            project_id = uuid.uuid4().hex + "_" + project_name
            target = confined_path(config.GENERATED_APPS_DIR, project_id)
            validated = []
            seen = set()
            total = 0
            # Validate the complete manifest BEFORE writing any files.
            for item in files:
                if not isinstance(item, dict) or not isinstance(item.get("content"), str):
                    raise ValueError("Each file needs a path and text content")
                path = item.get("path")
                full_path = confined_path(target, path, nested=True, allow_hidden=True)
                folded = path.casefold()
                if folded in seen or any(folded.startswith(x + "/") or x.startswith(folded + "/") for x in seen):
                    raise ValueError("Duplicate or conflicting app paths")
                seen.add(folded)
                total += len(item["content"].encode("utf-8"))
                if total > config.UPLOAD_MAX_BYTES:
                    raise ValueError("App source exceeds size limit")
                validated.append((path, full_path, item["content"]))
            if not any(content.strip() for _, _, content in validated):
                raise ValueError("Provide the complete app source, not empty files")
            for path, _, content in validated:
                if path.endswith("package.json"):
                    if not isinstance(json.loads(content), dict):
                        raise ValueError("Provide a valid package.json object")
            # Verify static local dependencies without reading the host filesystem.
            paths = {entry[0] for entry in validated}
            browser_review = None
            static = not any(p.endswith(("package.json", ".ts", ".tsx", ".jsx", ".vue")) for p in paths)
            if static:
                from bs4 import BeautifulSoup
                if paths == {"index.html"}:
                    report("Checking inline JavaScript")
                    path, full_path, html = validated[0]
                    validated[0] = (path,full_path,check_inline_app(html))
                for path, _, content in validated:
                    if not path.endswith(".html"):
                        continue
                    page = BeautifulSoup(content, "html.parser")
                    for node in page.select('script[src], link[rel~="stylesheet"][href]'):
                        url = urlsplit(node.get("src") or node.get("href") or "")
                        if url.scheme or url.netloc or not url.path.endswith((".css", ".js", ".mjs")):
                            continue
                        link = posixpath.normpath(posixpath.join(posixpath.dirname(path), url.path)).lstrip("/")
                        if link not in paths:
                            raise ValueError(f"Include the missing local dependency {link} referenced by {path}")
                if kwargs.get("_brave_review"):
                    pages = [path for path, _, _ in validated if path.lower().endswith((".html", ".htm"))]
                    if pages:
                        from brave_review import review
                        report("Testing in Brave", "Desktop and phone layout, controls and script errors")
                        extra = {"brief": kwargs.get("_review_brief", "")} if kwargs.get("_require_interaction") else {}
                        browser_review = review({p: text for p, _, text in validated},
                                                "index.html" if "index.html" in pages else pages[0], **extra)
                        if kwargs.get("_require_interaction") and any(
                                v.get("test") != "interaction plan" for v in browser_review["views"]):
                            raise ValueError("Include openchat-checks with a real move and an assertion of its visible result.")
                        report("Brave checks passed", "Desktop and phone")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.mkdir(exist_ok=False)
            project_dir = target
            report("Writing app files")
            for index, (path, full_path, content) in enumerate(validated, 1):
                full_path.parent.mkdir(parents=True, exist_ok=True)
                # Preserve the exact bytes reviewed in Brave, including LF on Windows.
                with open_new(full_path, binary=True) as handle:
                    handle.write(content.encode("utf-8"))
                if index <= 8 or index % 10 == 0 or index == len(validated):
                    report("Writing app files", f"Saved {index} of {len(validated)} files")

            report("Packaging ZIP")
            zip_name = project_id + ".zip"
            zip_path = output_path(zip_name)
            zip_path.parent.mkdir(parents=True, exist_ok=True)
            with open_new(zip_path, binary=True) as handle:
                created_outputs.append(zip_path)
                with zipfile.ZipFile(handle, "w", zipfile.ZIP_DEFLATED) as archive:
                    for path, full_path, _ in validated:
                        archive.write(full_path, path)

            preview_name = None
            html = next((content for path, _, content in validated if path == "index.html"), None)
            if html is None:
                html = next((content for path, _, content in validated if path.endswith(".html")), None)
            if html is not None:
                report("Building browser preview")
                for path, _, content in validated:
                    basename = re.escape(Path(path).name)
                    if path.endswith(".css"):
                        pattern = rf'<link[^>]+href=["\'][^"\']*{basename}["\'][^>]*>'
                        html = re.sub(pattern, lambda _: "<style>\n" + content + "\n</style>", html, flags=re.I)
                    elif path.endswith(".js"):
                        pattern = rf'<script[^>]+src=["\'][^"\']*{basename}["\'][^>]*>\s*</script>'
                        html = re.sub(pattern, lambda _: "<script>\n" + content + "\n</script>", html, flags=re.I)
                preview_name = project_id + "_preview.html"
                preview_path = output_path(preview_name)
                with open_new(preview_path, binary=True) as handle:
                    created_outputs.append(preview_path)
                    handle.write(html.encode("utf-8"))
            report("Checking app archive")
            with zipfile.ZipFile(zip_path) as archive:
                if archive.testzip() or archive.namelist() != [item[0] for item in validated]:
                    raise ValueError("App archive validation failed")
            return {"file": zip_name, "file_type": "zip", "preview_file": preview_name,
                    **({"browser_review": browser_review} if browser_review else {}),
                    "project_id": project_id, "message": f"App '{name}' generated with {len(validated)} files",
                    "files_created": [item[0] for item in validated],
                    "source_lines": [{"path": path, "lines": len(content.splitlines())}
                                     for path, _, content in validated]}
        except Exception as exc:
            for path in created_outputs:
                path.unlink(missing_ok=True)
            if project_dir is not None:
                shutil.rmtree(project_dir)
            return {"error": str(exc)}
        finally:
            if websocket:
                loop.call_soon_threadsafe(updates.put_nowait, None)

    if not websocket:
        return await asyncio.to_thread(generate)
    worker = asyncio.create_task(asyncio.to_thread(generate))
    try:
        while (update := await updates.get()) is not None:
            stage, detail = update
            await websocket.send_json({"type":"generation_progress", "stage":stage, "detail":detail})
        return await worker
    finally:
        if not worker.done():
            worker.cancel()
