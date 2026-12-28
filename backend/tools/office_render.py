"""Read-only Office print previews. No external viewer, no public conversion files."""
from collections import OrderedDict
from contextlib import contextmanager
from dataclasses import dataclass
from io import BytesIO
import json
import logging
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import zipfile

from lxml import etree
from pypdf import PdfReader

from file_store import resolve_file

LOG = logging.getLogger(__name__)
FORMATS = {".docx": "word/document.xml", ".pptx": "ppt/presentation.xml", ".xlsx": "xl/workbook.xml"}
MAX_BYTES = 64 * 1024 * 1024
_LOCK = threading.Lock()
_RENDER = threading.Lock()
_RASTER = threading.BoundedSemaphore(2)
_cache = OrderedDict()
_FORBIDDEN_FIELD = re.compile(r"\b(?:DDE(?:AUTO)?|INCLUDETEXT|INCLUDEPICTURE|DATABASE|LINK|RD)\b", re.I)
_EXTERNAL_FORMULA = re.compile(r"\b(?:WEBSERVICE|RTD|IMAGE|STOCKHISTORY|CALL|REGISTER\.ID|EXEC|CUBE\w*)\s*\(|\|[^!]+!", re.I)


def check_package(data, suffix, nested=False):
    """Decline active content and external resources before starting desktop Office."""
    with zipfile.ZipFile(BytesIO(data)) as archive:
        names = set(archive.namelist())
        if (len(names) != len(archive.infolist()) or len(names) > 4096 or FORMATS[suffix] not in names
                or "[Content_Types].xml" not in names
                or sum(p.file_size for p in archive.infolist()) > 96 * 1024 * 1024):
            raise ValueError("Invalid Office package")
        parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)
        for part in names:
            name = part.lower()
            if (name.startswith(("/", "\\")) or ".." in name.split("/") or "\\" in name
                    or any(m in name for m in ("vbaproject", "activex/", "externallinks/", "connections.xml",
                                               "querytables/", "macrosheets/", "oleobject", "altchunk", "webextensions/"))):
                raise ValueError("Unsupported embedded content")
            if "/embeddings/" in name:
                if nested or not name.endswith(".xlsx"):
                    raise ValueError("Unsupported embedded object")
                check_package(archive.read(part), ".xlsx", True)
            elif name.endswith((".xml",".rels")):
                root = etree.fromstring(archive.read(part), parser=parser)
                if root.getroottree().docinfo.doctype:
                    raise ValueError("External XML declarations are disabled")
                if name.endswith(".rels"):
                    for rel in root:
                        target = rel.get("Target", "").strip()
                        kind = rel.get("Type", "").rsplit("/",1)[-1].lower()
                        if kind in ("oleobject", "attachedtemplate", "afchunk", "vbaproject"):
                            raise ValueError("Unsupported Office relationship")
                        if (rel.get("TargetMode","").lower() == "external" or ":" in target
                                or target.startswith(("//", "\\"))):
                            if kind != "hyperlink" or not target.lower().startswith(("https://", "http://", "mailto:")):
                                raise ValueError("External resources are disabled")
                elif name == "[content_types].xml":
                    if any("macroenabled" in n.get("ContentType","").lower() for n in root):
                        raise ValueError("Macro-enabled packages are disabled")
                elif name.startswith("word/"):
                    codes = "".join(n.text or "" for n in root.iter("{*}instrText"))
                    codes += " ".join(v for n in root.iter("{*}fldSimple") for k,v in n.attrib.items() if k.endswith("}instr"))
                    if _FORBIDDEN_FIELD.search(codes):
                        raise ValueError("Linked fields are disabled")
                elif name.startswith("xl/"):
                    if any(_EXTERNAL_FORMULA.search(n.text or "") for tag in ("f","definedName","formula","formula1","formula2")
                           for n in root.iter("{*}" + tag)):
                        raise ValueError("External calculations are disabled")


@dataclass
class Render:
    key: tuple
    parts: list
    raster: bool

    @property
    def size(self):
        return sum(len(p[1]) for p in self.parts)

    def manifest(self, token):
        path = self.key[0]
        return {"success":True, "filename":path.name, "file_type":path.suffix.lower()[1:],
                "view_type":"office", "render_id":token, "raster":self.raster,
                "parts":[{"name":name, "pages":len(ratios), "ratios":ratios, "focus":focus}
                         for name, _, ratios, focus in self.parts]}


def sheet_focus(pdf):
    """Use the actual printed type size to choose a legible initial zoom."""
    from statistics import median
    first = pdf.pages[0]
    width, height = float(first.cropbox.width), float(first.cropbox.height)
    sizes, positions = [], []
    def visit(value, matrix, text, font, size):
        if not value.strip() or size <= 0:
            return
        x = text[4] * matrix[0] + text[5] * matrix[2] + matrix[4]
        y = text[4] * matrix[1] + text[5] * matrix[3] + matrix[5]
        if 0 < x < width and height * .06 < y < height:
            sizes.append(size)
            positions.append((x, height-y))
    try:
        first.extract_text(visitor_text=visit)
        if sizes and not first.rotation:
            return {"width":round(width * 13 / median(sizes)),
                    "left":min(p[0] for p in positions) / width,
                    "top":min(p[1] for p in positions) / height}
    except Exception:
        # Image-only or unusual pages can always start at fit-to-width.
        pass
    return None


def version(path):
    info = path.stat()
    return path, info.st_size, info.st_mtime_ns, info.st_ino


@contextmanager
def preview_folder(parent):
    # Office sometimes releases its temporary diagnostics just after COM exits.
    # Remove the private copy immediately and retry only this worker's folder.
    temp = tempfile.TemporaryDirectory(prefix=".preview-", dir=parent, ignore_cleanup_errors=True)
    try:
        yield temp.name
    finally:
        for delay in (0, .1, .25, .5, 1, 2):
            if delay:
                time.sleep(delay)
            temp.cleanup()
            if not os.path.lexists(temp.name):
                break
        else:
            LOG.warning("An Office preview temporary folder is still locked")


def render_copy(path, key):
    if key[1] > 24 * 1024 * 1024:
        raise ValueError("Document too large for desktop preview")
    rendered = render_bytes(path.read_bytes(), path.suffix.lower(), path.parent)
    if version(path) != key:
        raise ValueError("Source changed during preview")
    rendered.key = key
    return rendered


def render_bytes(data, suffix, parent):
    check_package(data, suffix)
    worker = Path(__file__).with_name("office_worker.py").resolve()
    with preview_folder(parent) as folder:
        root = Path(folder)
        (root / ("source" + suffix)).write_bytes(data)
        # Only pass the Windows environment needed by COM. Never pass provider secrets.
        keys = {"PATH","SYSTEMROOT","USERPROFILE","LOCALAPPDATA","APPDATA","PROGRAMFILES","PROGRAMFILES(X86)",
                "WINDIR","COMSPEC","HOMEDRIVE","HOMEPATH","USERNAME","SYSTEMDRIVE"}
        env = {k:v for k,v in os.environ.items() if k.upper() in keys}
        env.update(TEMP=folder, TMP=folder)
        subprocess.run([sys.executable, "-I", "-B", str(worker), suffix[1:]], cwd=folder, env=env,
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       timeout=60, check=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        names = json.loads((root/"parts.json").read_text("utf-8"))
        if not names or len(names) > 40:
            raise ValueError("No visible pages")
        parts = []
        total = 0
        for index, name in enumerate(names):
            source = root / f"{index}.pdf"
            total += source.stat().st_size
            if total > MAX_BYTES or source.is_symlink():
                raise ValueError("Oversized Office preview")
            data = source.read_bytes()
            pdf = PdfReader(BytesIO(data))
            ratios = []
            for page in pdf.pages:
                ratio = float(page.cropbox.width) / float(page.cropbox.height)
                ratios.append(round(1/ratio if page.rotation % 180 else ratio, 6))
            if not ratios:
                raise ValueError("Empty Office printout")
            parts.append((name, data, ratios, sheet_focus(pdf) if suffix == ".xlsx" else None))
    return Render((), parts, bool(shutil.which("pdftoppm")))


def inspect_generated(data, suffix, parent):
    """Only for internally constructed native files. Never auto-open arbitrary scripts or uploads."""
    if sys.platform != "win32" or len(data) > 24 * 1024 * 1024:
        return None
    with _RENDER:
        try:
            return render_bytes(data, suffix, parent)
        except (OSError, subprocess.SubprocessError) as exc:
            LOG.info("Desktop print engine unavailable for %s (%s)", suffix, type(exc).__name__)
            return None


def remember(rendered):
    token = secrets.token_hex(16)
    with _LOCK:
        while _cache and (len(_cache) >= 8 or sum(c.size for c in _cache.values()) + rendered.size > MAX_BYTES):
            _cache.popitem(last=False)
        _cache[token] = rendered
    return rendered.manifest(token)


def manifest(reference):
    if sys.platform != "win32" or Path(reference).suffix.lower() not in FORMATS:
        return None
    try:
        path = resolve_file(reference)
        with _RENDER:
            key = version(path)
            with _LOCK:
                for token, cached in list(_cache.items()):
                    if key == cached.key:
                        _cache.move_to_end(token)
                        return cached.manifest(token)
            rendered = render_copy(path, key)
            return remember(rendered)
    except Exception as exc:
        LOG.info("Desktop preview unavailable for %s (%s)",Path(reference).suffix.lower(),type(exc).__name__)
        return None


def page(token, part, number):
    """Page numbers start at one. Page zero is the native PDF for browser viewing."""
    with _LOCK:
        entry = _cache.get(token)
    if not entry or not 0 <= part < len(entry.parts):
        return None
    path = entry.key[0]
    try:
        if version(resolve_file(path.name)) != entry.key:
            return None
    except (OSError, ValueError):
        return None
    _, pdf, ratios, _ = entry.parts[part]
    if number == 0:
        return pdf, "application/pdf"
    if not entry.raster or not 1 <= number <= len(ratios):
        return None
    with _RASTER:
        process = subprocess.run(["pdftoppm", "-f", str(number), "-l", str(number), "-singlefile",
                                  "-scale-to", "1920", "-png", "-"], input=pdf, capture_output=True,
                                 check=True, timeout=15, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if not process.stdout.startswith(b"\x89PNG"):
            raise ValueError("No image returned")
        return process.stdout, "image/png"
