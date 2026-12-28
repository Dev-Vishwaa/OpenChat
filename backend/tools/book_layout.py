"""Typeset multi-pass exports with the same themes as ordinary PDFs."""
from base64 import b64encode
from pathlib import Path
import re

from bs4 import BeautifulSoup
from .cover_art import ornament
from visual_themes import DIRECTIONS


CSS = Path(__file__).with_name("book_print.css").read_text("utf-8")


def medallion(soup):
    # Print-native guilloche. All decoration is independent of the image service.
    petals = "".join(f'<ellipse rx="33" ry="84" transform="rotate({i*9})"/>' for i in range(20))
    ticks = "".join(f'<path d="M0 -91v{7 if i%5==0 else 3}" transform="rotate({i*3})"/>' for i in range(120))
    star = "".join(f'<path transform="rotate({i*45})" d="M0 -{68 if i%2==0 else 42} 7 0H-7Z" '
                   f'fill="currentColor"/>' for i in range(8))
    svg = f"""<svg class="book-seal" viewBox="-100 -100 200 200" fill="none" stroke="currentColor"
                stroke-width=".8" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">
            <circle r="96"/><circle r="93"/>{ticks}<circle r="84"/>{petals}{star}<circle r="16"/>
            <circle r="12" fill="currentColor"/></svg>"""
    return BeautifulSoup(svg,"html.parser").svg


def route_diagram(soup, insert):
    """Numbered schematic for an explicitly fictional route. No inferred geographic data."""
    stops = insert.select("ol > li")
    if not 2<=len(stops)<=8:
        return
    points = [(round(45+490*i/(len(stops)-1)),[102,51,115,78,35,107,61,94][i])
              for i in range(len(stops))]
    grid = "".join(f'<path d="M{x} 0v150"/>' for x in range(10,580,20))
    grid += "".join(f'<path d="M0 {y}h580"/>' for y in range(15,150,20))
    line = " ".join(f"{x},{y}" for x,y in points)
    marks = "".join(f'<circle cx="{x}" cy="{y}" r="15" fill="currentColor"/>'
                    f'<text x="{x}" y="{y+5}" fill="#fff" font-family="Georgia" font-size="15" '
                    f'text-anchor="middle">{i}</text>' for i,(x,y) in enumerate(points,1))
    svg = f"""<svg class="route-plate" viewBox="0 0 580 150" xmlns="http://www.w3.org/2000/svg">
        <rect x="1" y="1" width="578" height="148" fill="#faf2de" stroke="#a68551"/>
        <g fill="none" stroke="#a68551" opacity=".28">{grid}</g>
        <polyline points="{line}" fill="none" stroke="currentColor" stroke-width="2" stroke-dasharray="5 4"/>
        {marks}</svg>"""
    ol = insert.find("ol")
    ol.insert_before(BeautifulSoup(svg,"html.parser").svg)
    note = soup.new_tag("div",attrs={"class":"route-note"})
    note.string = "Route schematic, not to scale"
    ol.insert_before(note)


def decorate(soup, body, title, theme, picture, art, book):
    """Use semantic headings as the source for both running matter and navigation."""
    def tag(name, cls, text=""):
        el = soup.new_tag(name,attrs={"class":cls})
        if text:
            el.string = text
        return el

    sections = body.select("section.book-chapter" if book else "section.document-section")
    if not sections or not title or any(not sec.h2 for sec in sections):
        return
    body["class"].append("bound-volume" if book else "long-report")
    contents = body.select_one("nav.book-contents")
    subtitle = body.select_one("p.book-subtitle")
    dedication = body.select_one("p.book-dedication")
    name = title.get_text(" ",strip=True)
    if book:
        # Front matter stays designed with a picture, a native motif, or text alone.
        omit = art and art.session.omit
        cover = tag("header","binding")
        title.insert_before(cover)
        inner = tag("div","binding-frame")
        cover.append(inner)
        inner.append(tag("div","binding-kicker",f"{len(sections)} chapters"))
        inner.append(title.extract())
        if subtitle:
            inner.append(subtitle.extract())
        if picture or (not omit and theme in DIRECTIONS and theme!="atelier"):
            payload = ("data:image/png;base64,"+b64encode(picture.png).decode() if picture else
                       "data:image/jpeg;base64,"+b64encode(ornament(theme)).decode())
            inner.append(soup.new_tag("img",src=payload,alt=picture.alt if picture else ""))
        elif not omit:
            inner.append(medallion(soup))
        inner.append(tag("div","binding-rule"))
        if dedication and not contents:
            inner.append(dedication.extract())
    if contents:
        if book:
            contents.insert(0,tag("div","half-title",name))
            if dedication:
                contents.insert(1,dedication.extract())
        if contents.ol:
            contents.ol.clear()
    for i,sec in enumerate(sections,1):
        if not art or not art.session.omit:
            for route in sec.select("aside.insert-map"):
                route_diagram(soup,route)
        heading = sec.h2
        label = heading.get_text(" ",strip=True)
        if book:
            label = re.sub(rf"^{i}\.\s+","",label)
            heading.string = label
            heading.insert_before(tag("div","chapter-no",f"Chapter {i:02}"))
        sec["id"] = f"part-{i}"
        if contents and contents.ol:
            row = tag("li","toc-line")
            anchor = tag("a","toc-link")
            anchor["href"] = f"#part-{i}"
            anchor.append(tag("span","toc-no",f"{i:02}"))
            anchor.append(tag("span","toc-name",label))
            row.append(anchor)
            contents.ol.append(row)
        if art and i in art.interior:
            illustration = art.interior[i]
            plate = tag("figure","chapter-plate")
            plate.append(soup.new_tag("img",src="data:image/png;base64,"+b64encode(illustration.png).decode(),
                                      alt=illustration.alt))
            plate.append(tag("figcaption","plate-legend",label))
            # Anchor the plate within its section. Keep it with the caption.
            paragraphs = sec.find_all("p",recursive=False)
            anchor = paragraphs[0] if len(paragraphs)>=2 else heading
            anchor.insert_after(plate)
    if book:
        sections[-1].append(tag("div","book-end","Finis"))
        if len(sections)>5 and contents:
            contents["class"].append("full-contents")


def running_title(name):
    # Encode the short running head as CSS code points, including quotes and markup.
    title = " ".join(name.split())
    title = title[:53].rstrip()+"…" if len(title)>56 else title
    return CSS.replace("BOOK_TITLE","".join(f"\\{ord(c):x} " for c in title))
