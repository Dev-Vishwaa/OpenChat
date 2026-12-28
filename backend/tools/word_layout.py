"""Native Word sections, tables, lists and page fields."""
import re
from io import BytesIO
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_CELL_VERTICAL_ALIGNMENT
from docx.enum.text import WD_TAB_ALIGNMENT
from visual_themes import OFFICE_ART
from .cover_art import ornament
from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH

from .office_design import PALETTES, column_fractions, numeric_columns, schedule


def element(parent, name, **attrs):
    node = OxmlElement("w:" + name)
    for key, val in attrs.items():
        node.set(qn("w:" + key), str(val))
    parent.append(node)
    return node


def words(paragraph, value):
    for token in re.split(r"(\*\*[^*]+\*\*|`[^`]+`)", value):
        if token.startswith("**") and token.endswith("**") and len(token) > 4:
            paragraph.add_run(token[2:-2]).bold = True
        elif token.startswith("`") and token.endswith("`") and len(token) > 2:
            paragraph.add_run(token[1:-1]).font.name = "Consolas"
        elif token:
            paragraph.add_run(token)


def table(doc, rows, palette):
    grid = doc.add_table(rows=0, cols=len(rows[0]))
    grid.autofit = False
    grid.alignment = WD_TABLE_ALIGNMENT.CENTER
    widths = [Inches(6.5 * f) for f in column_fractions(rows)]
    for column, width in zip(grid.columns, widths):
        column.width = width
    numbers = numeric_columns(rows)
    margins = element(grid._tbl.tblPr, "tblCellMar")
    for edge in ("top", "bottom", "left", "right"):
        element(margins, edge, type="dxa", w=80)
    for index, values in enumerate(rows):
        row = grid.add_row()
        props = row._tr.get_or_add_trPr()
        if not index:
            element(props, "tblHeader")
        if all(len(str(v)) < 300 for v in values):
            element(props, "cantSplit")
        for j, (cell, value) in enumerate(zip(row.cells, values)):
            cell.width = widths[j]
            element(cell._tc.get_or_add_tcPr(), "shd", fill=palette.ink if not index else palette.tint if index % 2 else "FFFFFF")
            para = cell.paragraphs[0]
            para.paragraph_format.space_after = Pt(0)
            para.paragraph_format.keep_with_next = index == 0
            if numbers[j]:
                para.alignment = WD_ALIGN_PARAGRAPH.RIGHT
            run = para.add_run("" if value is None else str(value))
            run.bold = index == 0
            run.font.size = Pt(10.5)
            run.font.color.rgb = RGBColor.from_string(palette.ink if index else "FFFFFF")


def illustrated_title(doc, title, subtitle, picture, repair):
    # In-flow cells keep the text editable and prevent picture/text overlap
    # when the file is opened in a different Word-compatible renderer.
    grid = doc.add_table(rows=1, cols=2)
    grid.autofit = False
    row = grid.rows[0]
    element(row._tr.get_or_add_trPr(), "cantSplit")
    size = 1.75 if repair else 2.1
    for col, cell, width in zip(grid.columns, row.cells, (6.25 - size, size + .25)):
        col.width = cell.width = Inches(width)
        cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
    copy, art = row.cells
    heading = copy.paragraphs[0]
    heading.style = "Title"
    run = heading.add_run(title)
    if len(title) > 34:
        run.font.size = Pt(24)
    if subtitle:
        copy.add_paragraph(subtitle, "Subtitle")
    frame = art.paragraphs[0]
    frame.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    frame.paragraph_format.line_spacing = 1
    frame.paragraph_format.space_after = Pt(0)
    shape = frame.add_run().add_picture(BytesIO(picture.png), width=Inches(size))
    shape._inline.docPr.set("descr", picture.alt)


def build(buffer, title, subtitle, sections, theme, repair=False, art=None):
    doc = Document()
    palette = PALETTES[theme]
    picture = art.offer(title) if art and len(title) <= 120 and len(subtitle) <= 210 else None
    design = None if art and art.plain else OFFICE_ART.get(theme)
    doc.core_properties.title = title
    doc.core_properties.author = ""
    page = doc.sections[0]
    page.page_width, page.page_height = Inches(8.5), Inches(11)
    page.left_margin = page.right_margin = page.top_margin = page.bottom_margin = Inches(1)
    if design or picture:
        page.top_margin = Inches(.74)
        page.bottom_margin = Inches(.92)
        page.footer_distance = Inches(.42)
    for name, size, color in [
        ("Normal", 12, "202831"), ("Title", 19 if theme == "minimal" else 26 if len(title)>48 else 32, palette.ink),
        ("Subtitle", 13, palette.accent), ("Heading 1", 16, palette.ink),
        ("Heading 2", 14, palette.ink), ("Heading 3", 12, palette.accent),
    ]:
        style = doc.styles[name]
        style.font.name = palette.body if name == "Normal" else palette.heading
        for font in style.element.xpath("./w:rPr/w:rFonts"):
            for attr in ("asciiTheme", "hAnsiTheme", "eastAsiaTheme", "cstheme"):
                font.attrib.pop(qn("w:" + attr), None)
        style.font.size = Pt(size)
        style.font.color.rgb = RGBColor.from_string(color)
        style.font.bold = name not in ("Normal", "Subtitle")
        style.font.italic = name == "Title" and theme == "culinary"
        for tracking in style.element.xpath("./w:rPr/w:spacing"):
            tracking.getparent().remove(tracking)
        fmt = style.paragraph_format
        fmt.space_before = Pt(14 if name == "Heading 1" else 10 if name.startswith("Heading") else 0)
        fmt.space_after = Pt(3 if name == "Title" else 6)
        fmt.line_spacing = 1.05 if name.startswith("Heading") or name == "Title" else 1.16
        if repair:
            # Keep the original fonts and sizes. Only tighten vertical whitespace.
            fmt.space_before = Pt(9 if name.startswith("Heading") else 0)
            fmt.space_after = Pt(3)
            fmt.line_spacing = 1.05
        fmt.keep_with_next = name != "Normal"
        fmt.widow_control = True
        for border in style.element.xpath("./w:pPr/w:pBdr"):
            border.getparent().remove(border)
    for name in ("List Bullet","List Number"):
        style = doc.styles[name]
        style.base_style = doc.styles["Normal"]
        style.paragraph_format.space_after = Pt(2 if repair else 4)
    if design:
        banner = doc.add_paragraph()
        fmt = banner.paragraph_format
        fmt.keep_with_next = True
        fmt.space_after = Pt(14)
        fmt.line_spacing = 1
        banner.add_run().add_picture(BytesIO(ornament(design,True)), width=Inches(6.5))
    if picture:
        illustrated_title(doc, title, subtitle, picture, repair)
    else:
        heading = doc.add_heading(title, 0)
        if theme == "research":
            heading.alignment = WD_ALIGN_PARAGRAPH.CENTER
        if subtitle:
            lead = doc.add_paragraph(subtitle, "Subtitle")
            if theme == "research":
                lead.alignment = WD_ALIGN_PARAGRAPH.CENTER
    for item in sections:
        if item["heading"]:
            h = doc.add_heading(item["heading"], item["level"])
            if design and item["level"] == 1:
                border = element(h._p.get_or_add_pPr(), "pBdr")
                element(border, "top", val="single", sz=5, space=6, color=palette.accent)
        slots = schedule(item["bullets"])
        sequence = [*item["body"].splitlines(), *["• " + b for b in item["bullets"]]]
        for index, line in enumerate(sequence):
            line = line.strip()
            if not line:
                continue
            bullet = re.match(r"^[-*•]\s+", line)
            numbered = re.match(r"^\d+[.)]\s+", line)
            if bullet and slots and index >= len(sequence)-len(slots):
                clock,topic = slots[index-len(sequence)]
                para = doc.add_paragraph()
                fmt = para.paragraph_format
                fmt.left_indent = Inches(1.45)
                fmt.first_line_indent = Inches(-1.45)
                fmt.tab_stops.add_tab_stop(Inches(1.45))
                fmt.keep_together = True
                fmt.keep_with_next = index==len(sequence)-2
                run = para.add_run(clock + "\t")
                run.bold = True
                run.font.color.rgb = RGBColor.from_string(palette.accent)
                words(para,topic)
                continue
            if bullet:
                para = doc.add_paragraph(style="List Bullet")
                line = line[bullet.end():]
            else:
                para = doc.add_paragraph()
                if numbered:
                    para.paragraph_format.left_indent = Inches(0.24)
                    para.paragraph_format.first_line_indent = Inches(-0.24)
            if (bullet or numbered) and len(line) < 260:
                para.paragraph_format.keep_together = True
                if index == len(sequence)-2 and len(sequence[-1]) < 260:
                    para.paragraph_format.keep_with_next = True
            words(para, line)
        if item["table"]:
            table(doc, item["table"], palette)
        if item["takeaway"]:
            para = doc.add_paragraph()
            para.paragraph_format.keep_together = len(item["takeaway"]) < 480
            para.paragraph_format.space_before = Pt(8)
            para.paragraph_format.left_indent = Inches(.18)
            para.paragraph_format.right_indent = Inches(.1)
            pf = para._p.get_or_add_pPr()
            edge = element(pf, "pBdr")
            element(edge,"left",val="single",sz=20,space=8,color=palette.accent)
            for side in ("top","bottom"):
                element(edge,side,val="single",sz=4,space=5,color=palette.tint)
            element(pf,"shd",fill=palette.tint)
            run = para.add_run(item["takeaway"])
            run.bold = True
            run.font.color.rgb = RGBColor.from_string(palette.ink)
    footer = page.footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
    footer.style = doc.styles["Normal"]
    if design:
        footer.alignment = WD_ALIGN_PARAGRAPH.LEFT
        footer.paragraph_format.tab_stops.add_tab_stop(Inches(6.5), WD_TAB_ALIGNMENT.RIGHT)
        border = element(footer._p.get_or_add_pPr(),"pBdr")
        element(border,"top",val="single",sz=4,space=6,color=palette.accent)
        label = " ".join(title.split())
        run = footer.add_run((label.upper() if len(label)<=48 else "")+"\t")
        run.font.name = palette.body
        run.font.size = Pt(9)
        run.font.color.rgb = RGBColor.from_string(palette.accent)
        run.font.bold = True
    element(footer._p, "fldSimple", instr="PAGE")
    if design:
        footer.add_run(" / ")
        element(footer._p,"fldSimple",instr="NUMPAGES")
    doc.save(buffer)
