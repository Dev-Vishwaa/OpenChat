"""Styled native Office files, with sandboxed scripts for bespoke requests."""
import asyncio
import io
import re

import config
import generation_styles as styles
from file_store import output_path, validate_filename
from . import office_render, print_quality
from .code_executor import run_script, store_artifact
from . import office_input
from .office_design import text, filler, validate_sections

TOOLS = {v: k for k, v in styles.OFFICE.items()}


def select(kind, title, sections, rows, options):
    tool = TOOLS[kind]
    theme = options.get("theme", "auto")
    if theme in styles.catalog(tool):
        return theme
    cues = [title, options.get("subtitle", "")]
    if kind == "xlsx":
        for sheet in options.get("sheets") or [{"rows": rows}]:
            if isinstance(sheet, dict):
                cues.extend([sheet.get("name", ""), str((sheet.get("rows") or [[]])[0])])
    else:
        cues.extend(s.get("heading", "") for s in sections if isinstance(s, dict))
    picked = styles.choose(tool, " ".join(map(str, cues)))
    return picked if picked != "auto" else "data" if kind == "xlsx" else "executive"


def check_brief(kind, options, sections, rows, count=None):
    """Reject obvious under-delivery while allowing brief requests and blank templates."""
    brief = options.get("_brief", "")
    if not brief:
        return
    if kind == "pptx":
        target = styles.slide_count(brief)
        if target is not None:
            if count is not None and target != count:
                cover = styles.include_cover(brief)
                guide = "Put slide 1 in title and subtitle only. Start sections with slide 2." if cover else "No extra cover."
                raise ValueError(f"Requested {target} slides, produced {count}. Use {target-int(cover)} short sections. {guide}")
            return
    if re.search(r"\b(?:template|blank|empty|outline|sample|short|brief|concise|one[- ]page|single|exact|verbatim|as is)\b", brief, re.I):
        return
    if kind == "xlsx":
        if not options.get("sheets") and rows and len(rows) == 1 and not re.search(r"\b(?:headers?|columns?|structure)\b", brief, re.I):
            raise ValueError("Include the requested data rows or explain which input data is missing")
        return
    if not sections:
        return
    if re.search(r"\b(?:detailed|comprehensive|in.depth|complete|thorough|full|extensive)\b", brief, re.I):
        length = sum(len(s["body"]) + sum(map(len, s["bullets"])) + len(s["takeaway"])
                     + sum(len(str(v)) for row in s["table"] for v in row) for s in sections)
        if length < 240 or (kind == "pptx" and len(sections) < 2):
            raise ValueError("The requested detailed work is only a stub. Expand the main points with specific evidence, worked examples and next steps before retrying")


def build(kind, title, sections, rows, theme, options, repair=False):
    title = text(title, 220)
    if not title or filler(title):
        raise ValueError("Supply a specific title for this file")
    buffer = io.BytesIO()
    if kind == "xlsx":
        from . import sheet_layout
        rows = office_input.matrix(rows)
        sheets = office_input.sheets(options.get("sheets"))
        if sheets and rows:
            raise ValueError("Supply either rows or sheets to avoid omitting data")
        if sheets is None:
            sheets = [{**options, "rows": rows}]
        check_brief(kind, options, None, rows)
        count = sheet_layout.build(buffer, title, sheets, theme, repair=repair)
    else:
        subtitle = text(options.get("subtitle", ""), 400)
        items = validate_sections(office_input.sections(sections, kind), kind)
        check_brief(kind, options, items, None)
        if kind == "docx":
            from . import word_layout
            word_layout.build(buffer, title, subtitle, items, theme, repair=repair, art=options.get("_art"))
            count = len(items)
        else:
            from . import slide_layout
            brief = options.get("_brief", "")
            cover = styles.include_cover(brief)
            office_input.check_supplied_slides(brief, title, subtitle, items)
            if styles.slide_count(brief):
                office_input.compact_exhibits(brief, items)
            # Some providers include the title slide despite the automatic cover.
            # Fold only an identifiable opening into it, retaining its text and notes.
            notes = ""
            if cover and len(items) == styles.slide_count(brief) and not items[0]["table"]:
                first = items[0]
                heading = first["heading"]
                words = set(re.findall(r"\w+", heading.casefold()))
                same = (heading.casefold() == title.casefold() or
                        (len(words) >= 3 and words.issubset(re.findall(r"\w+", title.casefold()))
                         and re.search(r"\b(?:cover|title)\b", brief, re.I)))
                if same or re.fullmatch(r"(?:cover|title|(?:\w+ )?purpose|introduction)(?: slide)?",heading,re.I):
                    lead = first["body"] if same else f"{heading}: {first['body']}".strip()
                    subtitle = "\n".join(dict.fromkeys(filter(None,[subtitle, lead, *first["bullets"]])))
                    notes = first["notes"]
                    items = items[1:]
            count = slide_layout.build(buffer, title, subtitle, items, theme, cover, repair=repair,
                                       brief=brief, cover_notes=notes, art=options.get("_art"))
            check_brief(kind, options, items, None, count)
    return buffer.getvalue(), count


def template(kind, title, sections, rows, **options):
    theme = select(kind, title, sections, rows, options)
    return build(kind, title, sections, rows, theme, options)[0]


async def generate(kind, filename, python_code="", title="", sections=None, rows=None,
                   websocket=None, **options):
    async def progress(stage):
        if websocket:
            await websocket.send_json({"type": "generation_progress", "stage": stage, "style": theme})

    try:
        if filename.lower().endswith("." + kind):
            filename = filename[:-len(kind)-1]
        name = validate_filename(filename + "." + kind)
        title = title or filename
        art = options.get("_art") if kind in ("docx", "pptx") else None
        if python_code:
            theme = "custom"
            await progress("Running custom Office layout")
            result = await run_script(python_code, expected=name, input_files=options.get("input_files", ()))
            return {"file": result["files"][0], "file_type": kind, "style": theme, "message": "Custom Office file generated",
                    **(art.report() if art else {})}
        theme = select(kind, title, sections or [], rows or [], options)
        await progress({"docx": "Formatting Word sections", "pptx": "Laying out slides",
                        "xlsx": "Building worksheets"}[kind])
        args = kind, title, sections, rows, theme, options
        base = await asyncio.to_thread(build, *args)

        async def inspect(candidate, units):
            printed = await asyncio.to_thread(office_render.inspect_generated, candidate, "."+kind, config.OUTPUT_DIR)
            if printed is None:
                return None, None
            review = await asyncio.to_thread(print_quality.inspect_office, printed, kind, units)
            return printed, review

        async def checked(data, count):
            await progress("Checking " + {"docx":"document", "pptx":"slides", "xlsx":"workbook"}[kind])
            rendered, review = await inspect(data, count)
            repaired = False
            if review and (review.issues or review.sparse_tail):
                await progress({"pptx":"Reflowing slide content", "docx":"Balancing document pages",
                                "xlsx":"Adjusting worksheet print scale"}[kind])
                try:
                    alternative, units = await asyncio.to_thread(build, *args, repair=True)
                    await progress("Checking revised layout")
                    revised, second = await inspect(alternative, units)
                    if second and not second.issues and (review.issues or second.pages < review.pages or
                            (second.pages == review.pages and second.balance > review.balance + .12)):
                        data, count, rendered, review = alternative, units, revised, second
                        repaired = True
                except ValueError:
                    if review.issues:
                        raise
            if review and review.issues:
                raise ValueError("Layout check failed: " + "; ".join(review.issues[:3]) +
                                 ". Split dense content and retry without dropping details.")
            return data, count, rendered, review, repaired

        if art and await art.fill(websocket, options.get("_pending", 1)):
            try:
                await progress("Placing illustration")
                illustrated = await asyncio.to_thread(build, *args)
                data, count, rendered, review, repaired = await checked(*illustrated)
            except (ValueError, OSError, TimeoutError):
                art.picture = None
                data, count, rendered, review, repaired = await checked(*base)
        else:
            data, count, rendered, review, repaired = await checked(*base)
        saved = await asyncio.to_thread(store_artifact, name, data)
        if rendered:
            # Reuse the exact reviewed printout for the preview, without reopening Office.
            rendered.key = office_render.version(output_path(saved))
            office_render.remember(rendered)
        quality = {"scope": "layout" if review and review.geometry else "pages" if review else "structure",
                   "pages": review.pages if review else None, "repaired":repaired}
        unit = {"docx":"section", "pptx":"slide", "xlsx":"sheet"}[kind]
        return {"file": saved, "file_type": kind, "style": theme, "count": count, "quality":quality,
                **(art.report() if art else {}),
                "message": f"Created {count} {unit}{'s' if count != 1 else ''} in {theme} style"}
    except Exception as exc:
        return {"error": str(exc) or "Document generation timed out"}
