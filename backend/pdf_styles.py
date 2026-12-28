"""Offline PDF style selection and content guidance, shared by the agent and printer."""
import re
from visual_themes import NAMES as VISUAL_STYLES


# More specific document types take priority over generic subject words.
STYLES = {
    "minimal": (
        r"résumé|resume|curriculum vitae|cv|cover letter|application form|contract|agreement|legal notice|formal letter|invoice|plain text|monochrome|minimalist",
        "Keep it concise, formal and easy to print. Use a clear reading order, short headings and aligned details.",
    ),
    **VISUAL_STYLES,
    "poster": (
        r"flyer|poster|invitation|event announcement|event notice|handbill|concert|save the date",
        "Use a short headline, one clear message, essential dates and location if supplied, and a short call to action. Keep to one page unless asked otherwise.",
    ),
    "culinary": (
        r"recipes?|cookbook|ingredients?|cooking instructions|meal prep|baking|restaurant menu|culinary",
        "For recipes use a brief lead, a measured ingredient list (ul), numbered method (ol), and a useful serving or substitution note. For menus group dishes by course.",
    ),
    "travel": (
        r"travel|itinerar(?:y|ies)|trip planner|road trip|city guide|vacation|tourist|sightseeing|weekend getaway|walking tour",
        "Organize by day or route with h2 headings, stops in order, realistic travel notes and a compact practical aside.",
    ),
    "workbook": (
        r"worksheet|workbook|study guide|study plan|lesson plan|training guide|practice questions|quiz|flashcards|revision notes|checklist|exercises?|activity sheet",
        "Introduce the goal, organize concepts and worked examples into short sections, then add useful practice or action steps. Keep any answer key separate.",
    ),
    "research": (
        r"research (?:paper|report|brief|article)|academic|scientific|literature review|thesis|journal article|case study|methodology|abstract|bibliography",
        "Use a precise title, abstract, clear evidence sections, limitations and references where supported. Cite actual sources only. Use figure captions.",
    ),
    "finance": (
        r"financ(?:e|ial)|income statement|profit and loss|balance sheet|cash flow|portfolio performance|quarterly results|expense report|budget|revenue|ledger|forecast",
        "State period and units, use tables with column headers for comparable figures, and distinguish assumptions from observed data. Never invent financial figures.",
    ),
    "technical": (
        r"technical|api|sdk|programming|python|javascript|source code|software|engineering|developer|installation|specification|troubleshooting|reference manual",
        "Use prerequisites, numbered procedures, readable code examples in pre/code, parameter tables and verification steps when relevant.",
    ),
    "executive": (
        r"executive|business|proposal|strategy|strategic|project plan|roadmap|board memo|investor|pitch|management|marketing|annual report|status report|white ?paper|briefing",
        "Lead with the main recommendation. Use short decision-oriented headings, evidence, trade-offs and concrete next steps. Put the key takeaway in an aside.",
    ),
    "editorial": (
        r"essay|editorial|magazine|story|poetry|poems?|philosophy|life lessons|wellness|reflection|booklet",
        "Write a strong title and engaging lead. Use varied sections with specific examples, short paragraphs and a memorable close. Avoid filler and fabricated quotes.",
    ),
}
CHOICES = ["auto", *STYLES, "custom"]
ALIASES = {"minimalist": "minimal", "financial": "finance", "academic": "research",
           "business": "executive", "recipe": "culinary", "magazine": "editorial",
           "worksheet": "workbook", "flyer": "poster"}
NAMES = "|".join([*STYLES, *ALIASES, "custom"])
EXPLICIT = re.compile(
    rf"\b(?:theme|style|layout|template)\s*(?:is|=|:|of)?\s*({NAMES})\b"
    rf"|\b({NAMES})[\s-]+(?:pdf\s+)?(?:theme|style|layout|template|design)\b"
    rf"|\b(?:use|choose|apply|prefer)\s+(?:an?\s+|the\s+)?({NAMES})\b", re.I
)


def explicit_style(prompt):
    match = EXPLICIT.search(prompt)
    if match:
        name = next(g for g in match.groups() if g).lower()
        return ALIASES.get(name, name)
    return None


def infer_style(text):
    for style, (pattern, _) in STYLES.items():
        if re.search(rf"\b(?:{pattern})\b", text, re.I):
            return style
    return None


def request_style(messages):
    """Return None for an unrelated turn and auto for an unspecified PDF."""
    text = messages[-1]["content"].strip()
    direct = re.search(r"\b(?:pdfs?|generate_pdf)\b", text, re.I)
    forced = re.match(r"^/(?:pdf|generate_pdf)\b", text, re.I)
    if text.startswith("/") and not forced:
        return None
    if not direct and len(text)>240:
        return None
    if not forced and re.match(r"^(?:what (?:is|are)|how (?:can|do)|summari[sz]e|read|analy[sz]e|extract)\b", text, re.I):
        return None
    choice = explicit_style(text) or infer_style(text)
    # A short instruction such as "redo it" can revise the preceding PDF
    # without repeating the format. Do not carry it across unrelated turns.
    followup = re.search(r"\b(?:redo|recreate|regenerate|retry|again|revise|redesign|"
                         r"remake|improve|shorten|expand|same|instead|rebuild|rework|"
                         r"reformat|new version|make it|try it|(?:change|update) (?:this|it|that))\b", text, re.I)
    followup = followup or re.fullmatch(r"(?:please )?(?:generate|create|build|make|try|do|continue)"
                                       r"(?: it| this| another| one)?[.!\s]*", text, re.I)
    if not forced and (followup or explicit_style(text)) and len(text) <= 240:
        for previous in reversed(messages[:-1]):
            if previous["role"] != "user":
                continue
            steps = previous.get("activity", {}).get("steps", [])
            prior = next((s for s in reversed(steps) if s.get("tool") == "generate_pdf"
                          and s.get("status") == "done"), None)
            if prior:
                return choice or prior.get("style") or infer_style(previous["content"]) or "auto"
            break
    return (choice or "auto") if direct else None


def long_style(brief, chapters):
    """Select once, before drafting. Keep an explicit theme through the last print pass."""
    requested = explicit_style(brief)
    if requested:
        return requested
    if chapters and re.search(r"\b(?:victorian|antique|engraving[s]?|parchment|"
                              r"old[- ]school|collector['’]?s edition|leather[- ]bound|classical book)\b",brief,re.I):
        return "atelier"
    if chapters and re.search(r"\b(?:storybook|novel|fiction|fairy tale|story)\b",brief,re.I):
        # Do not let a single in-world map, ledger or newspaper select a report layout.
        return next((style for style in ("grove","prism","atelier","bauhaus","blueprint")
                     if re.search(rf"\b{style}\b",brief,re.I)), "editorial")
    return infer_style(brief) or "auto"


def style_instructions(style):
    if style == "custom":
        return "For PDF output use the requested custom self-contained HTML and inline CSS. Keep all content printable."
    if style not in STYLES:
        return ("For PDF output use theme auto. Match the structure to the document's purpose. "
                "Use a meaningful title and descriptive section headings so the renderer can select the layout.")
    return (f"For PDF output use theme {style}. {STYLES[style][1]} "
            "Use one h1, parallel h2 headings, h3 for subsections and a consistent list style. "
            "Keep units in column headers and use matching precision. The renderer supplies decoration.")
