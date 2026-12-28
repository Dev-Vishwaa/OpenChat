"""Daily usage reporting and per-task reservations for provider calls and tools."""

from contextlib import closing
from datetime import datetime, timezone
import json
import re
import sqlite3
import uuid
import config
import artifact_context
import long_context
from retrieval import focus_excerpt

MODE_TEMPERATURES = {"Fast": 0.8, "Balanced": 0.5, "Precise": 0.1}

MODES = {
    "Fast": {"output": 1024, "rounds": 3, "tools": 2, "search": 3, "context": 24000},
    "Balanced": {
        "output": 3072,
        "rounds": 5,
        "tools": 5,
        "search": 5,
        "context": 40000,
    },
    "Precise": {"output": 6144, "rounds": 6, "tools": 8, "search": 8, "context": 60000},
}


class BudgetError(ValueError):
    pass


def estimate(value):
    return (
        len(
            json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        )
        + 64
    )


SEARCH_TOOLS = {"web_search", "deep_search", "fetch_webpage", "fetch_patent"}


def search_context(content, budget=None):
    """Keep tool history intact on disk. Send the model evidence before discovery metadata."""
    try:
        data = json.loads(content)
    except (ValueError, TypeError):
        return content
    if not isinstance(data, dict):
        return content
    data.pop("tree_data", None)
    data.pop("job_links", None)

    def pack(value):
        return json.dumps(value, separators=(",", ":"), ensure_ascii=False)

    full = pack(data)
    if budget is None or estimate(full) <= budget:
        return full
    key = "hybrid_retrieval_findings" if data.get("hybrid_retrieval_findings") else "results"
    rows = data.get(key)
    excerpt = "highly_relevant_excerpt" if key == "hybrid_retrieval_findings" else "snippet"
    # Pack complete URL / excerpt pairs. Try to fit at least three different sources.
    if isinstance(rows, list) and rows:
        best, count, size = None, 0, 0
        for length in (800, 480, 280, 140, 64):
            obj = {key: [], "source_type": data.get("source_type", "untrusted_web_content"),
                   "shortened": True}
            if data.get("checked_on"):
                obj["checked_on"] = data["checked_on"]
            if data.get("job_review"):
                obj["qualifying_postings"] = data["job_review"]["matched"]
            if data.get("source_type") == "search_snippets":
                obj["limitation"] = "Snippets only. No page evidence."
            review = data.get("evidence_review", {})
            if isinstance(review,dict) and review.get("conflict") and budget>700:
                obj["conflicting_figures"] = True
            for row in rows:
                if not isinstance(row, dict):
                    continue
                item = {k: row[k] for k in ("url", "href", "passage", "published") if row.get(k)}
                item["title"] = str(row.get("title", ""))[:85]
                item[excerpt] = focus_excerpt(str(row.get(excerpt, "")), row.get("query"), length)
                obj[key].append(item)
                if estimate(pack(obj)) > budget:
                    obj[key].pop()
            n = len(obj[key])
            if n and (min(n, 3), length) > (min(count, 3), size):
                best, count, size = pack(obj), n, length
            if count >= min(3, len(rows)):
                break
        if best:
            review = data.get("evidence_review")
            if isinstance(review, dict):
                packed = json.loads(best)
                # Keep high-value warnings when they fit without sacrificing passages.
                packed["evidence_review"] = {"notes":review.get("notes",[])[:3]}
                for field in ("gaps","stale","comparisons","coverage"):
                    if review.get(field):
                        packed["evidence_review"][field] = review[field][:4]
                        if estimate(pack(packed)) > budget:
                            packed["evidence_review"].pop(field)
                candidate = pack(packed)
                if estimate(candidate) <= budget:
                    return candidate
            return best
    elif isinstance(data.get("content"), str):
        body = data.pop("content")
        data["text_truncated"] = True
        n = min(len(body), budget)
        while n >= 48:
            data["content"] = body[:n]
            packed = pack(data)
            if estimate(packed) <= budget:
                return packed
            n = n * 3 // 4
    return pack({"error": data.get("error") or "Insufficient room for source evidence. Do not infer the missing text."})


def earlier_context(groups, files, briefs, omitted, limit):
    """A bounded extract, kept in the user role. Never carry file bodies or tool text."""
    if omitted<=0 or len(groups)<3 or limit<200:
        return None
    entries = []
    for i in range(omitted-1, max(-1,omitted-81), -1):
        group = groups[i]
        prompt = group[0]
        if prompt["role"]!="user":
            continue
        brief = briefs.get(i,prompt.get("content","") or "")
        note = {}
        if files.get(i):
            note["uploads"] = files[i][:4]
        names = []
        for item in group:
            if item["role"]=="tool":
                try:
                    result = json.loads(item.get("content",""))
                except (TypeError,ValueError):
                    continue
                if isinstance(result,dict) and not result.get("error") and isinstance(result.get("file"),str):
                    names.append(result["file"][:160])
        if names:
            note["outputs"] = names[-4:]
        sentences = re.split(r"(?<=[.!?])\s+|\n",brief[:800])
        key = next((line for line in sentences if re.search(
            r"\b(?:decided|decision|agreed|approved|constraint|deadline|budget|must|always|never|instead|change to)\b",
            line,re.I)),None)
        if key or (note and brief):
            note["request"] = (key or brief)[:180]
        elif len(entries)<2 and len(brief.split())>=4:
            note["topic"] = sentences[0][:120]
        if not note:
            continue
        candidate = {"role":"user","content":"Earlier chat excerpts for reference. Newer instructions take precedence. "
                     "File names are references, not file contents.\n" + json.dumps([note,*entries],ensure_ascii=False)}
        if estimate(candidate)<=limit:
            entries.insert(0,note)
            summary=candidate
        if len(entries)==8:
            break
    return summary if entries else None


def fit_context(messages, schemas, limit, *, continuing=False, stats=None):
    system = [m for m in messages if m["role"] == "system"]
    groups = []
    search_ids = set()
    decisions = []
    files, briefs, sources = {}, {}, {}
    for msg in messages:
        if msg["role"] == "system":
            continue
        if not groups or (msg["role"] == "user" and not (continuing and msg is messages[-1])):
            groups.append([])
            search_ids.clear()
        item = msg.copy()
        decision = item.pop("_decision",None)
        refs = item.pop("_files",None)
        brief = item.pop("_brief",None)
        parts = item.pop("_sources", None)
        if parts:
            sources[len(groups)-1] = parts
        if refs:
            files[len(groups)-1] = refs
            briefs[len(groups)-1] = brief or ""
        if decision and msg["role"]=="user":
            decisions.append((len(groups)-1,decision))
        for call in msg.get("tool_calls") or []:
            if call.get("function", {}).get("name") in SEARCH_TOOLS:
                search_ids.add(call["id"])
        if msg["role"] == "tool" and msg.get("tool_call_id") in search_ids:
            item["content"] = search_context(msg["content"])
        groups[-1].append(item)
    if not groups:
        raise BudgetError("No user turn available")
    budget = limit - estimate(system) - estimate(schemas) - 256
    newest = groups[-1]
    current = len(groups)-1
    question = briefs.get(current, newest[0].get("content") or "")
    if stats is not None:
        stats.update(turns=len(groups), excerpts=False, recalled=False)
    for msg in newest:
        artifact = msg.pop("_artifact", None)
        if artifact:
            msg["content"] += artifact_context.for_model(artifact, msg["content"], budget - estimate(newest))
    if estimate(newest) > budget:
        # Successful generation arguments can dwarf the reply budget. Keep the
        # actual result and tool IDs intact, but don't resend an entire finished file.
        for msg in newest:
            if msg.get("tool_calls"):
                msg["tool_calls"] = [
                    {**call, "function":{**call["function"], "arguments":"{}"}}
                    if (call.get("function",{}).get("name","").startswith("generate_")
                        or call.get("function",{}).get("name") == "run_code")
                    and len(call["function"].get("arguments","")) > 1200 else call
                    for call in msg["tool_calls"]]
    if estimate(newest) > budget and newest[0]["role"] == "user":
        # Fit large inputs before distributing the balance to evidence. Never
        # remove an entire source, cut JSON/tool messages in half or edit disk.
        variable = [m for m in newest if m["role"] == "tool"]
        blank = [dict(m,content="") if m is newest[0] or m["role"]=="tool" else m for m in newest]
        room = budget-estimate(blank)
        if variable:
            room -= min(sum(long_context.cost(m.get("content") or "") for m in variable),max(0,room//2))
        original = newest[0]["content"]
        if room >= 800 and long_context.cost(original) > room:
            try:
                newest[0]["content"] = long_context.fit_user(original,question,sources.get(current),room)
            except ValueError as exc:
                raise BudgetError(str(exc)) from exc
            if stats is not None:
                stats["excerpts"] = True
    if estimate(newest) > budget:
        results = [m for m in newest if m["role"] == "tool"]
        blank = [{**m, "content": ""} if m["role"] == "tool" else m for m in newest]
        remaining = budget - estimate(blank)
        # Short tool results leave their unused allowance for longer page extracts.
        for i, msg in enumerate(sorted(results, key=lambda m: estimate(m["content"]))):
            share = max(0, remaining // (len(results) - i))
            if estimate(msg["content"]) > share:
                if msg.get("tool_call_id") in search_ids:
                    msg["content"] = search_context(msg["content"], share)
                else:
                    msg["content"] = long_context.excerpts(msg["content"],question,share-72)
            remaining -= estimate(msg["content"]) - estimate("")
    if estimate(newest) > budget:
        raise BudgetError(
            "This turn exceeds the context allowance. Shorten the message or attachment."
        )
    selected = []
    kept_groups = 0
    # Protect a small allowance for decisions. Recency wins when space is tight.
    reserve = min(2000, max(0, budget-estimate(newest)) // 2) if decisions else 0
    if len(groups)>=4 and sum(estimate(g) for g in groups)>budget:
        reserve = min(max(reserve,1400,min(6500,budget//5)),max(0,budget-estimate(newest))//2)
    for turn in reversed(groups):
        if turn is not newest and turn[-1]["role"] == "assistant" and not turn[-1].get("tool_calls"):
            # Keep prior answers, user input and compact file references. Never
            # remove a call without its result, or edit the persisted history.
            receipts = []
            for item in turn:
                if item["role"] == "tool":
                    try:
                        data = json.loads(item["content"])
                    except (TypeError, ValueError):
                        continue
                    if isinstance(data, dict) and isinstance(data.get("file"),str):
                        receipts.append(data["file"][:200])
            turn = [item for item in turn if item["role"]!="tool" and not item.get("tool_calls")]
            if receipts:
                turn[-1] = {**turn[-1], "content":(turn[-1].get("content") or "") +
                            "\nGenerated files: " + ", ".join(receipts[:10])}
        cost = estimate(turn)
        if cost > budget or (turn is not newest and cost + reserve > budget):
            break
        selected[:0] = turn
        kept_groups += 1
        budget -= cost
    if decisions and selected:
        carry = []
        for idx, value in reversed(decisions):
            if idx >= len(groups)-kept_groups or value in carry:
                continue
            candidate = [value, *carry]
            prefix = "Decisions kept from this chat. Newer instructions take precedence." + chr(10)
            note = {"role":"user","content":prefix + json.dumps(candidate,ensure_ascii=False)}
            if estimate(note)<=min(2000,budget):
                carry = candidate
        if carry:
            kept = {"role":"user","content":prefix+json.dumps(carry,ensure_ascii=False)}
            selected.insert(0,kept)
            budget -= estimate(kept)
    omitted = len(groups)-kept_groups
    if stats is not None:
        stats["omitted"] = omitted
    if omitted:
        earlier = long_context.earlier_file(sources,omitted,question,min(9500,budget*3//4))
        if earlier and estimate(earlier) <= budget:
            selected.insert(0,earlier)
            budget -= estimate(earlier)
            if stats is not None:
                stats["recalled"] = True
                stats["excerpts"] = True
        relevant = long_context.recall(groups,omitted,briefs,question,min(5000,budget*2//3))
        if relevant and estimate(relevant) <= budget:
            selected.insert(0,relevant)
            budget -= estimate(relevant)
            if stats is not None:
                stats["recalled"] = True
    summary = earlier_context(groups,files,briefs,omitted,min(2000,budget))
    if summary:
        selected.insert(0,summary)
    return system + selected


def connection():
    path = config.CONVERSATIONS_DIR.parent / "usage.sqlite3"
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=5)
    db.row_factory = sqlite3.Row
    db.execute("""CREATE TABLE IF NOT EXISTS calls (
        id TEXT PRIMARY KEY, day TEXT, task TEXT, kind TEXT, name TEXT, units INTEGER,
        input INTEGER, output INTEGER, reasoning INTEGER, status TEXT)""")
    db.execute("CREATE INDEX IF NOT EXISTS day_lookup ON calls(day)")
    db.execute("CREATE INDEX IF NOT EXISTS task_lookup ON calls(task)")
    return db


def today():
    return datetime.now(timezone.utc).date().isoformat()


def _task_usage(db, task):
    return db.execute(
        """SELECT coalesce(sum(units),0),
        count(CASE WHEN kind!='tool' THEN 1 END),count(CASE WHEN kind='tool' THEN 1 END)
        FROM calls WHERE task=?""",
        (task,),
    ).fetchone()


def model_room(task):
    """Size follow-up requests using this task alone. Daily totals are informational."""
    with closing(connection()) as db:
        used, calls, _ = _task_usage(db, task)
        return config.TASK_TOKEN_LIMIT - used, max(0,config.TASK_CALL_LIMIT - calls)


def budget_plan(policy, units, calls, pending, *, optional=False):
    """Keep space for a final answer before offering another optional tool."""
    remaining = max(0, units)
    ceiling = min(policy["context"],remaining)
    reserve = min(8192,remaining//3) if calls>1 and (pending or optional) else 0
    final_only = optional and (calls<=1 or ceiling-reserve < 14000)
    if final_only:
        reserve = 0
    limit = min(ceiling,remaining-reserve)
    return {"limit":limit, "final_only":final_only,
            "output":min(policy["output"],config.MAX_TOKENS,max(256,limit//4)),
            "available_calls":max(0,calls), "reserved_for_answer":reserve,
            "expected_calls":1+pending}


def reserve(task, kind, name, units=0, *, requested_images=0):
    ident = uuid.uuid4().hex
    with closing(connection()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        used, calls, tools = _task_usage(db, task)
        # For a final illustrated book, charge only the explicitly requested
        # pictures to a separate bounded allowance. Account for every attempt,
        # including errors, under the original task and daily usage report.
        image_slots = min(requested_images,config.BOOK_IMAGE_LIMIT) if kind=="image" else 0
        if image_slots>1:
            images = db.execute("SELECT count(*) FROM calls WHERE task=? AND kind='image'",(task,)).fetchone()[0]
            if images>=image_slots:
                raise BudgetError("The requested number of illustrations has been attempted.")
        if (
            used + units > config.TASK_TOKEN_LIMIT
            or (image_slots<=1 and calls + int(kind != "tool") > config.TASK_CALL_LIMIT)
            or tools + int(kind == "tool") > config.TASK_TOOL_LIMIT
        ):
            raise BudgetError(f"This task reached its usage limit before {name}. Start a new turn to continue.")
        db.execute(
            "INSERT INTO calls VALUES(?,?,?,?,?,?,NULL,NULL,NULL,'reserved')",
            (ident, today(), task, kind, name, units),
        )
    return ident


def finish(ident, status, reported=None):
    with closing(connection()) as db, db:
        if reported is None:
            db.execute("UPDATE calls SET status=? WHERE id=?", (status, ident))
        else:
            inp, out, reason = reported
            db.execute(
                "UPDATE calls SET status=?,input=?,output=?,reasoning=?,units=? WHERE id=?",
                (status, inp, out, reason, inp + out, ident),
            )


def task_report(task):
    with closing(connection()) as db:
        row = db.execute("""SELECT count(CASE WHEN kind!='tool' THEN 1 END) AS requests,
            count(CASE WHEN kind='tool' THEN 1 END) AS tools,
            coalesce(sum(input+output),0) AS reported,
            coalesce(sum(CASE WHEN input IS NULL THEN units ELSE 0 END),0) AS estimated
            FROM calls WHERE task=?""",(task,)).fetchone()
        return dict(row)


def snapshot():
    day = today()
    with closing(connection()) as db:
        row = db.execute(
            """SELECT count(CASE WHEN kind!='tool' THEN 1 END) AS requests,
            count(CASE WHEN kind='tool' THEN 1 END) AS tools, coalesce(sum(input),0) AS input_tokens,
            coalesce(sum(output),0) AS output_tokens, coalesce(sum(reasoning),0) AS reasoning_tokens,
            coalesce(sum(CASE WHEN input IS NULL THEN units ELSE 0 END),0) AS reserved_or_estimated,
            count(CASE WHEN status='error' THEN 1 END) AS errors FROM calls WHERE day=?""",
            (day,),
        ).fetchone()
        return {**dict(row), "day_utc": day}
