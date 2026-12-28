"""Editable 16:9 slides with content-aware pagination and native exhibits."""
import re
from dataclasses import replace
from io import BytesIO
from pptx.enum.shapes import MSO_CONNECTOR
from visual_themes import DIRECTIONS, OFFICE_ART
from .cover_art import ornament
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION
from pptx.enum.text import MSO_AUTO_SIZE, MSO_ANCHOR, PP_ALIGN
from pptx.util import Pt, Inches

from .office_design import PALETTES, column_fractions, display_width, numeric_columns, schedule

rgb = RGBColor.from_string
WHITE = "FFFFFF"


def lines(value, width, size):
    # Conservative width in ems, including full-width scripts and long tokens.
    capacity = max(1, int(width * 72 / (size * .61)))
    count = 0
    for paragraph in value.split("\n"):
        used = 0
        count += 1
        for word in paragraph.split():
            length = display_width(word)
            if used and used + length > capacity:
                used = 0
                count += 1
            count += (length - 1) // capacity
            used += (length - 1) % capacity + 2
    return count


def textbox(slide, value, x, y, w, h, size, color, font, bold=False, align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.MIDDLE):
    frame = slide.shapes.add_textbox(*[Inches(v) for v in (x, y, w, h)]).text_frame
    frame.word_wrap = True
    frame.auto_size = MSO_AUTO_SIZE.NONE
    frame.vertical_anchor = anchor
    frame.margin_left = frame.margin_right = frame.margin_top = frame.margin_bottom = 0
    frame.text = value
    for p in frame.paragraphs:
        p.alignment = align
        p.space_after = p.space_before = Pt(0)
        p.font.name = font
        p.font.size = Pt(size)
        p.font.bold = bold
        p.font.color.rgb = rgb(color)


def fit(value, width, height, sizes):
    for size in sizes:
        if lines(value, width, size) * size * 1.32 <= height * 72:
            return size
    raise ValueError("Shorten the slide heading or subtitle and move detail into the body")


def chart(slide, rows, layout, palette, y):
    if len(rows) > 17 or len(rows[0]) not in range(2, 6):
        raise ValueError("Use 1–4 chart series with up to 16 categories, or supply a table instead")
    data = CategoryChartData()
    data.categories = [str(row[0]) for row in rows[1:]]
    if any(display_width(row[0]) > 30 for row in rows[1:]):
        raise ValueError("Shorten the chart category labels or use a table")
    for i, name in enumerate(rows[0][1:], 1):
        values = [row[i] for row in rows[1:]]
        if any(type(v) not in (float, int) for v in values):
            raise ValueError("Use numbers for chart values and include units in series names")
        data.add_series(str(name), values)
    kind = XL_CHART_TYPE.LINE_MARKERS if layout == "line" else XL_CHART_TYPE.BAR_CLUSTERED
    exhibit = slide.shapes.add_chart(kind, Inches(.85), Inches(y), Inches(11.5), Inches(6.85-y), data).chart
    exhibit.has_legend = True
    exhibit.legend.position = XL_LEGEND_POSITION.BOTTOM
    exhibit.legend.include_in_layout = False
    exhibit.value_axis.major_gridlines.format.line.color.rgb = rgb("E0E6EB")
    exhibit.value_axis.major_gridlines.format.line.width = Pt(.65)
    exhibit.value_axis.format.line.fill.background()
    exhibit.category_axis.format.line.fill.background()
    if layout == "bar":
        plot = exhibit.plots[0]
        plot.gap_width = 72
        if (len(rows)-1)*(len(rows[0])-1) <= 10 and all(
                len(str(v))<=8 for row in rows[1:] for v in row[1:]):
            plot.has_data_labels = True
            labels = plot.data_labels
            labels.show_value = True
            labels.font.size = Pt(12)
            labels.font.name = palette.body
            labels.font.color.rgb = rgb(palette.ink)
    exhibit.font.name = palette.body
    exhibit.font.size = Pt(14)
    exhibit.font.color.rgb = rgb(palette.ink)
    for series, color in zip(exhibit.series, palette.series):
        if layout == "line":
            series.format.line.color.rgb = rgb(color)
            series.format.line.width = Pt(3)
        else:
            series.format.fill.solid()
            series.format.fill.fore_color.rgb = rgb(color)


def tables(rows, y):
    widths = [11.7 * fraction for fraction in column_fractions(rows)]
    heights = [max(.52, .16 + max(lines(str(v), width-.22, 15) for v, width in zip(row, widths)) * .29)
               for row in rows]
    group = [0]
    remaining = 6.94 - y - heights[0]
    for i, height in enumerate(heights[1:], 1):
        if height > 6.94 - y - heights[0]:
            raise ValueError("Shorten the table cells or divide this comparison into fewer columns")
        if height > remaining:
            yield widths, [(rows[j], heights[j]) for j in group]
            group, remaining = [0], 6.94 - y - heights[0]
        group.append(i)
        remaining -= height
    yield widths, [(rows[j], heights[j]) for j in group]


def table(slide, widths, group, y, palette, numbers, background=WHITE):
    grid = slide.shapes.add_table(len(group), len(widths), Inches(.8), Inches(y),
                                  Inches(11.7), Inches(sum(h for _, h in group))).table
    for j, width in enumerate(widths):
        grid.columns[j].width = Inches(width)
    for i, (row, height) in enumerate(group):
        grid.rows[i].height = Inches(height)
        for j, v in enumerate(row):
            cell = grid.cell(i, j)
            cell.text = "" if v is None else str(v)
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            cell.fill.solid()
            cell.fill.fore_color.rgb = rgb(palette.ink if not i else palette.tint if i % 2 else
                                           "F8F9FB" if background == WHITE else background)
            for p in cell.text_frame.paragraphs:
                p.font.name, p.font.size = palette.body, Pt(15)
                p.font.color.rgb = rgb(background if not i else palette.ink)
                p.font.bold = i == 0
                p.alignment = PP_ALIGN.RIGHT if numbers[j] else PP_ALIGN.LEFT


def segments(item):
    raw = [*item["body"].splitlines(), *item["bullets"]]
    for value in raw:
        value = re.sub(r"^[-*•]\s+", "", value.strip()).replace("**", "")
        while value:
            # Break long narration at a sentence or word boundary before paginating.
            if lines(value, 10.65, 22) <= 6:
                yield value
                break
            end = min(len(value), 320)
            while lines(value[:end], 10.65, 22) > 6:
                end -= 10
            split = max(value.rfind(c, 0, end) for c in (". ", "! ", "? ", "。"))
            if split < end // 2:
                split = value.rfind(" ", 0, end)
            cut = split + 1 if split >= 0 else end
            yield value[:cut].strip()
            value = value[cut:].strip()


def artwork(slide, design, x, y, width, height, banner=False):
    # Flat art stays separate from the editable text and native charts.
    pic = slide.shapes.add_picture(BytesIO(ornament(design,banner)), Inches(x), Inches(y),
                                   Inches(width), Inches(height))
    pic.name = "Cover artwork"
    # Crop to fill rather than distorting the artwork when used as a narrow band.
    aspect = (1950/510 if banner else 1100/1500)
    if width/height > aspect:
        pic.crop_top = pic.crop_bottom = (1 - aspect * height/width) / 2
    else:
        pic.crop_left = pic.crop_right = (1 - width/height / aspect) / 2


def rule(slide, x, y, w, color, size=1):
    line = slide.shapes.add_connector(MSO_CONNECTOR.STRAIGHT, Inches(x), Inches(y), Inches(x+w), Inches(y))
    line.line.color.rgb = rgb(color)
    line.line.width = Pt(size)
    line.shadow.inherit = False


def illustration(slide, picture, x, y, size):
    shape = slide.shapes.add_picture(BytesIO(picture.png), Inches(x), Inches(y), width=Inches(size))
    shape.name = "Editorial illustration"
    shape._element.nvPicPr.cNvPr.set("descr", picture.alt)


def cover_page(slide, title, subtitle, theme, palette, design, dark, picture=None):
    color = WHITE if dark else palette.ink
    accent = DIRECTIONS[theme].highlight if theme in DIRECTIONS and dark else (
        "8BDBCF" if dark else palette.accent)
    # If a long title would require small text, place art in a full-width strip.
    split = (design or picture) and lines(title,6.38,34) <= 5 and lines(subtitle,6.36,18) <= 3
    if split:
        size = fit(title, 6.38, 3.7, (54,48,43,38,34))
        count = lines(title,6.38,size)
        height = min(3.7, count * size * 1.32 / 72)
        y = (7.5-height-(1.62 if subtitle else 0)) / 2
        textbox(slide, title, .78, y, 6.38, height, size, color, palette.heading, True)
        if subtitle:
            rule(slide,.82,y+height+.15,.86,accent,2)
            textbox(slide,subtitle,.8,y+height+.38,6.36,1.2,18,
                    palette.tint if dark else palette.accent,palette.body,anchor=MSO_ANCHOR.TOP)
        if picture:
            illustration(slide, picture, 7.55, 1.18, 5.14)
        else:
            artwork(slide, design, 7.8333,0,5.5,7.5)
    else:
        align = PP_ALIGN.CENTER if theme in {"research","minimal"} else PP_ALIGN.LEFT
        size = fit(title,11.5,3.6,(52,46,40,35,30,26))
        height = lines(title,11.5,size)*size*1.32/72
        sub_size = fit(subtitle,11.4,1.6,(24,21,19,17)) if subtitle else 0
        sub_height = lines(subtitle,11.4,sub_size)*sub_size*1.32/72 if subtitle else 0
        y = ((5.85 if design else 7.5)-height-sub_height-(.3 if subtitle else 0))/2
        textbox(slide,title,.9,y,11.5,height,size,color,palette.heading,True,align)
        if subtitle:
            textbox(slide,subtitle,.92,y+height+.3,11.4,sub_height,sub_size,
                    palette.tint if dark else palette.accent,palette.body,align=align)
        if design:
            artwork(slide, design,0,5.85,13.3333,1.65,True)


def parallel_points(slide, entries, lead, palette):
    # Keep the baselines and column widths identical within each comparison.
    if lead:
        textbox(slide,lead,.8,2.02,11.7,.8,19,palette.accent,palette.body,anchor=MSO_ANCHOR.TOP)
    top = 3.35 if lead else 2.68
    col = (11.7+.42)/len(entries)
    for i, value in enumerate(entries):
        x=.8+i*col
        textbox(slide,f"{i+1:02d}",x,top,col-.42,.78,41,palette.accent,palette.heading,True)
        rule(slide,x,top+.97,col-.42,palette.accent)
        textbox(slide,value,x,top+1.19,col-.42,2.43,20,palette.ink,palette.body,anchor=MSO_ANCHOR.TOP)


def four_points(slide, entries, lead, palette):
    if lead:
        textbox(slide, lead, .8, 2.01, 11.7, .73, 18, palette.accent, palette.body, anchor=MSO_ANCHOR.TOP)
    top = 3 if lead else 2.41
    for i, value in enumerate(entries):
        x, y = .8 + (i % 2) * 6.05, top + (i // 2) * (1.97 if lead else 2.26)
        rule(slide, x, y, 5.64, palette.accent)
        textbox(slide, f"{i+1:02d}", x, y+.19, .86, .66, 25, palette.accent, palette.heading, True,
                anchor=MSO_ANCHOR.TOP)
        textbox(slide, value, x+.96, y+.23, 4.68, 1.52, 19, palette.ink, palette.body, anchor=MSO_ANCHOR.TOP)


def balance_lists(groups):
    # Preserve item order and slide count, but avoid a lone item on the last page.
    for i in range(len(groups)-1, 0, -1):
        left, right = groups[i-1], groups[i]
        while len(left) > len(right)+1:
            total = sum(item[2] for item in right)
            if total + left[-1][2] > 4.98:
                break
            right.insert(0, left.pop())


def build(buffer, title, subtitle, sections, theme, include_cover=True, repair=False, brief="", cover_notes="", art=None):
    palette = PALETTES[theme]
    background = WHITE
    # A dark slide request applies to the whole deck, including native exhibits.
    if re.search(r"\b(?:dark (?:navy|blue|theme|background|mode)|navy (?:blue )?background)\b", brief, re.I):
        background = "0B1C33"
        accent = "FFBD51" if re.search(r"\b(?:amber|gold|golden|yellow)\b", brief, re.I) else "87DCF8"
        palette = replace(palette, ink="F6F9FF", accent=accent, tint="1A3553")
    deck = Presentation()
    deck.slide_width, deck.slide_height = Inches(13.3333), Inches(7.5)
    deck.core_properties.title = title
    deck.core_properties.author = ""
    def new(background):
        if len(deck.slides) >= 160:
            raise ValueError("Condense this presentation to 160 slides or fewer")
        slide = deck.slides.add_slide(deck.slide_layouts[6])
        slide.background.fill.solid()
        slide.background.fill.fore_color.rgb = rgb(background)
        return slide

    design = OFFICE_ART.get(theme) if background == WHITE and not (art and art.plain) else None
    cover_slot = (art and include_cover and lines(title,6.38,34) <= 5
                  and lines(subtitle,6.36,18) <= 3)
    placed = False
    if include_cover:
        dark = background == WHITE and theme in {"executive","technical","finance","prism","blueprint","atelier"}
        cover = new(palette.ink if dark else palette.tint if design else background)
        picture = art.offer(title) if art and cover_slot else None
        cover_page(cover,title,subtitle,theme,palette,design,dark,picture)
        placed = bool(picture)
        if background != WHITE:
            for i, width in enumerate((1.2, .71, .35)):
                rule(cover,.92,.78+i*.115,width,palette.accent,2.8)
            rule(cover,.92,6.76,11.5,palette.accent,1.2)
        if cover_notes:
            cover.notes_slide.notes_text_frame.text = cover_notes

    # Decide the title size once, then use the same type, margins and baseline on all slides.
    heading_size = min(fit(s["heading"] or title,11.7,1.24,(32,29,26,23,20,18)) for s in sections)
    # Long exhibit introductions need a separate, editable slide. Do not discard
    # the narrative or hide it in the speaker notes.
    planned = []
    for item in sections:
        caption = "\n".join(segments(item))
        if item["table"] and caption and (repair or lines(caption, 11.6, 18) > 2):
            planned.append({**item, "table":[], "layout":"list"})
            item = {**item, "body":"", "bullets":[], "notes":""}
        planned.append(item)
    if repair:
        heading_size = max(18, heading_size - 3)
    for item in planned:
        heading = item["heading"] or title
        first = True
        def content_page():
            nonlocal first
            slide = new(background)
            textbox(slide, heading,.8,.72,11.7,1.24,heading_size,palette.ink,palette.heading,True,anchor=MSO_ANCHOR.TOP)
            if title != heading and lines(title.upper(),10.1,10) == 1:
                textbox(slide,title.upper(),.81,.26,10.1,.26,10,palette.accent,palette.body,True)
            textbox(slide,f"{len(deck.slides):02d}",11.8,.26,.7,.26,10,palette.accent,palette.body,True,PP_ALIGN.RIGHT)
            rule(slide,.81,.6,11.68,palette.accent,.75)
            if item["notes"] and first:
                slide.notes_slide.notes_text_frame.text = item["notes"]
            first = False
            return slide

        blocks = list(segments(item))
        rows, layout = item["table"], item["layout"]
        if layout not in ("auto", "list", "statement", "bar", "line", "table"):
            raise ValueError("Choose auto, list, statement, table, bar or line")
        if not rows and layout in ("bar","line","table"):
            raise ValueError("Supply the slide's table including headers and data")
        if rows:
            caption = "\n".join(blocks)
            y = 2.86 if caption else 2.08
            def exhibit_page():
                slide = content_page()
                if caption:
                    textbox(slide, caption, .8, 1.99, 11.7, .83, 18, palette.accent, palette.body,anchor=MSO_ANCHOR.TOP)
                return slide
            if layout in ("bar", "line"):
                chart(exhibit_page(), rows, layout, palette, y)
            else:
                numbers = numeric_columns(rows)
                for widths, group in tables(rows, y):
                    table(exhibit_page(), widths, group, y, palette, numbers, background)
            continue
        if not blocks:
            raise ValueError("Every content slide needs a substantive body or exhibit")
        if art and not cover_slot and not placed and len(blocks) <= 3 and not schedule(item["bullets"]):
            copy = "\n\n".join(blocks)
            if lines(copy,6.55,20) <= 10 and art.offer(title):
                slide = content_page()
                size = fit(copy,6.55,4.25,(28,24,22,20))
                textbox(slide,copy,.82,2.22,6.55,4.25,size,palette.ink,palette.body)
                illustration(slide,art.picture,7.93,2.02,4.56)
                placed = True
                continue
        if len(blocks) == 1 and layout != "list" and not repair:
            feature = design and lines(blocks[0], 11.3, 30) <= 4
            slide = content_page()
            if feature:
                slide.background.fill.fore_color.rgb = rgb(palette.tint)
            size = fit(blocks[0], 11.3, 3.02 if feature else 4.6, (32,28,24,20))
            textbox(slide,blocks[0],.81,2.04,11.3,3.02 if feature else 4.6,size,palette.accent,
                    palette.heading if feature else palette.body)
            if feature:
                artwork(slide,design,0,5.47,13.3333,2.03,True)
            continue
        lead = blocks[0] if item["body"] and item["bullets"] and len(blocks)==len(item["bullets"])+1 else ""
        entries = blocks[1:] if lead else blocks
        slots = schedule(entries) if layout == "auto" and not repair else []
        if slots and lines(lead,11.5,18)<=2 and all(lines(c,2.5,18)==1 and lines(t,8.7,18)==1 for c,t in slots):
            slide = content_page()
            if lead:
                textbox(slide,lead,.8,1.99,11.5,.75,18,palette.accent,palette.body)
            top = 2.94 if lead else 2.24
            step = (6.98-top)/len(slots)
            for i,(clock,topic) in enumerate(slots):
                y = top + step*i
                rule(slide,.8,y,2.51,palette.accent,1.5)
                rule(slide,3.62,y,8.82,palette.tint,1.5)
                textbox(slide,clock,.8,y,2.5,step,18,palette.accent,palette.body,True)
                textbox(slide,topic,3.62,y,8.7,step,18,palette.ink,palette.body)
            continue
        if (not repair and layout == "auto" and 2 <= len(entries) <= 3 and len(entries)==len(item["bullets"])
                and lines(lead,11.7,19)<=2 and all(lines(v,12.12/len(entries)-.42,20)<=6 for v in entries)):
            parallel_points(content_page(),entries,lead,palette)
            continue
        if (not repair and layout == "auto" and len(entries) == len(item["bullets"]) == 4
                and lines(lead,11.7,18)<=2 and all(lines(v,4.68,19)<=3 for v in entries)):
            four_points(content_page(), entries, lead, palette)
            continue
        # Keep a short introduction with its five points when all six lines fit.
        max_blocks = 6 if lead and len(entries)==5 and len(item["bullets"])==5 else 5
        groups = [[]]
        used = 0
        for number, block in enumerate(blocks, 1):
            height = lines(block, 10.65, 20) * (.47 if repair else .39) + .18
            if used + height > 4.98 or len(groups[-1]) >= max_blocks:
                groups.append([])
                used = 0
            groups[-1].append((number, block, height))
            used += height
        balance_lists(groups)
        for group in groups:
            slide = content_page()
            gap = min(.52, (5 - sum(v[2] for v in group)) / (len(group) + 1))
            y = 2.04 + gap
            for number, block, height in group:
                textbox(slide, f"{number:02d}", .8, y, .84, height, 18, palette.accent, palette.body, True)
                textbox(slide, block, 1.76, y, 10.65, height, 18 if repair else 20, palette.ink, palette.body)
                y += height + gap
    deck.save(buffer)
    return len(deck.slides)
