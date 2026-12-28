"""Publish PDF replacements once per turn, including for existing conversations."""
import json
import re

PER_OUTPUT = re.compile(
    r"\bpdfs?\s+(?:(?:one\s+)?for\s+(?:each|every)|each\b|per\b)"
    r"|\bpdf\b(?!\s+(?:style|theme|layout|format))[^.?!\n]{0,100}?\b(?:and|plus)\b"
    r"[^.?!\n]{0,100}?\bpdf\b(?!\s+(?:style|theme|layout|format))", re.I)
MULTIPLE = re.compile(
    r"\bpdfs\b|\b(?:two|three|four|five|six|seven|eight|nine|ten|[2-9]|\d{2})\s+(?:separate\s+)?pdf\b"
    r"(?!\s+(?:styles?|themes?|layouts?|pages?|chapters?|formats?))"
    r"|\b(?:multiple|separate|different|distinct|both|individual|two|three|four|five|[2-9])\s+"
    r"(?:pdf\s+)?(?:versions|documents|reports|files)\b", re.I
)


def requested_set(prompt):
    """Use identical intent for execution, publication and reloading old chats."""
    if PER_OUTPUT.search(prompt):
        return True
    if re.search(r"\b(?:one|single|combined|merged)\s+pdf\b", prompt, re.I):
        return False
    return bool(MULTIPLE.search(prompt))


def is_pdf(name):
    return isinstance(name, str) and name.lower().endswith(".pdf")


def revision_text(messages, brief):
    """Only reuse the previous turn's published PDF, never an unprinted draft."""
    if not re.search(r"^(?:(?:please|can you|could you|hey)[, ]+)*(?:redo|revise|redesign|improve|rework|"
                     r"rewrite|regenerate|reformat|expand|shorten|change|update|add (?:\w+ ){0,3}(?:images|illustrations))\b"
                     r"|\b(?:this|previous|same|that) (?:pdf|story|document)\b",brief[:500],re.I):
        return ""
    start = next((i for i in range(len(messages)-1,-1,-1) if messages[i]["role"] == "user"), None)
    if start is None:
        return ""
    previous = messages[start:]
    published = published_pdfs(previous)
    if not published or len(published) != 1:
        return ""
    calls = {call.get("id"):call.get("function",{}) for msg in previous for call in msg.get("tool_calls") or []}
    for msg in reversed(previous):
        if msg["role"] != "tool":
            continue
        fn = calls.get(msg.get("tool_call_id"),{})
        if fn.get("name") != "generate_pdf":
            continue
        try:
            result = json.loads(msg["content"])
            if not isinstance(result,dict) or result.get("error") or result.get("file") != published[0]:
                continue
            args = json.loads(fn["arguments"])
        except (ValueError,KeyError,TypeError):
            continue
        html = args.get("html_content") if isinstance(args,dict) else None
        if not isinstance(html,str) or len(html)>2_000_000:
            continue
        from bs4 import BeautifulSoup
        from long_context import excerpts
        body = BeautifulSoup(html,"html.parser")
        for tag in body.select("head, script, style, svg, img, template, iframe, object, noscript"):
            tag.decompose()
        return excerpts(body.get_text("\n",strip=True),brief,7000)
    return ""


def published_pdfs(turn):
    """None means there were no PDF tool outputs. An empty list withholds drafts."""
    batches = []
    for message in turn:
        if message["role"] != "tool" or ".pdf" not in str(message.get("content", "")).lower():
            continue
        try:
            result = json.loads(message["content"])
        except (TypeError, ValueError):
            continue
        if not isinstance(result, dict):
            continue
        extras = result.get("files")
        names = [result.get("file"), *(extras if isinstance(extras, list) else [])]
        pdfs = [n for n in names if is_pdf(n)]
        if pdfs and not result.get("error") and not result.get("exit_code"):
            batches.append(pdfs)
    if not batches:
        return None
    if turn[-1]["role"] != "assistant" or turn[-1].get("interrupted") or turn[-1].get("tool_calls"):
        return []
    prompt = turn[0].get("content") or ""
    if requested_set(prompt):
        return list(dict.fromkeys(n for batch in batches for n in batch))
    return list(dict.fromkeys(batches[-1]))


# Each tool result is one batch. A single script can legitimately export several
# related files. Keep those together, and pair app previews with their ZIP.
SETS = {
    "docx": r"documents|docs|docx files|letters|word files|reports|resumes",
    "pptx": r"presentations|decks|powerpoints|pptx files|slideshows",
    "xlsx": r"workbooks|spreadsheets|excel files|xlsx files",
    "image": r"images|pictures|illustrations|photos|logos",
    "app": r"apps|applications|projects|websites",
}


def keep_set(prompt, kind):
    if not prompt or kind not in SETS:
        return True
    words = SETS[kind]
    return bool(re.search(
        rf"\b(?:{words})\b|\b(?:separate|multiple|individual|distinct|both|different|two|three|four|five|[2-9]|\d{{2,}})"
        r"(?:\s+\w+){0,2}\s+(?:versions|files|variants|alternatives|copies|options)\b"
        r"|\b(?:document|report|presentation|deck|spreadsheet|workbook|image|app|docx|pptx|xlsx)\s+(?:for each|per|for every)\b",
        prompt, re.I))


def final_outputs(turn):
    """A shared manifest for live delivery and reloading a conversation."""
    if turn and turn[-1].get("role") == "assistant" and turn[-1].get("delivered_files"):
        if turn[-1].get("interrupted") or turn[-1].get("tool_calls"):
            return []
        return list(dict.fromkeys(turn[-1]["delivered_files"]))
    batches = {}
    for msg in turn:
        if msg.get("role") != "tool":
            continue
        try:
            result = json.loads(msg.get("content", ""))
        except (TypeError, ValueError):
            continue
        if not isinstance(result, dict) or result.get("error") or result.get("exit_code"):
            continue
        group = {}
        primary = result.get("file")
        extras = result.get("files")
        for name in [primary, *(extras if isinstance(extras, list) else [])]:
            if not isinstance(name, str) or not name or is_pdf(name):
                continue
            ext = name.rsplit(".", 1)[-1].lower()
            kind = ext if ext in ("docx", "pptx", "xlsx") else "other"
            if name == primary and result.get("image_url"):
                kind = "image"
            if name == primary and (result.get("project_id") or result.get("preview_file")):
                kind = "app"
            group.setdefault(kind, []).append(name)
        preview = result.get("preview_file")
        if isinstance(preview, str) and preview:
            group.setdefault("app", []).insert(0, preview)
        for kind, names in group.items():
            batches.setdefault(kind, []).append(names)
    pdfs = published_pdfs(turn)
    if not batches and pdfs is None:
        return None
    if turn[-1]["role"] != "assistant" or turn[-1].get("interrupted") or turn[-1].get("tool_calls"):
        return []
    prompt = turn[0].get("content", "")
    files = list(pdfs or [])
    for kind, groups in batches.items():
        for names in groups if keep_set(prompt, kind) else groups[-1:]:
            files.extend(names)
    return list(dict.fromkeys(files))


def for_display(messages):
    """Annotate prompt copies without modifying stored history or model context."""
    output = list(messages)
    starts = [i for i, m in enumerate(messages) if m["role"] == "user"]
    for start, end in zip(starts, starts[1:] + [len(messages)]):
        turn = messages[start:end]
        files = final_outputs(turn)
        if files is not None:
            output[start] = {**messages[start], "published_files": files}
            pdfs = published_pdfs(turn)
            if pdfs is not None:
                output[start]["published_pdfs"] = pdfs
    return output
