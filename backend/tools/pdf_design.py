"""Turn model-supplied content into a self-contained, flowing print document."""
import re
from base64 import b64encode
from pathlib import Path

from bs4 import BeautifulSoup, Tag
from pdf_styles import CHOICES, infer_style
from visual_themes import DIRECTIONS
from .cover_art import ornament
from . import book_layout
from .office_design import schedule

STYLESHEET = Path(__file__).with_name("pdf_print.css").read_text("utf-8")

# Decorative vector artwork for reflective essays and outdoor guides. It
# scales with the page and needs no network requests or image generation.
HORIZON = """<svg viewBox="0 0 184 148" aria-hidden="true" xmlns="http://www.w3.org/2000/svg">
<defs><clipPath id="horizon"><circle cx="94" cy="74" r="68"/></clipPath></defs>
<g clip-path="url(#horizon)">
<rect width="184" height="148" fill="#eff4e9"/>
<circle cx="113" cy="55" r="25" fill="#e8a452"/>
<path d="M0 92 Q30 40 74 63 T184 54 V160 H0" fill="#9ac5b3"/>
<path d="M0 56 Q46 57 93 91 T184 69 V160 H0" fill="#488d85"/>
<path d="M0 120 Q70 103 109 82 T184 72 V160 H0" fill="#115861"/>
<path d="M0 96 Q67 89 108 115 T184 98 V160 H0" fill="#102f3b"/>
<g stroke="#f8e4be" stroke-width=".85" fill="none">
<path d="M8 129 Q56 88 123 95 T174 76"/><path d="M15 134 Q67 93 124 99 T174 82"/>
<path d="M15 140 Q74 99 128 103 T174 88"/></g></g>
<g fill="none" stroke="#163c42" stroke-width="1.4" stroke-linecap="round">
<path d="M40 41q7-2 11 2q1-5 8-7"/><path d="M62 31q5-1 8 2q1-4 6-5"/>
<path d="M61 48q4-1 6 1q1-3 5-4"/></g></svg>"""


ROUTE_MAP = """<svg viewBox="0 0 184 148" aria-hidden="true" xmlns="http://www.w3.org/2000/svg">
<defs><clipPath id="map-shape"><path d="M8 24 62 9 119 25 174 9V122L119 138 62 122 8 138Z"/></clipPath></defs>
<g clip-path="url(#map-shape)">
<rect width="184" height="148" fill="#f8efdc"/>
<path d="M-4 68 41 13 89 0 62 43 29 48 22 78ZM111 114 136 74 163 101 123 158Z" fill="#bed2aa"/>
<path d="M134 -9 Q157 32 118 51 T84 95 T40 157" stroke="#78b4bd" stroke-width="17" fill="none"/>
<path d="M8 40 93 86 170 55M24 133 68 45 176 96M51 3 96 68 3 110" fill="none" stroke="white" stroke-width="5"/>
<path d="M62 4 119 18V144L62 132Z" fill="#103f42" opacity=".08"/>
<path d="M36 99C8 50 81 21 75 67S151 78 143 46" fill="none" stroke="#244749" stroke-width="3" stroke-dasharray="5 4"/>
</g>
<g fill="#c3522d" stroke="#fff" stroke-width="2">
<path d="M36 101C28 91 23 85 23 78a13 13 0 0 1 26 0q0 9-13 23Z"/>
<path d="M143 49C135 39 130 33 130 26a13 13 0 0 1 26 0q0 9-13 23Z"/></g>
<circle cx="36" cy="78" r="4.5" fill="white"/><circle cx="143" cy="26" r="4.5" fill="white"/></svg>"""


def _short_sections(soup, body):
    """Pair only short peer sections. Long prose, lists and tables stay full width."""
    headers = body.find_all("h2")
    if not 4 <= len(headers) <= 10:
        return
    numbered = all(h.string and re.match(rf"^\s*{i}[.):]\s+", h.string)
                   for i, h in enumerate(headers, 1))
    if not numbered and any(re.match(r"\s*(?:\d+[.):]|[A-Z]\.)\s", h.get_text()) for h in headers):
        return
    # Accept both bare h2 + p and sections wrapped in individual divs.
    items = []
    for h in headers:
        if h.parent.name in {"section", "div"} and h.parent.find_all("h2") == [h]:
            item = h.parent
            parts = list(item.find_all(recursive=False))
            if len(parts) != 2 or parts[0] != h or parts[1].name != "p":
                return
            items.append([item])
        else:
            p = h.find_next_sibling()
            if not p or p.name != "p":
                return
            items.append([h, p])

    parent = items[0][0].parent
    if not all(node.parent is parent for group in items for node in group):
        return
    if any(len(group[-1].get_text(strip=True)) > 340 for group in items):
        return
    elements = [node for group in items for node in group]
    siblings = [n for n in parent.contents if isinstance(n, Tag) or str(n).strip()]
    start = next(i for i, n in enumerate(siblings) if n is elements[0])
    if siblings[start:start + len(elements)] != elements:
        return

    grid = soup.new_tag("div", attrs={"class": "print-grid"})
    elements[0].insert_before(grid)
    for index, group in enumerate(items, 1):
        block = soup.new_tag("section", attrs={"class": "print-item"})
        block.append(soup.new_tag("span", attrs={"class": "print-index"}))
        if numbered:
            h = headers[index - 1]
            number, title = h.string.strip().split(maxsplit=1)
            block.span.string = number
            h.string = title
        else:
            block.span.string = f"{index:02d}"
        for node in group:
            block.append(node.extract())
        grid.append(block)


def content_style(body, heading):
    title = heading.get_text(" ", strip=True) if heading else ""
    style = infer_style(title)
    if style:
        return style
    labels = " ".join(h.get_text(" ", strip=True) for h in body.select("h2,h3,caption,th")[:40])
    if body.find("pre"):
        return "technical"
    if re.search(r"\b(?:ingredients|method|directions)\b", labels, re.I) and body.find("ol"):
        return "culinary"
    if re.search(r"\bday\s+(?:1|one)\b", labels, re.I) and re.search(r"\bday\s+(?:2|two)\b", labels, re.I):
        return "travel"
    if body.find("table") and re.search(r"\b(?:amount|expenses|income|total cost|currency|spend)\b", labels, re.I):
        return "finance"
    if re.search(r"\b(?:references|methodology|abstract)\b", labels, re.I):
        return "research"
    return infer_style(labels) or ("technical" if body.select_one("table,code") else "editorial")


def _align_columns(table):
    # Use the entire column so a blank first value or a page break cannot change alignment.
    rows = [r.find_all(["th", "td"], recursive=False) for r in table.find_all("tr")]
    if len(rows) < 2 or table.select_one("[colspan], [rowspan]") or len({len(r) for r in rows}) != 1:
        return
    for column in zip(*rows):
        values = [c.get_text(strip=True) for c in column if c.name == "td" and c.get_text(strip=True)]
        if values and all(re.fullmatch(r"[\s\d$€£¥₹,().%+\-−–—]+", v) for v in values):
            for cell in column:
                cell["class"] = [*cell.get("class", []), "numeric-column"]


def _cover(soup, heading, lead, theme, picture=None):
    wrapper = soup.new_tag("div", attrs={"class": "print-cover"})
    heading.insert_before(wrapper)
    copy = soup.new_tag("div", attrs={"class": "print-cover-text"})
    copy.append(heading.extract())
    if lead and "print-lead" in lead.get("class", []) and len(lead.get_text(strip=True)) <= 185:
        copy.append(lead.extract())
    art = soup.new_tag("div", attrs={"class": "print-cover-art"})
    if picture:
        wrapper["class"] = ["print-cover", "with-picture"]
        payload = "data:image/png;base64," + b64encode(picture.png).decode("ascii")
    else:
        payload = "data:image/jpeg;base64," + b64encode(ornament(theme, banner=theme == "grove")).decode("ascii")
    art.append(soup.new_tag("img", src=payload, alt=picture.alt if picture else ""))
    wrapper.extend([copy, art])


def prepare(html, theme="auto", orientation="auto", art=None):
    """Return printable HTML and the name of the layout actually used."""
    if not isinstance(html, str) or not html.strip() or len(html) > 2_000_000:
        raise ValueError("Supply complete, self-contained HTML under two million characters.")
    if re.search(r"<(?:html|body)\b", html, re.I) and not re.search(r"</(?:body|html)\s*>", html, re.I):
        raise ValueError("The HTML document is incomplete. Finish all sections and close the body.")
    soup = BeautifulSoup(html, "html.parser")
    if not soup.html:
        root = soup.new_tag("html")
        for node in list(soup.contents):
            root.append(node.extract())
        soup.append(root)
    root = soup.html
    if not root.head:
        root.insert(0, soup.new_tag("head"))
    if not root.body:
        body = soup.new_tag("body")
        for node in list(root.contents):
            if node is not root.head:
                body.append(node.extract())
        root.append(body)
    body = root.body
    for node in soup.select("script, iframe, object, embed, link, base, meta, noscript, template"):
        node.decompose()
    if art and art.session.omit:
        for node in body.select("img,svg"):
            node.decompose()
    # A model may refer to the proposed illustration by an invented local
    # filename. Only the structured, validated subject goes to the provider.
    # Never resolve a model path, fetch a URL or replace a supplied source.
    commissioned = bool(art and art.eligible and art.session.explicit and art.subject
                        and theme != "custom" and body.find("h1"))
    images = body.select("img")
    if commissioned and len(images) == 1 and re.fullmatch(
            r"[\w -]+\.(?:jpe?g|png|webp)", images[0].get("src", ""), re.I):
        placeholder = images[0]
        figure = placeholder.parent
        placeholder.decompose()
        if figure.name == "figure" and all(c.name == "figcaption" or (not c.name and not c.strip())
                                           for c in figure.contents):
            figure.decompose()
    for img in body.select("img"):
        if not img.get("src", "").lower().startswith("data:image/"):
            raise ValueError("Embed images as data URLs or use inline SVG. Remote images cannot print offline.")
    if not body.get_text(strip=True) and not body.select_one("img,svg"):
        raise ValueError("The document has no printable content.")
    heading = body.find("h1")
    if not root.head.title:
        title = soup.new_tag("title")
        title.string = heading.get_text(" ", strip=True) if heading else ""
        root.head.append(title)
    if theme == "custom":
        return str(soup), "custom"

    for style in soup.find_all("style"):
        if not style.find_parent("svg"):
            style.decompose()
    for node in body.find_all(True):
        if node.name == "svg" or node.find_parent("svg"):
            continue
        for attr in ("style", "height", "width", "bgcolor", "align", "border", "color", "size", "hidden"):
            node.attrs.pop(attr, None)
    body.attrs = {k: v for k, v in body.attrs.items() if k in ("dir", "lang")}
    for note in body.select(".footer,footer"):
        if re.fullmatch(r"Generated (?:with|by) Open\s*Chat(?:\s*[·•|/-]\s*\d{4})?\.?",
                        note.get_text(" ", strip=True), re.I):
            note.decompose()
    if not heading and root.head.title.get_text(strip=True):
        heading = soup.new_tag("h1")
        heading.string = root.head.title.get_text(strip=True)
        body.insert(0, heading)
    if heading:
        heading["class"] = ["print-title"]
        if len(heading.get_text(strip=True)) > 68:
            heading["class"].append("print-title-long")
        lead = heading.find_next_sibling()
        if lead and lead.name == "p" and not any(c.startswith("book-") for c in lead.get("class",[])) and len(lead.get_text(strip=True)) < 420:
            lead["class"] = ["print-lead"]

    widest = 0
    for table in body.find_all("table"):
        row = table.find("tr")
        if not row:
            continue
        cells = row.find_all(["th", "td"], recursive=False)
        widest = max(widest, len(cells))
        _align_columns(table)
        if cells and all(c.name == "th" for c in cells) and not table.thead:
            head = soup.new_tag("thead")
            row.extract()
            head.append(row)
            if table.caption:
                table.caption.insert_after(head)
            else:
                table.insert(0, head)
    book = bool(heading and body.select_one("section.book-chapter h2"))
    report = bool(heading and body.select_one("section.document-section h2"))
    landscape = orientation == "landscape" or (orientation == "auto" and widest >= 7 and not book)
    if theme == "auto" or theme not in CHOICES:
        theme = content_style(body, heading)
    body["class"] = ["print-" + theme]
    if not (book or report) and theme in {"editorial", "executive", "technical", "poster"}:
        _short_sections(soup, body)
    if theme == "finance":
        for row in body.select("tr"):
            for cell in row.find_all("td", recursive=False):
                if re.fullmatch(r"[\s\d$€£¥₹,().%+\-−]+", cell.get_text(strip=True)):
                    cell["class"] = ["amount"]
    if theme == "culinary":
        for listing in body.select("ul"):
            if 4 <= len(listing.find_all("li", recursive=False)) <= 20:
                listing["class"] = ["ingredients"]
    if theme == "research":
        for h in body.select("h2,h3"):
            if re.search(r"\b(?:references|bibliography|sources)\b", h.get_text(), re.I):
                listing = h.find_next_sibling()
                if listing and listing.name in {"ol", "ul"}:
                    listing["class"] = ["sources"]

    illustrated = theme == "travel" or (theme == "editorial" and heading and re.search(
        r"\b(life|wisdom|mindfulness|wellness|nature|hiking|outdoors?|journey|philosophy|"
        r"day out|resilience|reflection|happiness|gratitude|meditation|landscape)\b",
        heading.get_text(" ", strip=True), re.I))
    # An inline diagram in the body is independent of an explicitly requested
    # cover illustration. Keep the diagram and use the normal checked cover.
    room = (heading and len(heading.get_text(strip=True)) <= 160
            and (not body.select_one("img,svg") or
                 (commissioned and not body.select_one("img") and body.select_one("svg *"))))
    if art and room and (book or report):
        art.plan_pages([sec.get_text("\n",strip=True) for sec in body.select(
            "section.book-chapter" if book else "section.document-section")],theme)
    picture = art.offer(heading.get_text(" ", strip=True)) if art and room else None
    # A failed or unavailable image service must not disable native print artwork.
    plain = art and art.session.omit
    if book or report:
        book_layout.decorate(soup,body,heading,theme,picture,art,book)
    if book:
        body["class"].append("illustrated")
    elif picture:
        _cover(soup, heading, lead, theme, picture)
        body["class"].append("illustrated")
    elif not plain and heading and illustrated and not body.select_one("img,svg"):
        intro = soup.new_tag("div", attrs={"class": "print-intro"})
        heading.insert_before(intro)
        text = soup.new_tag("div")
        text.append(heading.extract())
        if lead and "print-lead" in lead.get("class", []):
            text.append(lead.extract())
        intro.append(text)
        art = ROUTE_MAP if theme == "travel" else HORIZON
        intro.append(BeautifulSoup(art, "html.parser").svg)
        body["class"].append("illustrated")
    for listing in body.select("ul"):
        items = listing.find_all("li", recursive=False)
        slots = schedule([li.get_text(strip=True) for li in items])
        if slots and all(not li.find() for li in items):
            listing["class"] = [*listing.get("class",[]), "agenda"]
            for li,(time,topic) in zip(items,slots):
                li.clear()
                stamp = soup.new_tag("strong")
                stamp.string = time
                li.append(stamp)
                li.append(" " + topic)
    css = soup.new_tag("style")
    css.string = STYLESHEET.replace("ORIENTATION", "landscape" if landscape else "portrait")
    if theme in DIRECTIONS:
        d = DIRECTIONS[theme]
        css.string += (f'\n.print-{theme} {{--ink: #{d.ink}; --accent: #{d.accent}; --light: #{d.paper}; '
                       f'--gold: #{d.highlight}; --display: "{d.heading}", sans-serif; '
                       f'--line: color-mix(in srgb, var(--ink) 20%, white);}}')
        if not book and room and not plain and not body.select_one("img,svg"):
            _cover(soup, heading, lead, theme)
            body["class"].append("illustrated")
    css.string += """
    body ul.agenda{padding-left:0;list-style:none}
    body ul.agenda>li{display:grid;grid-template-columns:7em 1fr;gap:1em;break-inside:avoid;
        border-top:1px solid var(--line);padding:7pt 0;margin:0}
    body ul.agenda>li::before{display:none}
    body ul.agenda>li>strong{color:var(--accent);font-variant-numeric:tabular-nums}
    """
    if book:
        css.string += book_layout.running_title(heading.get_text(" ",strip=True))
    root.head.append(css)
    return "<!doctype html>" + str(root), theme
