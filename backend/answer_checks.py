"""Conservative, local checks on a completed reply. Do not execute model text."""
from decimal import Decimal
import json
import operator
import re
from generation_styles import EVENT_DETAILS, event_brief
from retrieval import canonical, tokens
from usage import SEARCH_TOOLS

_URL = re.compile(r"https?://[^\s)\]>】<>]+")
_NUMBER = r"-?\d{1,12}(?:\.\d{1,8})?"
_EQUATION = re.compile(rf"(?:^|[:=]\s*)({_NUMBER})\s*([+*/×÷−-])\s*({_NUMBER})\s*=\s*({_NUMBER})(?=\s*$|[.!]\s*$)", re.M)
_OP = {"+":operator.add, "-":operator.sub, "−":operator.sub, "*":operator.mul,
       "×":operator.mul, "/":operator.truediv, "÷":operator.truediv}


def evidence_chart(brief, answer):
    """Group section columns by document only on an explicit per-reference request."""
    if not re.search(r"\bcolumn (?:per|for each) (?:reference|document)\b", brief, re.I) or '~~~' in answer or chr(96)*3 in answer:
        return answer
    heading = r"([A-Za-z]+\d+)\s*§\s*(\d+(?:\.\d+)*)"
    passages = {}
    for match in re.finditer(r'\b'+heading+r'\s*(?:says|states|reads|:)\s*[“"]([^”"]+)[”"]',brief,re.I):
        key = match[1], match[2]
        if key in passages:
            return answer
        passages[key] = match[3]
    if not passages:
        return answer
    lines = answer.splitlines()
    for start, line in enumerate(lines):
        if not line.startswith("|") or "§" not in line:
            continue
        end = start
        rows = []
        while end < len(lines) and lines[end].startswith("|") and lines[end].rstrip().endswith("|"):
            rows.append([cell.strip() for cell in lines[end].strip()[1:-1].split("|")])
            end += 1
        if len(rows)<3 or any(len(row)!=len(rows[0]) for row in rows):
            continue
        if not all(re.fullmatch(r":?-+:?", c) for c in rows[1]):
            continue
        specs = [re.fullmatch(heading, h.strip("*")) for h in rows[0][1:]]
        if not specs or any(not m or m.groups() not in passages for m in specs):
            continue
        refs = list(dict.fromkeys(m[1] for m in specs))
        if set(refs) != {key[0] for key in passages}:
            continue
        table = [[rows[0][0], *refs], ["---"]*(len(refs)+1)]
        for row in rows[2:]:
            evidence = {ref:[] for ref in refs}
            for spec, value in zip(specs, row[1:]):
                if not value:
                    return answer
                if re.fullmatch(r"(?:❌\s*)?not shown\.?",value,re.I):
                    continue
                value = value.removeprefix("✅").strip()
                source = passages[spec.groups()]
                def quote(m):
                    return m[0] if m[1] in source else m[1]
                value = re.sub(r'[“"]([^”"]+)[”"]',quote,value)
                evidence[spec[1]].append(f"§{spec[2]} {value}")
            table.append([row[0], *[" / ".join(evidence[r]) or "Not shown" for r in refs]])
        lines[start:end] = ["| " + " | ".join(row) + " |" for row in table]
        return "\n".join(lines)
    return answer


def records(turn):
    ids = set()
    for m in turn:
        for call in m.get("tool_calls") or []:
            if call["function"]["name"] in SEARCH_TOOLS:
                ids.add(call["id"])
        if m["role"] == "tool" and m.get("tool_call_id") in ids:
            try:
                data = json.loads(m["content"])
            except (TypeError,ValueError):
                continue
            if isinstance(data,dict):
                yield data


def repair_citations(turn, text):
    """Expand Lightning's abbreviated citations only against pages read this turn."""
    if not text or "【" not in text:
        return text
    aliases = {}
    for data in records(turn):
        for row in data.get("hybrid_retrieval_findings") or [data]:
            url = row.get("url") or row.get("source_url")
            if not canonical(url) or re.search(r"[\[\]<>【】\x60()]", url):
                continue
            if not (row.get("highly_relevant_excerpt") or row.get("content")):
                continue
            for key in (url, canonical(url)):
                key = re.sub(r"\?featured_on=[\w.-]+$", "", key)
                key = key.split("://",1)[-1].removeprefix("www.")
                aliases.setdefault(key, set()).add(url)
    def expand(match):
        label = match.group(1)
        if not label:
            return match.group()
        key = re.sub(r"^https?://", "", label).removeprefix("www.")
        urls = aliases.get(key, set())
        if len(urls) != 1 or label in urls:
            return match.group()
        return "【" + next(iter(urls)) + "】"
    return re.sub(r"~~~.*?~~~|\x60{3}.*?\x60{3}|\x60[^\x60\n]*\x60|【([^\s【】]{1,4096})】", expand, text, flags=re.S)


def for_display(messages):
    """Update earlier replies for display only. Leave stored history untouched."""
    start = 0
    for i, msg in enumerate(messages):
        if msg["role"] == "user":
            start = i
        elif msg["role"] == "assistant" and not msg.get("tool_calls") and "【" in (msg.get("content") or ""):
            content = repair_citations(messages[start:i], msg["content"])
            if content != msg["content"]:
                checks = review(messages[start:i], content) or {"notes":[]}
                checks["notes"].extend(n for n in msg.get("checks",{}).get("notes",[])
                                       if n.startswith("Could not verify completion"))
                messages[i] = {**msg, "content":content, "checks":checks}
    return messages


def figures(text):
    return set(re.findall(r"\b\d+(?:\.\d+)?\b",re.sub(r"(?<=\d),(?=\d{3}\b)", "", text)))


def event_additions(turn):
    """Flag operational promises in successful exports, never in discarded drafts."""
    if not turn or turn[0].get("role")!="user" or turn[0].get("attachments"):
        return []
    brief = turn[0].get("content","")
    if not event_brief(brief):
        return []
    requests, exports = {}, {}
    for msg in turn:
        for call in msg.get("tool_calls") or []:
            fn = call["function"]
            if fn["name"] in SEARCH_TOOLS:
                return []
            if fn["name"] in ("generate_doc", "generate_ppt", "generate_pdf"):
                requests[call["id"]] = fn
        fn = requests.get(msg.get("tool_call_id"))
        if fn and msg["role"]=="tool":
            try:
                result = json.loads(msg["content"])
            except (ValueError, TypeError, KeyError):
                continue
            if isinstance(result,dict) and result.get("file") and not result.get("error"):
                exports[fn["name"]] = str(fn.get("arguments",""))
    if not exports:
        return []
    content = " ".join(exports.values()).replace("&amp;", "&")
    topics = EVENT_DETAILS
    extra = [name for name, pattern in topics.items()
             if re.search(pattern, content, re.I) and not re.search(pattern, brief, re.I)]
    return ["Confirm event details added to the files before sharing — "+", ".join(extra)+"."] if extra else []


def correct(turn, answer):
    """Only change unambiguous equations and near-verbatim numeric source claims."""
    pages = {}
    for data in records(turn):
        for row in data.get("hybrid_retrieval_findings") or [data]:
            url = canonical(row.get("url") or row.get("source_url"))
            passage = row.get("highly_relevant_excerpt") or row.get("content")
            if url and isinstance(passage,str):
                pages.setdefault(url, []).append(passage[:160000])
    changes = []
    output = []
    fence = None
    for line in answer.splitlines(keepends=True):
        clean = line.strip()
        if clean.startswith(("\x60\x60\x60","~~~")):
            marker = clean[:3]
            fence = None if fence==marker else fence or marker
            output.append(line)
            continue
        if fence or line.startswith(("    ","\t")) or "\x60" in clean or len(changes)>=10:
            output.append(line)
            continue
        match = _EQUATION.fullmatch(clean)
        if match and clean[0] not in ":=":
            a,op,b,shown = match.groups()
            if op not in ("/","÷") or (Decimal(b) and Decimal(a)%Decimal(b)==0):
                result = _OP[op](Decimal(a),Decimal(b))
                if Decimal(shown)!=result:
                    value = format(result.normalize(),"f")
                    changes.append(f"Checked {a} {op} {b} and corrected {shown} to {value}.")
                    line = line.replace(clean,clean[:match.start(4)]+value)
        elif pages and len(clean)<400:
            # Limit substitutions to a single literal fact followed by one citation.
            cite = re.fullmatch(r"([A-Za-z][\w ,'-]{10,100} )(\d{1,9})((?: [A-Za-z-]+){1,4})[.]? (?:\[[^]]+\]\(|【)(https?://[^\s)】]+)[)】][.]?", clean)
            if cite and not re.search(r"\d",cite[1]):
                pattern = r"(?:^|(?<=[.!?])\s+)"+re.escape(cite[1])+r"(\d{1,9})"+re.escape(cite[3])+r"(?=\s*[.!?]|\s*$)"
                found = {v for excerpt in pages.get(canonical(cite[4]),[])
                         for v in re.findall(pattern,excerpt,re.I)}
                if len(found)==1 and cite[2] not in found:
                    actual = found.pop()
                    changes.append(f"Corrected {cite[2]} to {actual} to match the cited passage.")
                    line = line.replace(clean,clean[:cite.start(2)]+actual+clean[cite.end(2):])
        output.append(line)
    return "".join(output), changes


def review(turn, answer):
    text = re.sub(r"~~~.*?~~~|\x60{3}.*?\x60{3}|\x60[^\x60\n]*\x60", "", answer, flags=re.S)
    notes, pages, leads = event_additions(turn), {}, set()
    count = 0
    for a, op, b, shown in _EQUATION.findall(text.replace("**",""))[:25]:
        count += 1
        if op in "/÷" and Decimal(b)==0:
            notes.append("Division by zero has no defined result.")
            continue
        result = _OP[op](Decimal(a),Decimal(b))
        if result != Decimal(shown) and (op not in "/÷" or result == result.to_integral() or abs(result-Decimal(shown)) > Decimal("0.005")):
            notes.append(f"Arithmetic mismatch. {a} {op} {b} gives {result.normalize():f}, not {shown}.")
    for data in records(turn):
        for row in data.get("hybrid_retrieval_findings") or [data]:
            url = canonical(row.get("url") or row.get("source_url"))
            passage = row.get("highly_relevant_excerpt") or row.get("content")
            if url and isinstance(passage,str):
                pages[url] = pages.get(url,"") + " " + passage[:160000]
        leads.update(canonical(row.get("href")) for row in data.get("results",[]) if isinstance(row,dict))
    if pages or leads:
        urls = {canonical(u.rstrip(".,;:")) for u in _URL.findall(text)}
        if not urls:
            notes.append("No direct source link appears in this reply.")
        if urls - pages.keys() - leads:
            notes.append("A link in the answer was not among the retrieved sources.")
        if (urls & leads) - pages.keys() or not pages:
            notes.append("Some evidence is only a search snippet. Check the original page.")
        # A separate calculation or conclusion after a cited sentence is not
        # necessarily a figure taken from that source. Preserve wrapped prose
        # and abbreviations like "Nov. 14" in the same claim.
        claims = re.split(r"\n|(?<=[)】])[.!?]\s+", text, maxsplit=120)
        for line in claims[:120]:
            selected = {canonical(u.rstrip(".,;:")) for u in _URL.findall(line)} & pages.keys()
            if not selected:
                continue
            claim = re.sub(r"^\s*\d+[.)]\s*","",_URL.sub("",line))
            evidence = " ".join(pages[url] for url in selected)
            missing = figures(claim) - figures(evidence)
            if missing:
                notes.append("Figures missing from linked passages: " + ", ".join(sorted(missing)[:5]))
            words = {w for w in tokens(claim) if len(w)>3}
            if len(words)>=4 and not words.intersection(tokens(evidence)):
                notes.append("Little wording in common with a cited passage. Check the claim against its source.")
            if len(notes)>=5:
                break
    if notes or count or pages:
        return {"equations":count,"pages":len(pages),"notes":list(dict.fromkeys(notes))[:5]}
