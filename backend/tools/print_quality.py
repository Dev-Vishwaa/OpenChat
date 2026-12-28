"""Inspect local printouts before publishing. Never open URLs or untrusted Office files."""
from dataclasses import dataclass
from io import BytesIO
from statistics import median
import re
import shutil
import subprocess

from lxml import etree
from pypdf import PdfReader


@dataclass(frozen=True)
class Review:
    pages: int
    issues: tuple = ()
    sparse_tail: bool = False
    geometry: bool = False
    balance: float = 1.0


def balance(lengths):
    """Relative last-page density. Only compare alternative layouts of the same content."""
    if len(lengths) < 2 or not max(lengths[:-1]):
        return 1.0
    return min(1.0, lengths[-1] / max(1, median(lengths[:-1])))


def collisions(words):
    # Compare actual glyph bounds, not the overlapping frames used for slide art.
    # Ignore ligatures, punctuation and small intersections caused by kerning.
    active = []
    for left, top, right, bottom, value in sorted(words, key=lambda w: w[1]):
        if len(value) < 2 or bottom - top < 3 or right - left < 3:
            continue
        active = [w for w in active if w[3] > top]
        for x, y, end, base, earlier in active:
            dx, dy = min(right, end) - max(left, x), min(bottom, base) - top
            if (dx > .58 * min(end - x, right - left) and
                    dy > .62 * min(bottom - top, base - y) and value != earlier):
                return True
        active.append((left, top, right, bottom, value))
    return False


def _geometry(data):
    # -bbox (not -bbox-layout) retains separate words on top of one another.
    if not shutil.which("pdftotext"):
        return None
    try:
        result = subprocess.run(["pdftotext", "-bbox", "-enc", "UTF-8", "-", "-"],
            input=data, capture_output=True, check=True, timeout=12,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if len(result.stdout) > 24 * 1024 * 1024:
            return None
        root = etree.fromstring(result.stdout, etree.XMLParser(
            no_network=True, resolve_entities=False, load_dtd=False, recover=True))
        pages = []
        for node in root.iter("{*}page"):
            words = [(*(float(w.attrib[k]) for k in ("xMin","yMin","xMax","yMax")), w.text or "")
                     for w in node.iter("{*}word")]
            pages.append((float(node.attrib["width"]), float(node.attrib["height"]), words))
        return pages or None
    except (ValueError, KeyError, AttributeError, OSError, subprocess.SubprocessError, etree.XMLSyntaxError):
        return None


def inspect_print(data, kind, expected=None):
    layout = _geometry(data)
    issues, lengths = [], []
    if layout is None:
        reader = PdfReader(BytesIO(data))
        lengths = [len(page.extract_text().strip()) for page in reader.pages]
    else:
        for index, (width, height, words) in enumerate(layout, 1):
            body = [word for word in words if word[1] < height * .93 or kind == "pptx"]
            lengths.append(sum(len(w[-1]) for w in body))
            if any(x < -2 or y < -2 or r > width+2 or b > height+2 for x,y,r,b,_ in words):
                issues.append(f"page {index} has text outside the printable area")
            if kind in {"docx","pptx"} and not body:
                issues.append(f"page {index} has no printed text")
            if collisions(words):
                issues.append(f"page {index} has overlapping text")
            if kind == "xlsx":
                if any(re.fullmatch(r"#{4,}", w[-1]) for w in body):
                    issues.append(f"page {index} has a value too wide for its column")
                if len(body) >= 6 and median(b-y for _,y,_,b,_ in body) < 6.5:
                    issues.append(f"page {index} scales worksheet text too small")
    if not lengths or (expected is not None and len(lengths) != expected):
        issues.append("the number of printed pages differs from the source")
    sparse = len(lengths) > 1 and lengths[-1] < min(320, max(lengths) * .22)
    return Review(len(lengths), tuple(issues), sparse, bool(layout), balance(lengths))


def inspect_office(render, kind, count):
    if kind == "xlsx" and len(render.parts) != count:
        raise ValueError("Not all worksheets could be printed")
    reviews = [inspect_print(pdf, kind, count if kind == "pptx" else len(ratios))
               for _, pdf, ratios, _ in render.parts]
    return Review(sum(r.pages for r in reviews), tuple(i for r in reviews for i in r.issues),
                  kind == "docx" and any(r.sparse_tail for r in reviews),
                  all(r.geometry for r in reviews), min((r.balance for r in reviews), default=1.0))
