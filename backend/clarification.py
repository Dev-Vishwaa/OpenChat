"""A question ends a turn. Only a subsequent user reply can start work."""
import json
import re

NAME = "ask_clarification"
SCHEMA = {"type":"function","function":{
    "name":NAME,
    "description":(
        "Only if a missing decision materially changes the deliverable and cannot be inferred, "
        "ask one specific question BEFORE doing work. Offer 2–4 concrete answers, best default first. "
        "Never ask for confirmation, preferences already provided, secrets, or routine details. "
        "If a reasonable assumption suffices, proceed instead. Call this alone."),
    "parameters":{"type":"object","properties":{
        "question":{"type":"string"},
        "options":{"type":"array","minItems":2,"maxItems":4,"items":{"type":"string"}}
    },"required":["question","options"]}}}


def enabled(text):
    return not re.search(r"\b(?:don['’]?t ask|do not ask|no (?:more )?questions|"
                         r"no clarification|use (?:your )?(?:best )?(?:judgment|defaults?)|"
                         r"you (?:decide|choose)|surprise me)\b",text,re.I)


def question(text, options):
    if not isinstance(text,str) or not isinstance(options,list):
        raise ValueError("A clarification needs a question and distinct choices.")
    clean = []
    for option in options:
        if isinstance(option,str):
            label = " ".join(option.split())
            if (label and len(label)<=120 and label.casefold() not in {s.casefold() for s in clean}
                    and not re.search(r"^(?:/|@)|https?://|[<>]",label,re.I)):
                clean.append(label)
    if not 2<=len(clean)<=4 or not 3<=len(text.strip())<=320:
        raise ValueError("A clarification needs two to four short alternatives.")
    return {"role":"assistant","content":text.strip(),"clarification":{"options":clean}}


def parse(arguments):
    try:
        data = json.loads(arguments)
        if isinstance(data,dict):
            return question(data.get("question"),data.get("options"))
    except (ValueError,TypeError):
        pass
    # Don't block a typed answer just because a provider returned malformed options.
    return {"role":"assistant","content":"What result would you like me to produce? Include the topic and the format you need."}


def from_list(text):
    """Some providers respond with a selection prompt instead of calling the tool."""
    if len(text)>1800 or "\x60\x60\x60" in text:
        return None
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not 3<=len(lines)<=6:
        return None
    if not re.search(r"\b(?:(?:please |you can )?(?:choose|pick|select) (?:one|an? |which)|"
                     r"which .{0,90}(?:would you|do you|should I|shall I))\b",lines[0],re.I):
        return None
    options = []
    for line in lines[1:]:
        label = re.match(r"(?:\*\*)?(?:\d[.)]|[A-D][.)]|[-*•])(?:\*\*)?\s+(.+)",line)
        if not label:
            if len(options)>=2 and line==lines[-1] and line.endswith("?"):
                break
            return None
        name = re.split(r"\s+[–—-]\s+|\*\*:\s+",label[1],maxsplit=1)[0].replace("**","").strip()
        options.append(name)
    try:
        result = question(lines[0],options)
    except ValueError:
        return None
    if result["clarification"]["options"]!=options:
        return None
    # Keep useful explanations from the prose, e.g. target audience descriptions.
    result["content"] = text
    return result


def missing_subject(text):
    """A bare format is not a topic. No extra provider call for a blank brief."""
    if not enabled(text):
        return None
    match = re.fullmatch(r"(?:(?:please|can you|could you|make|create|build|generate|prepare|write|"
                         r"design|give|me|a|an|the|professional|new|simple|polished)\s+)*"
                         r"/?(pdf|docx?|word document|pptx?|presentation|slide deck|website|app|game)"
                         r"(?:\s+(?:please|for me|file))?[.!? ]*",text.strip(),re.I)
    if not match:
        return None
    kind = match[1].lower()
    if kind=="game":
        return question("What kind of game should I build?",["A puzzle game","An arcade game","A story adventure"])
    if kind in ("app","website"):
        return question("What should visitors be able to do?",
                        ["Explore a portfolio","Plan tasks","Browse a product catalog"])
    return question("What should the document cover?",
                    ["A guide to a new skill","A business proposal","A short illustrated story","A research overview"])


def response(messages, prompt):
    """Recover the user brief only for a reply linked to the immediately preceding question."""
    reply = prompt.get("clarification_id")
    if not reply:
        return None
    index = next(i for i,m in enumerate(messages) if m is prompt)
    if index<2 or not messages[index-1].get("clarification") or messages[index-1].get("id")!=reply:
        return None
    original = messages[index-2]
    if original.get("role")!="user":
        return None
    brief = original["content"].strip()
    if not brief.startswith("/") and missing_subject(brief):
        for pattern,command in ((r"\bpdf\b","/pdf"),(r"\b(?:docx?|word document)\b","/docx"),
                                (r"\b(?:pptx?|presentation|slide deck)\b","/ppt")):
            if re.search(pattern,brief,re.I):
                brief = command+" "+brief
                break
    return brief+"\n\nI have now answered your question. My answer is: "+prompt["content"]
