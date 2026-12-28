"""Deliver an existing answer as a file, without asking a model to reproduce it."""
import re

import pdf_delivery
from file_store import InvalidPath, open_new, output_path, validate_filename


EXTENSIONS = set("html htm css js jsx ts tsx py json csv md txt xml yaml yml sql java c cpp cs go rs php rb lua kt swift vue sh ps1".split())
ALIASES = {"javascript": "js", "typescript": "ts", "python": "py", "python3": "py",
           "markdown": "md", "text": "txt", "plaintext": "txt", "c++": "cpp",
           "csharp": "cs", "c#": "cs", "rust": "rs", "ruby": "rb", "kotlin": "kt",
           "bash": "sh", "powershell": "ps1"}
TYPES = EXTENSIONS | set(ALIASES) | {"pdf", "docx", "xlsx", "pptx", "zip", "png", "jpg", "svg"}
FORMAT = "|".join(map(re.escape, sorted(TYPES, key=len, reverse=True)))
# Match the entire request. A change, conversion or new brief needs normal routing.
REQUEST = re.compile(
    r"(?:(?:can|could|would) you )?(?:(?:please|pls|just|only|simply) )*"
    r"(?:(?:send|give|provide|share|attach|export|save|download|get|let me download|i (?:just )?(?:want|need)|can i get|can i have) )?"
    r"(?:me )?(?:(?:it|that|this|the code|this code)(?: to me)? (?:as|in) )?"
    r"(?:(?:the|a|an|my|that|this|actual|original|same|just|only|downloadable|source|code) )*"
    rf"(?:\.?(?P<format>{FORMAT}) )?(?:files?|download|attachment|download link)"
    r"(?: (?:to me|here|in chat|directly|please|pls|only|again|instead|without (?:showing )?(?:the )?code|not (?:the )?code))*"
)
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})([^\r\n]*)\r?$", re.M)
FILENAME = re.compile(r"(?<![\w./\\-])([\w-][\w.-]{0,100}\.[a-zA-Z0-9]+)(?![\w./\\-])")


def requested_format(prompt):
    """None means no direct delivery. An empty string accepts the original type."""
    if not isinstance(prompt, str) or len(prompt) > 200:
        return None
    text = " ".join(prompt.casefold().replace(",", " ").split()).strip(" .!?")
    match = REQUEST.fullmatch(text)
    if not match:
        return None
    kind = match["format"] or ""
    return ALIASES.get(kind, kind)


def code_blocks(answer):
    """Read only closed Markdown fences. Keep source whitespace and line endings."""
    # Skip hidden reasoning without rewriting literal tags in the source.
    hidden = iter(re.finditer(r"<think>.*?(?:</think>|\Z)", answer, re.S))
    region = next(hidden, None)
    opening = None
    for marker in FENCE.finditer(answer):
        if opening is None:
            while region and region.end() <= marker.start():
                region = next(hidden, None)
            if region and region.start() <= marker.start():
                continue
            opening = marker
            continue
        if (marker[2].strip() or marker[1][0] != opening[1][0]
                or len(marker[1]) < len(opening[1])):
            continue
        source = answer[opening.end() + 1:marker.start()]
        info = opening[2].strip().split()
        lang = info[0].lower() if info else ""
        ext = ALIASES.get(lang, lang)
        if not ext and re.match(r"\s*<(?:!doctype html|html)\b", source, re.I):
            ext = "html"
        if ext in EXTENSIONS and source.strip():
            prose = answer[max(0, opening.start()-300):opening.start()] + "\n" + answer[marker.end():marker.end()+300]
            # Model prose can use a nonbreaking hyphen in a suggested filename.
            prose = prose.replace("‑", "-").replace("‐", "-")
            names = [name for name in FILENAME.findall(prose) if name.lower().endswith("." + ext)]
            title = re.search(r"<title\b[^>]*>([^<]{1,150})</title>", source, re.I) if ext == "html" else None
            stem = re.sub(r"[^\w]+", "-", title[1].lower()).strip("-")[:72] if title else ""
            name = names[0] if names else (stem or "code") + "." + ext
            try:
                validate_filename(name)
            except InvalidPath:
                name = "code." + ext
            yield name, source
        opening = None


def matches(path, data):
    return path.is_file() and path.stat().st_size == len(data) and path.read_bytes() == data


def save_source(name, source):
    """Never overwrite a workspace edit or a different chat's file."""
    stem, ext = name.rsplit(".", 1)
    data = source.encode("utf-8")
    for n in range(1, 101):
        path = output_path(name if n == 1 else f"{stem}-{n}.{ext}")
        try:
            stream = open_new(path, binary=True)
        except FileExistsError:
            if matches(path, data):
                return path.name
            continue
        try:
            with stream:
                stream.write(data)
        except OSError:
            path.unlink(missing_ok=True)
            raise
        return path.name
    raise FileExistsError("No available output filename")


def complete(message):
    return (message.get("role") == "assistant" and not message.get("tool_calls")
            and not message.get("interrupted"))


def for_display(messages):
    """Fold older code reprints only when the original has an exact saved copy.

    No files are created on read. Keep the old answer accessible, since a model
    may have changed the source when it was asked to repeat it.
    """
    output = list(messages)
    for i, prompt in enumerate(messages):
        if (not i or i+1 == len(messages) or prompt["role"] != "user"
                or "published_files" in prompt or prompt.get("attachments") or prompt.get("artifact")):
            continue
        ext = requested_format(prompt["content"])
        original, reply = messages[i-1], messages[i+1]
        if ext is None or not complete(original) or not complete(reply):
            continue
        blocks = list(code_blocks(original.get("content") or ""))
        repeated = list(code_blocks(reply.get("content") or ""))
        if len(blocks) != 1 or len(repeated) != 1 or blocks[0][0] != repeated[0][0]:
            continue
        name, source = blocks[0]
        if ext and not name.lower().endswith("." + ext):
            continue
        try:
            path = output_path(name)
            data = source.encode("utf-8")
            if matches(path, data):
                output[i] = {**prompt, "published_files": [name]}
                output[i+1] = {**reply, "delivered_files": [name], "fold_reprint": True}
        except (OSError, InvalidPath):
            continue
    return output


def direct_reply(messages):
    prompt = messages[-1]
    if (prompt["role"] != "user" or prompt.get("attachments") or prompt.get("artifact")
            or len(messages) < 3 or not complete(messages[-2])):
        return None
    ext = requested_format(prompt["content"])
    if ext is None:
        return None
    start = next((i for i in range(len(messages)-3, -1, -1) if messages[i]["role"] == "user"), None)
    if start is None:
        return None
    turn = messages[start:-1]
    published = pdf_delivery.final_outputs(turn)
    if published is None and start and len(turn) == 2:
        # A repeated download after a legacy reprint should use the same file
        # the user sees on the card, even if the old model changed the code.
        previous = for_display(messages[start-1:-1])[-1]
        if previous.get("fold_reprint"):
            published = previous["delivered_files"]
    try:
        if published is not None:
            files = [f for f in published if not ext or f.lower().endswith("." + ext)]
            if not files or not all(output_path(f).is_file() for f in files):
                return None
        else:
            blocks = [(name, code) for name, code in code_blocks(turn[-1].get("content") or "")
                      if not ext or name.lower().endswith("." + ext)]
            if not blocks:
                return None
            if len(blocks) > 1:
                return {"role": "assistant", "content": "There are several code blocks. Use Download on the block you want."}
            files = [save_source(*blocks[0])]
    except (OSError, InvalidPath):
        return {"role": "assistant", "content": "I couldn’t save the file locally. The original answer is still available above."}
    return {"role": "assistant", "content": "Here’s your file." if len(files) == 1 else "Here are your files.",
            "delivered_files": files}
