"""Normalize structured Office tool arguments without interpreting code or editing prose."""
import json
import re

_MATRIX_KEY = re.compile(r'(?<!\\)"(?:table|rows|chartData)"\s*:\s*(?=\[)')
_NEXT_ROW = re.compile(r'\s*,\s*(?=\[\s*\[)')


def _repair_rows(source):
    """Recover a sequence of separately wrapped rows in an otherwise complete object.

    Some providers serialize a matrix as [["A","B"]], [["C","D"]]].
    Parse each complete wrapper as JSON so quoted brackets, commas and escaped
    text remain literal. Never guess missing cells or truncate a partial row.
    """
    decoder = json.JSONDecoder()
    pieces = []
    last = 0
    for match in _MATRIX_KEY.finditer(source):
        if match.end() < last:
            continue
        pos = match.end()
        rows = []
        while True:
            value, pos = decoder.raw_decode(source, pos)
            if not (isinstance(value, list) and len(value) == 1 and isinstance(value[0], list)):
                rows.clear()
                break
            rows.append(value[0])
            separator = _NEXT_ROW.match(source, pos)
            if not separator:
                break
            pos = separator.end()
        if len(rows) < 2:
            continue
        # The final superfluous bracket may be present or absent. Only repair
        # at an object-field boundary, then validate the entire JSON payload.
        end = re.compile(r'\s*\]?\s*(?=,|})').match(source, pos)
        if end:
            pieces.extend((source[last:match.end()], json.dumps(rows, ensure_ascii=False)))
            last = end.end()
    return "".join([*pieces, source[last:]])


def decode(value):
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return json.loads(_repair_rows(value))


def array(value, name):
    if isinstance(value, str):
        try:
            value = decode(value.strip())
        except json.JSONDecodeError as error:
            raise ValueError(f"Invalid {name}. Supply a JSON array with complete entries and one bracket pair per row.") from error
        if not isinstance(value, list):
            raise ValueError(f"Supply {name} as an array, not encoded text")
    return value


def matrix(value):
    rows = array(value, "table rows")
    if isinstance(rows, list) and rows and all(
            isinstance(row, list) and len(row) == 1 and isinstance(row[0], list) for row in rows):
        return [row[0] for row in rows]
    return rows


def sections(value, kind):
    entries = array(value, "sections")
    if not isinstance(entries, list):
        return entries
    result = []
    for section in entries:
        if not isinstance(section, dict):
            raise ValueError("Supply one object per section")
        item = section.copy()
        if "bullets" in item:
            item["bullets"] = array(item["bullets"], "bullets")
        if "table" in item:
            item["table"] = matrix(item["table"])
        if kind == "pptx" and item.get("chartData"):
            # An alternate provider spelling. Categorical comparisons need
            # an editable table, since there are no numbers to plot.
            rows = matrix(item["chartData"])
            if item.get("table") and item["table"] != rows:
                raise ValueError("Use separate slides for the chart and the table")
            item["table"] = rows
            layout = item.get("chart") or item.get("layout")
            numeric = (isinstance(rows, list) and len(rows) > 1 and
                       all(isinstance(row, list) and len(row) > 1 and
                           all(type(cell) in (int, float) for cell in row[1:]) for row in rows[1:]))
            item["layout"] = layout if numeric and layout in ("bar", "line") else "table"
        result.append(item)
    return result


def check_supplied_slides(brief, title, subtitle, items):
    """Keep explicit supplied-only briefs free of invented schedules and rate units."""
    if not re.search(r"\b(?:(?:supplied|provided|given) (?:figures|facts|data|details) only|"
                     r"only (?:use )?(?:the )?(?:supplied|provided|given) (?:figures|facts|data|details)|"
                     r"no invented details)\b", brief, re.I):
        return
    def times(value):
        # Read actual strings. A repr would escape narrow spaces in e.g. 6 pm.
        pattern = r"(?i)\b\d{1,2}(?::\d{2}(?:\s*[ap]\.?m\.?)?|\s*[ap]\.?m\.?)\b"
        return {re.sub(r"[\s.]", "", t.lower()) for t in re.findall(pattern, value)}
    allowed = times(brief)
    digits = set(re.findall(r"\b\d+\b", re.sub(r"\bslide\s+\d+","",brief,flags=re.I)))
    raw_counts = (re.search(r"\bbefore\b",brief,re.I) and re.search(r"\bafter\b",brief,re.I)
                  and not re.search(r"\b(?:per|each|daily|day|days|every|average|avg|rate)\b|/(?:day|event)\b",brief,re.I))
    def counts(value):
        if not isinstance(value, str):
            return value
        value = re.sub(r"\bdaily\s+(?=(?:\w+ ){0,1}(?:visits?|attendance|counts?|totals?|sales)\b)", "", value, flags=re.I)
        return re.sub(r"(\b\d[\d,.]*\s+(?:visits?|attendees?|participants?|sales|units?))(?:\s+per\s+|\s*/\s*)(day|event)\b",
                      r"\1", value, flags=re.I)
    date = re.compile(r"\b(?:\d{1,2}[- ./])?(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*"
                      r"\.?\s+(?:\d{1,2},?\s+)?(?:19|20)\d{2}\b|\b(?:19|20)\d{2}-\d{2}-\d{2}\b",re.I)
    def dates(value):
        return {re.sub(r"\s+", " ", m.casefold()) for m in date.findall(value)}
    supplied_dates = dates(brief)
    check = [title, subtitle]
    cleaned = []
    for item in items:
        item = item.copy()
        if item["body"]:
            # Keep supplied figures and mixed statements for explicit validation.
            item["bullets"] = [b for b in item["bullets"] if not (
                ((not allowed and times(b) and re.search(r"\b(?:hours?|opens?|slot|schedule)\b", b, re.I))
                 or (not supplied_dates and dates(b) and re.match(r"(?:launch|start|end|opening|pilot)?\s*(?:date)?\s*:",b,re.I)))
                and not digits.intersection(re.findall(r"\b\d+\b", b)))]
        if raw_counts:
            # Preserve raw before/after counts when no reporting interval was supplied.
            for key in ("body","heading","notes"):
                item[key] = counts(item[key])
            item["bullets"] = [counts(b) for b in item["bullets"]]
            item["table"] = [[counts(cell) for cell in row] for row in item["table"]]
        check.extend((item["body"],item["notes"],item["heading"],*item["bullets"]))
        check.extend(str(cell) for row in item["table"] for cell in row)
        cleaned.append(item)
    if any(times(value) - allowed for value in check):
        raise ValueError("Remove invented clock times. Use the supplied figures only.")
    if any(dates(value) - supplied_dates for value in check):
        raise ValueError("Remove invented dates. Use the supplied figures only.")
    items[:] = cleaned


def compact_exhibits(brief, items):
    """Avoid an extra slide for a repeated comparison in a fixed-length deck."""
    for item in items:
        rows = item["table"]
        if (not rows and item["layout"] == "table" and item["bullets"]
                and not re.search(r"\b(?:tables?|tabular)\b", brief, re.I)):
            item["layout"] = "auto"
        if len(rows) != 2 or not item["bullets"]:
            continue
        # Only collapse a verbatim numeric restatement of a single comparison.
        header = " ".join(map(str,rows[0])).casefold()
        if not ("before" in header and "after" in header):
            continue
        def values(s):
            return re.findall(r"-?\d[\d.,]*%?", re.sub(r"\s+%", "%", s))
        bullets = item["bullets"]
        if not all(re.fullmatch(r"(?:before|after|increase|decrease|change|growth)\s*:\s*"
                                r"[+-]?\d[\d.,]*\s*(?:%|[\w /-]{0,24})", b, re.I) for b in bullets):
            continue
        if values(" ".join(bullets)) == values(" ".join(map(str,rows[1]))):
            item["notes"] = "\n".join(filter(None,[item["notes"], *bullets]))
            item["bullets"] = []


def sheets(value):
    items = array(value, "sheets")
    if not isinstance(items, list):
        return items
    return [{**item, "rows": matrix(item.get("rows"))} if isinstance(item, dict) else item for item in items]
