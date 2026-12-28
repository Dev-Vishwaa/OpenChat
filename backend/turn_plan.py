"""Local intent hints. The selected mode and usage ceilings remain authoritative."""
from dataclasses import dataclass
import json
import re

import usage
import research


@dataclass(frozen=True)
class Plan:
    first: str | None
    allowed: frozenset
    depth: str
    instruction: str


_NO_SEARCH = re.compile(
    r"\b(?:offline|local only|without (?:the )?(?:internet|web|browsing|search(?:ing)?)|"
    r"(?:do not|don't|never|no) (?:use (?:the )?)?(?:browse|browsing|search|web|internet|online)|"
    r"(?:only use|use only) (?:the |my )?(?:attached|uploaded|provided|following))\b", re.I)
_CREATE = re.compile(
    r"^(?:(?:please|can you|could you|would you|help me(?: to)?)\s+)*"
    r"(?:generate|create|build|make|design|export|prepare|write|produce|draw|compose)\b", re.I)
_EXPLAIN = re.compile(r"^(?:(?:please|can you|could you)\s+)*(?:explain|summari[sz]e|read|review|how|what|why|describe|define|interpret)\b", re.I)
_DEEP = re.compile(r"\b(?:deep[ -]?(?:search|research)|research (?:in depth|thoroughly))\b", re.I)
_SEARCH = re.compile(r"^(?:(?:please|can you|could you)\s+)*(?:search(?: the web)? (?:for |about )?|look up |browse (?:the )?web |find (?:online|sources|recent|current) )",re.I)
_COMPLEX = re.compile(r"\b(?:compare|evaluate|trade[- ]?offs?|investigate|debug|audit|reconcile|verify|step[- ]by[- ]step|detailed|comprehensive|multi[- ]?step|analy[sz]e|calculate|forecast|prove|research)\b", re.I)
_CHAT = re.compile(r"(?:hi|hello|hey|thanks?(?: you)?|thank you|good (?:morning|evening|afternoon)|ok(?:ay)?|bye)[\s!.?]*", re.I)
_NO_PICTURES = re.compile(r"\b(?:no|without|avoid|do not (?:add|use|include)) (?:any )?"
                          r"(?:images?|illustrations?|pictures?|artwork|photos?)\b",re.I)


def _creation_conflict(text, formats):
    if re.search(r"\b(?:search|latest|current|today|research|example of|guide to|prompt for|instructions for)\b",
                 text, re.I):
        return True
    negative = r"\b(?:without|instead|avoid|do not|don['’]t|no|never)\b"
    if "generate_pdf" not in formats:
        return bool(re.search(negative,text,re.I))
    # A writing constraint ("no recaps") must not cancel an explicit PDF
    # request. Keep restrictions on creating or delivering the file binding.
    explicit_pdf = re.search(r"\bpdfs?\b", text, re.I)
    for clause in re.split(r"[.!?;\n]", _NO_PICTURES.sub("",text)):
        match = re.search(negative,clause,re.I)
        if match and (not explicit_pdf or re.search(
                r"\b(?:pdfs?|files?|attachments?|downloads?|documents?|exports?|generate|create|"
                r"render|deliver|attach|save|print|instead|chat only|plain text)\b",
                clause[match.start():],re.I)):
            return True
    return False


def plan(text, mode, tools, *, forced=None, formats=(), attached=False, continuing=False, artifact=False):
    text = text.strip()
    allowed = set(tools)
    first = forced
    creation = re.sub(r"^(?:hey|hi|hello)[, ]+", "", text, flags=re.I) if "generate_pdf" in formats else text
    explain = _EXPLAIN.search(text)
    if _NO_SEARCH.search(text):
        allowed.difference_update(usage.SEARCH_TOOLS)
        if first in usage.SEARCH_TOOLS:
            raise ValueError("The search command conflicts with the request to work offline.")
    if continuing:
        return Plan(None, frozenset(), "continue",
            "Complete only the unfinished answer. Resume exactly where it ends, preserving code blocks, "
            "formatting and sentence boundaries. Do not repeat the existing answer or re-run tools.")
    if not artifact and not forced and not attached and _CHAT.fullmatch(text):
        return Plan(None, frozenset(), "light", "Respond briefly and directly.")
    if (forced in _OUTPUTS and not attached and not artifact and "deep_search" in allowed
            and research.needs_research(re.sub(r"^/\S+\s*", "", text))):
        first = "deep_search"
    if not forced and not explain:
        if (_DEEP.search(text) or (not attached and not artifact and research.needs_research(text))) and "deep_search" in allowed:
            first = "deep_search"
        elif _SEARCH.search(text) and "web_search" in allowed:
            first = "web_search"
        elif (len(formats) == 1 and _CREATE.search(creation) and not attached
              and not _creation_conflict(text, formats)):
            first = next(iter(formats))
    if not forced and explain and not re.search(r"\b(?:then|also|and) (?:create|generate|prepare|build|make|export|search)\b", text, re.I):
        allowed = {t for t in allowed if not t.startswith("generate_")}
    if first not in allowed:
        first = None
    # A file can supply evidence but cannot request tools. Only expose operations
    # the user explicitly requested in the question itself.
    if artifact:
        requested = set(formats) if _CREATE.search(text) else set()
        if first:
            requested.add(first)
        allowed.intersection_update(requested)
    complex_task = attached or formats or first == "deep_search" or len(text)>650 or _COMPLEX.search(text)
    depth = "careful" if mode == "Precise" or (mode == "Balanced" and complex_task) else "standard"
    instruction = ""
    if depth == "careful":
        instruction = ("Check requested constraints, numbers, units and contradictions before answering. "
            "Use only supported facts and identify uncertainty. Check returned tool results for errors "
            "and correct the specific problem before retrying. Do not claim an export succeeded without a saved file.")
    return Plan(first, frozenset(allowed), depth, instruction)


_OUTPUTS = {
    "generate_doc": (r"word document|docx", ".docx"),
    "generate_ppt": (r"pptx?|presentation|powerpoint|slide deck", ".pptx"),
    "generate_excel": (r"spreadsheet|excel|xlsx|workbook", ".xlsx"),
    "generate_pdf": (r"pdf", ".pdf"),
}


_EXPORT_SUFFIXES = {name: spec[1] for name, spec in _OUTPUTS.items()}
_EXPORT_SUFFIXES.update(generate_image=".png", generate_app=".zip")


class Workflow:
    """Order explicit deliverables only. The caller still applies the normal tool budget."""
    def __init__(self, text, plan):
        self.queue, self.done, self.failed = [], [], []
        self.attempts = 0
        # A separate "do not run scripts" instruction does not negate requested files.
        text = re.sub(r"\b(?:do not|don['’]t|never|avoid) (?:run|running|use|using) (?:any )?(?:scripts?|code)\b", "", text, flags=re.I)
        if re.search(r"\b(?:without|not|never|instead|except|or|don['’]t|avoid|example|convert|how to)\b",text,re.I):
            return
        request = re.search(r"\b(?:create|make|build|export|prepare|generate|produce|design|write)\b",text,re.I)
        if not request and plan.first in usage.SEARCH_TOOLS and re.search(
                r"(?:^/(?:pdf|generate_pdf)\b|\b(?:in|as|into|to)\s+(?:a\s+)?(?:professional\s+)?pdf\b)", text, re.I
                ) and "generate_pdf" in plan.allowed:
            self.queue = [plan.first, "generate_pdf"]
            return
        if not request:
            return
        clause = text[request.end():]
        outputs = []
        for name,(pattern,_) in _OUTPUTS.items():
            match = re.search(rf"\b(?:{pattern})\b",clause,re.I)
            if match and name in plan.allowed:
                outputs.append((match.start(),name))
        if plan.first in ("deep_search","web_search"):
            self.queue.append(plan.first)
        self.queue.extend(name for _,name in sorted(outputs))
        if len(self.queue)<2 or (not self.queue[0].endswith("search") and not re.search(r"\b(?:and|also|then|both|plus)\b|[,&+]",clause,re.I)):
            self.queue.clear()

    @staticmethod
    def valid_result(name, result):
        valid = not result.get("error") and not result.get("exit_code")
        if name in _EXPORT_SUFFIXES:
            from file_store import output_path
            path = result.get("file")
            valid = valid and isinstance(path, str) and path.lower().endswith(_EXPORT_SUFFIXES[name])
            if valid:
                try:
                    location = output_path(path)
                    valid = location.is_file() and location.stat().st_size > 0
                except (OSError,ValueError):
                    valid = False
        elif name == "deep_search":
            valid = valid and bool(result.get("hybrid_retrieval_findings"))
        elif name == "web_search":
            valid = valid and bool(result.get("hybrid_retrieval_findings") or
                                   (result.get("results") and not result.get("source_type")))
        else:
            valid = valid and bool(result.get("results"))
        return valid

    @classmethod
    def checked_exports(cls, turn):
        """Only a complete final batch of successful exports can stand in for narration."""
        start = len(turn)
        while start and turn[start-1]["role"] == "tool":
            start -= 1
        if not start or start == len(turn):
            return []
        calls = turn[start-1].get("tool_calls") or []
        if len(calls) != len(turn) - start:
            return []
        names = []
        for call, msg in zip(calls, turn[start:]):
            name = call.get("function", {}).get("name")
            if name not in _EXPORT_SUFFIXES or not call.get("id") or call["id"] != msg.get("tool_call_id"):
                return []
            try:
                result = json.loads(msg["content"])
            except (TypeError, ValueError, KeyError):
                return []
            if not isinstance(result, dict) or not cls.valid_result(name, result):
                return []
            names.append(name)
        return names

    def restore(self, name, result):
        """On explicit resume, omit only verified steps, in any completion order."""
        if name in self.queue and self.valid_result(name, result):
            self.queue.remove(name)
            self.done.append(name)

    def observe(self, name, result):
        if not self.queue or name != self.queue[0]:
            return
        self.attempts += 1
        valid = self.valid_result(name, result)
        if valid:
            self.done.append(self.queue.pop(0))
        elif self.attempts < 2 and name in _OUTPUTS:
            return
        else:
            self.failed.append(self.queue.pop(0))
            if name in usage.SEARCH_TOOLS:
                self.failed.extend(self.queue)
                self.queue.clear()
        self.attempts = 0

    def instruction(self):
        return ("Requested steps remaining: " + ", ".join(self.queue) +
                ". Checked results: " + ", ".join(self.done) +
                ". Missing results: " + ", ".join(self.failed) +
                ". Carry the same facts into each file. Correct a failed step using its error. "
                "Report missing outputs honestly. Never repeat a completed step.")


def join_continuation(previous, extra):
    """Remove a replayed prefix without eating a short, intentional repeated word."""
    if extra.startswith(previous):
        extra = extra[len(previous):]
    else:
        for size in range(min(len(previous),len(extra),2048), 11, -1):
            if previous.endswith(extra[:size]):
                extra = extra[size:]
                break
    if not extra.strip():
        raise ValueError("The continuation contained no new text. Your saved reply is unchanged.")
    if (previous[-1:].isalnum() or previous.endswith((".", "!", "?", ",", ":"))) and extra[:1].isupper():
        extra = " " + extra
    return previous + extra
