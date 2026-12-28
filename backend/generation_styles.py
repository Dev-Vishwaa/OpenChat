"""Format-aware generation guidance. Only static instructions enter the system role."""
import re

import pdf_styles
from visual_themes import DIRECTIONS

OFFICE = {"generate_doc": "docx", "generate_ppt": "pptx", "generate_excel": "xlsx"}
ILLUSTRATION = {
    "type": "object",
    "description": "Optional single embedded illustration. Use when requested or when it teaches something visual. Omit for decoration, data, screenshots or evidence.",
    "properties": {
        "subject": {"type": "string", "description": "Concrete scene for the artist, up to 240 characters. No document text, names, sensitive data, links or labels."},
        "purpose": {"type": "string", "description": "What the reader will understand better by seeing this scene."},
    },
    "required": ["subject", "purpose"],
}
LABEL = {"generate_doc": "Word document", "generate_ppt": "presentation",
         "generate_excel": "spreadsheet", "generate_app": "app", "generate_image": "image"}
KINDS = {
    "generate_doc": r"word (?:file|document|doc|report)|microsoft word|docx?|résumé|resume|cover letter",
    "generate_ppt": r"power\s?point|pptx?|slides?|slide\s?deck|pitch deck|presentation|slideshow",
    "generate_excel": r"excel|xlsx?|spreadsheet|workbook|google sheet",
    "generate_app": r"web\s?app|app|application|website|web page|landing page|dashboard|android project|apk|ios project",
    "generate_image": r"image|photo(?:graph)?|illustration|artwork|logo|painting|picture|drawing",
}
GUIDANCE = {
    "generate_doc": "Use native sections. Start with the reader's need, explain the specifics and include examples or comparisons where useful. Put recommendations in takeaway and items in bullets, not Markdown.",
    "generate_ppt": "The cover is automatic. Give each remaining slide a distinct claim and supporting specifics. Vary layouts to fit the evidence. Use a table for comparisons, a chart for numeric patterns, and notes for useful speaking cues. Avoid outline-only decks. Honor requested slide counts including the cover.",
    "generate_excel": "Use distinct column names with units and typed numbers. Supply meaningful records or a usable blank template if requested. Use calculated columns and totals for derived measures. Use sheets for distinct datasets. Never invent real records.",
    "generate_app": "Deliver a runnable project. Implement the main user flow, inputs, empty/error states and keyboard access. For web UI use responsive spacing, legible contrast and a clear primary action. Include referenced local files and setup instructions for any dependencies.",
    "generate_image": "Preserve requested details and exclusions. Specify the subject, setting, medium, viewpoint, lighting and focal point. Avoid stock quality tags or unrelated text.",
}
EXTRA = {
    "tracker": (r"tracker|inventory|backlog|task list|schedule|timesheet", "Emphasize actionable rows, owners, dates and status when supplied."),
    "dashboard": (r"dashboard|kpi|metrics", "Make the main comparison easy to read. Label units and dates, and use a chart for a meaningful trend."),
    "data": (r"dataset|raw data|data export|data table", "Keep tidy records with one row per observation and stable column names."),
}
ART = {name:(d.cues, d.art) for name, d in DIRECTIONS.items()}
APP = {
    **ART,
    "dashboard": (r"dashboard|admin|analytics|metrics", "Use a compact data view with aligned numbers, useful filtering and a clear hierarchy."),
    "storefront": (r"shop|store|catalog|ecommerce|marketplace", "Prioritize product information, price, browsing and a working selection flow."),
    "portfolio": (r"portfolio|gallery|photography", "Let the work lead. Use an image-led responsive grid and readable captions."),
    "editorial": (r"blog|magazine|news|article", "Use a strong typographic hierarchy, a readable measure and clear article navigation."),
    "landing": (r"landing|marketing|homepage", "Lead with a specific benefit, a working call to action and concrete supporting evidence."),
    "minimal": (r"minimal|simple|utility", "Keep the main task in focus. Use restrained color and clear form states."),
}
IMAGE = {
    "fashion": (r"fashion editorial|fashion photography|lookbook", "Fashion editorial with sculptural light and considered styling. Let the fabric, fit and silhouette lead the composition."),
    "printmaking": (r"linocut|woodcut|risograph|printmaking", "Layered spot inks, tactile paper and hand-cut edges. Organize the subject in bold interlocking silhouettes with natural variation in the marks."),
    "macro": (r"macro photograph(?:y)?|macro shot|extreme close.up", "Frame a single surface detail at close range, with a precise focal plane, raking light revealing texture, gradual falloff and a clean background."),
    "miniature": (r"diorama|miniature scene|claymation|clay model", "Handmade miniature set. Sculpted material edges, small scale cues, soft contact shadows and a carefully lit focal plane."),
    "watercolor": (r"watercolou?r", "Transparent pigment washes, natural paper grain, soft edge variation."),
    "line art": (r"line art|ink drawing|coloring book", "Clean expressive outlines, uncluttered negative space and controlled line weight."),
    "vector": (r"vector|logo|icon|flat design", "Bold readable silhouettes, clean geometric edges and a limited palette."),
    "illustration": (r"illustration|illustrated|storybook", "Expressive illustrated forms, clear silhouettes and a coherent color story."),
    "product": (r"product shot|product photo|catalog photo", "Studio product composition, controlled reflections and clear material detail."),
    "cinematic": (r"cinematic|film still", "Layered foreground and background, motivated lighting and intentional framing."),
    "photographic": (r"photo(?:graph|graphic|realistic)?|realistic", "Natural textures, consistent light direction and credible perspective."),
    # Match explicit media such as 'a watercolor of a forest' ahead of topic cues.
    **ART,
}


def catalog(tool):
    if tool == "generate_app":
        return APP
    if tool == "generate_image":
        return IMAGE
    if tool == "generate_excel":
        return {**EXTRA, **pdf_styles.STYLES}
    return pdf_styles.STYLES


def choose(tool, text):
    options = catalog(tool)
    names = "|".join(map(re.escape, options))
    match = re.search(rf"\b(?:theme|style|layout)\s*[:=]?\s*({names})\b|\b({names})[- ](?:style|theme|layout|design)\b", text, re.I)
    if match:
        return (match[1] or match[2]).lower()
    explicit = pdf_styles.explicit_style(text)
    if explicit in options:
        return explicit
    if tool == "generate_image":
        # Bare direction names can be used as modifiers, e.g. a Bauhaus illustration.
        for name in DIRECTIONS:
            if re.search(rf"\b{name}\b", text, re.I):
                return name
    for key, (pattern, _) in options.items():
        if re.search(rf"\b(?:{pattern})\b", text, re.I):
            return key
    return "auto"


def request(messages, forced=None):
    text = messages[-1]["content"].strip()
    if forced:
        return {forced: choose(forced, text)} if forced in LABEL else {}
    if text.startswith("/") or re.match(r"^(?:what (?:is|are)|how (?:can|do)|read|review|analy[sz]e|extract|summari[sz]e)\b", text, re.I):
        return {}
    tools = [k for k, pattern in KINDS.items() if re.search(rf"\b(?:{pattern})\b", text, re.I)]
    # Avoid interpreting 'application', 'image' etc. in the topic as extra files.
    if any(t in OFFICE for t in tools):
        tools = [t for t in tools if t in OFFICE]
    if tools:
        return {t: choose(t, text) for t in tools}
    if len(text) <= 240 and re.search(r"\b(?:again|redo|retry|generate|rebuild|recreate|regenerate|revise|improve|update|reformat|redesign|remake|make it|instead|style|theme|same|another)\b", text, re.I):
        previous = next((m for m in reversed(messages[:-1]) if m["role"] == "user"), {})
        for step in reversed(previous.get("activity", {}).get("steps", [])):
            tool = step.get("tool")
            if step.get("status") == "done" and tool in LABEL:
                style = choose(tool, text)
                if style == "auto" and step.get("style") in catalog(tool):
                    style = step["style"]
                return {tool: style}
    return {}


_COUNTS = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty".split()


def slide_count(brief):
    match = re.search(r"\b(\d{1,3}|"+"|".join(_COUNTS[1:])+r")[- ]slides?\b", brief, re.I)
    if not match or re.search(r"\b(?:at least|up to|about|around|approximately|between|maximum|minimum|or)\s+(?:\w+\s+){0,3}$|\d\s*[-–]\s*$", brief[:match.start()], re.I):
        return None
    return int(match[1]) if match[1].isdigit() else _COUNTS.index(match[1].lower())


def include_cover(brief):
    return slide_count(brief)!=1 and not re.search(r"\b(?:single[- ]slide\b|(?:no|without a) cover)",brief,re.I)


def event_brief(text):
    return bool(re.search(r"\b(?:open day|event|invitation|meetup|conference|workshops?|registration|open house|festival|webinar|wedding|concert)\b",text,re.I)
                and not re.search(r"\b(?:fictional|sample|invent|mock|imaginary|made[- ]up|placeholder|dummy)\b",text,re.I))


EVENT_DETAILS = {
    "Q&A": r"\b(?:q\s*(?:&|and)\s*a|questions? and answers?)\b",
    "supplies or equipment": r"\b(?:materials?|supplies|equipment|tools?)\s+(?:are |will be )?(?:provided|included|available|supplied)|\bwhile (?:stocks?|supplies) last\b",
    "hands-on activities": r"\b(?:hands[- ‑]on|try (?:your|a|the)|participatory)\b",
    "take-home items": r"\btake[- ]home\b",
    "age restrictions": r"\b(?:adults? only|ages? \d+|over \d+|under \d+)\b",
    "refunds": r"\b(?:refunds?|non[- ]?refundable|cancellation policy)\b",
}


def check_event(brief, args):
    """Reject common unsupported specifics on user-supplied event handouts."""
    if not event_brief(brief):
        return
    import json
    content = json.dumps({k:args[k] for k in ("title","subtitle","sections","html_content") if k in args}, ensure_ascii=False)
    content = re.sub(r"<style\b.*?</style>|<[^>]*>", " ", content, flags=re.I | re.S)
    date = r"\b(?:19|20)\d{2}\b"
    address = r"\b\d{1,6}(?:\s+(?!\d+\b)[\w.'-]+){1,5}\s+(?:street|road|lane|avenue|boulevard|drive|st\.|rd\.|ave\.)(?=\W|$)"
    unsupported = []
    if set(re.findall(date, content)) - set(re.findall(date, brief)):
        unsupported.append("year")
    if any(a.casefold() not in brief.casefold() for a in re.findall(address,content,re.I)):
        unsupported.append("street address")
    # Free entry says nothing about registration, amenities or accessibility.
    for label, pattern in (
        ("registration policy", r"\b(?:pre[- ]?register|registration|register|rsvp|reservations?|booking|sign[- ]?up|walk[- ]?ins?)\b"),
        ("refreshments", r"\b(?:refreshments?|snacks?|catering|food|drinks?)\b"),
        ("parking", r"\bparking\b"),
        ("accessibility", r"\b(?:wheelchair|step[- ]free|accessible|accessibility)\b"),
        ("entry fee", r"\b(?:free entry|free admission|entry is free|admission is free|no charge)\b"),
    ):
        if re.search(pattern, content, re.I) and not re.search(pattern, brief, re.I):
            if label == "entry fee" and re.search(r"\bfree\b", brief, re.I):
                continue
            unsupported.append(label)
    for label, pattern in EVENT_DETAILS.items():
        if re.search(pattern, content.replace("&amp;", "&"), re.I) and not re.search(pattern,brief,re.I):
            unsupported.append(label)
    if unsupported:
        raise ValueError("Remove the unsupported " + " and ".join(unsupported) +
                         ". Use only the supplied event details. Do not invent missing facts.")


def instructions(tool, style):
    detail = catalog(tool).get(style, ("", "Choose a style that suits this request."))[1]
    if tool in OFFICE:
        detail += (" Use one typographic hierarchy throughout. Keep comparable headings parallel, "
                   "use consistent capitalization, units and column order, and avoid decorative emoji or "
                   "manual heading numbers. The renderer supplies the artwork and numbering.")
        if tool == "generate_doc":
            detail += (" Use level 1 for all main sections, level 2 for their subsections and level 3 only "
                       "within level 2. Supply one title. Avoid repeating it in the body or restating a "
                       "takeaway as the next heading. Put related figures in one aligned table.")
        if tool == "generate_ppt":
            detail += (" Supply a succinct subtitle. Use one point per slide and short sentence-case titles. "
                       "Vary the exhibits across the story. Use two or three parallel bullets for a comparison, "
                       "a statement for a key idea and native data exhibits for evidence. Never invent a chart.")
    elif tool == "generate_image":
        detail += (" Put the subject and action first. Choose one intentional framing, light source, material "
                   "treatment and color relationship. Avoid conflicting art styles, filler quality tags and invented lettering.")
    elif tool == "generate_app" and style in DIRECTIONS:
        d = DIRECTIONS[style]
        detail += (f" Use #{d.ink} for ink, #{d.paper} for paper and #{d.accent} for accents. "
                   f"Use {d.heading} for display text and {d.body} for controls. "
                   "Build one coherent spacing scale. Use the motif in a focal illustration, not on every surface.")
    if tool == "generate_app":
        detail += (" Treat each requested interaction as an acceptance test. Check state changes, "
                   "keyboard controls, terminal states, and reset behavior. If a self-contained HTML file is "
                   "requested, return only index.html with inline CSS and JavaScript, no external assets. "
                   "Keep controls visible and usable on narrow screens. Use literal labels from the user.")
    return f"For {tool}, prefer theme {style}. {GUIDANCE[tool]} {detail}"


def theme_schema(tool):
    return {"type": "string", "enum": ["auto", *catalog(tool)], "description": "Match purpose or requested style."}


def office_spec(tool, brief=""):
    kind = OFFICE[tool]
    rows = {"type": "array", "items": {"type": "array", "items": {}},
            "description": 'One array of rows, e.g. [["Item","Count"],["A",2],["B",4]]. Each row must have the same width.'}
    string = {"type": "string"}
    properties = {
        "filename": {"type": "string", "description": "Base name, no extension"},
        "title": string, "theme": theme_schema(tool),
        "python_code": {"type": "string", "description": f"Only for unsupported features. Full script saving outputs/<filename>.{kind} instead of structured data."},
    }
    if kind == "xlsx":
        fields = {
            "name": string, "rows": rows,
            "formats": {"type": "array", "items": string, "description": "Per column: text, integer, decimal, percent (fraction), date (ISO), money, USD, EUR, GBP, INR or auto."},
            "totals": {"type": "array", "items": string, "description": "Numeric column names to sum. Omit the Total row from rows. Use [] for none."},
            "calculations": {"type": "array", "items": {"type": "object", "properties": {
                "name": string, "left": string, "right": string,
                "operation": {"enum": ["add", "subtract", "multiply", "divide"], "type": "string"},
            }, "required": ["name", "left", "right", "operation"]}, "description": "Append derived columns from earlier header names. Omit these outputs from rows."},
            "chart": {"type": "string", "enum": ["bar", "line"], "description": "First column categories, numeric columns as series."},
        }
        properties.update(fields)
        properties["sheets"] = {"type": "array", "items": {"type": "object", "properties": fields, "required": ["name","rows"]},
                                 "description": "For multiple tabs instead of top-level rows."}
        shape = "Supply rows or sheets."
    else:
        properties["illustration"] = ILLUSTRATION
        fields = {"heading": string, "body": string, "bullets": {"type": "array", "items": string}, "table": rows}
        if kind == "pptx":
            fields.update(notes=string, layout={"type": "string", "enum": ["auto", "statement", "list", "table", "bar", "line"],
                                               "description": "For bar/line use table with labels then numeric values. Use layout table for text comparisons."})
        else:
            fields.update(takeaway=string, level={"type":"integer","enum":[1,2,3]})
        properties["subtitle"] = string
        properties["sections"] = {"type": "array", "items": {"type": "object", "properties": fields}}
        shape = "Pass sections as a JSON array of objects, never as a string. Each needs body, bullets or table."
    guidance = GUIDANCE[tool]
    if kind == "pptx" and (total := slide_count(brief)) and total <= 80:
        cover = include_cover(brief)
        n = total - int(cover)
        guidance = (f"Exactly {n} section objects. " +
                    ("Slide 1 is title and subtitle ONLY. Put its purpose in subtitle. Start sections at slide 2. "
                     if cover else "Start sections at slide 1. No extra cover. ") +
                    "Only use provided or verified facts and calculations. Never invent hours, dates, targets or outcomes.")
        properties["sections"].update(minItems=n, maxItems=n, description=guidance)
        if cover:
            properties["subtitle"] = {"type":"string", "description":"Slide 1 purpose, from the brief."}
    return {"type": "function", "function": {"name": tool, "description": f"Create editable {kind}. {shape} {guidance}",
            "parameters": {"type": "object", "properties": properties, "required": ["filename"]}}}
