"""Native Office typography, palettes and bounded input checks."""
import math
import re
import unicodedata
from visual_themes import DIRECTIONS
from dataclasses import dataclass


@dataclass(frozen=True)
class Palette:
    ink: str
    accent: str
    tint: str
    heading: str = "Calibri"
    body: str = "Calibri"

    @property
    def series(self):
        return (self.accent, self.ink, "B36B23", "6488A4", "9B5072", "549883")


PALETTES = {
    **{name:Palette(d.ink,d.accent,d.paper,d.heading,d.body) for name,d in DIRECTIONS.items()},
    "executive": Palette("102944", "006963", "E8F4F1", "Segoe UI"),
    "editorial": Palette("183741", "AB4A20", "F7EFE5", "Georgia"),
    "research": Palette("22283E", "842D4D", "F5EDF2", "Cambria", "Cambria"),
    "technical": Palette("122B3A", "1F55AD", "EAF1FC", "Arial", "Arial"),
    "minimal": Palette("20272C", "434E56", "F1F3F4", "Times New Roman", "Times New Roman"),
    "finance": Palette("0B4038", "166548", "E6F2EB"),
    "workbook": Palette("322959", "5441A2", "F1EEFF", "Trebuchet MS"),
    "travel": Palette("143D48", "A64019", "E8F4F4", "Georgia"),
    "culinary": Palette("512814", "974324", "FFF2E2", "Georgia", "Cambria"),
    "poster": Palette("1A203C", "B72D23", "FFF0E8", "Arial", "Arial"),
    "tracker": Palette("273454", "4A4E9F", "EEF0FE"),
    "dashboard": Palette("133847", "007777", "E2F4F5"),
    "data": Palette("243343", "315681", "EEF3F9"),
}
PLACEHOLDER = re.compile(r"(?i)^(?:lorem ipsum\b.*|(?:insert|add|enter|write|your)\s+(?:your\s+)?(?:content|text|title|summary|details|data|description|heading)(?: here)?|tbd|todo|placeholder|coming soon|sample text|slide \d+|\.{3}|…)\s*[.!]?$")


def text(value, limit=20000):
    if not isinstance(value, str) or len(value) > limit or re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", value):
        raise ValueError(f"Use printable text of at most {limit} characters")
    return value.strip()


def filler(value):
    return bool(PLACEHOLDER.fullmatch(value.strip(" []{}<>*_\n\t")))


def matrix(rows, limit=5000, columns=64):
    if not isinstance(rows, list) or not 1 <= len(rows) <= limit:
        raise ValueError(f"Provide a header and up to {limit - 1} data rows")
    for i, row in enumerate(rows):
        if not isinstance(row, list) or not 1 <= len(row) <= columns or len(row) != len(rows[0]):
            raise ValueError(f"Row {i+1} must match the header width (up to {columns} columns)")
        for value in row:
            if isinstance(value, str):
                text(value, 32767)
            elif value is not None and (type(value) not in (int, float, bool) or not math.isfinite(value)):
                raise ValueError("Table cells need finite numbers, plain text, booleans or null")
    if any(v is None or not str(v).strip() for v in rows[0]):
        raise ValueError("Label each table column")
    return rows


def validate_sections(sections, kind):
    if not isinstance(sections, list) or not 1 <= len(sections) <= 80:
        raise ValueError("Supply 1 to 80 complete sections")
    seen = set()
    clean = []
    for i, source in enumerate(sections, 1):
        if not isinstance(source, dict):
            raise ValueError("Use an object for each section")
        item = {key: text(source.get(key, "")) for key in ("body", "notes", "takeaway")}
        heading = text(source.get("heading", ""), 220)
        item["heading"] = heading
        bullets = source.get("bullets", [])
        if not isinstance(bullets, list) or len(bullets) > 100:
            raise ValueError("Use up to 100 bullets per section")
        items = [re.sub(r"^[-*•]\s+", "", text(b, 2000)) for b in bullets]
        # Remove redundant list markers only for a genuine 1, 2, ... sequence.
        if len(items) > 1 and all(re.match(rf"^0*{n}[.)]\s+", v) for n, v in enumerate(items, 1)):
            items = [re.sub(r"^\d+[.)]\s+", "", v) for v in items]
        item["bullets"] = items
        table = source.get("table")
        item["table"] = [] if table is None or table == [] else matrix(table, 200, 8)
        if item["table"] and len(item["table"]) < 2:
            raise ValueError(f"Add data beneath the table header in section {i}")
        body = [item["body"], *item["bullets"]]
        if kind == "docx":
            body.append(item["takeaway"])
        if (not any(body) and not item["table"]) or any(filler(v) for v in [heading, *body]) or "" in item["bullets"]:
            raise ValueError(f"Replace empty or placeholder content in section {i} with specific evidence, examples or actions")
        key = (heading.casefold(), " ".join(" ".join(body).casefold().split()), str(item["table"]))
        if key in seen:
            raise ValueError(f"Section {i} repeats an earlier section. Consolidate or add distinct content")
        seen.add(key)
        item["level"] = source.get("level", 1)
        item["layout"] = source.get("layout", "auto")
        if item["level"] not in (1, 2, 3):
            raise ValueError("Use heading levels 1 to 3")
        clean.append(item)
    return clean


def schedule(items):
    """Identify concise time-led lists without reordering or guessing times."""
    if not 3 <= len(items) <= 6:
        return []
    parts = []
    for item in items:
        match = re.fullmatch(r"((?:[01]?\d|2[0-3]):[0-5]\d(?:\s*[ap]\.?m\.?)?|(?:1[0-2]|[1-9])\s*[ap]\.?m\.?)\s*(?:[-–—:|]\s*|\s+)(.{1,62})",item.strip(),re.I)
        if not match or display_width(match[1])>12 or display_width(match[2])>58:
            return []
        parts.append(match.groups())
    return parts


def display_width(value):
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in str(value))


def column_fractions(rows):
    weights = [min(34, max(9, max(display_width(v) for v in col))) for col in zip(*rows)]
    return [v / sum(weights) for v in weights]


def numeric_columns(rows):
    return [all(numeric(v) or v in (None, "") for v in col[1:]) for col in zip(*rows)]


def numeric(value):
    return type(value) in (int, float) or isinstance(value, str) and bool(re.fullmatch(r"[-+($€£₹ ]*\d[\d,. %)]*", value))
