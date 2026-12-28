"""Single-process conversation storage. Mutations execute without an await."""

import json
import os
import tempfile
import uuid
from collections import OrderedDict
from copy import deepcopy
from functools import lru_cache
from pathlib import Path

import config
from file_store import conversation_path

conversations = OrderedDict()
active = {}
CACHE_LIMIT = 24


def _remember(conv_id, messages):
    conversations[conv_id] = messages
    conversations.move_to_end(conv_id)
    while len(conversations) > CACHE_LIMIT:
        oldest = next((key for key in conversations if key not in active and key != conv_id), None)
        if oldest is None:
            break
        del conversations[oldest]


@lru_cache(maxsize=1024)
def _title(path, revision):
    # Cache just the title, never the attachment data or tool responses.
    with path.open(encoding="utf-8") as stream:
        data = json.load(stream)
    if data and data[0].get("type") == "title":
        return data[0].get("content", "New Chat")
    for msg in data:
        if msg.get("role") == "user":
            return msg.get("content", "")[:30] + "..."
    return "New Chat"


def summaries():
    rows = []
    directory = Path(config.CONVERSATIONS_DIR)
    if not directory.exists():
        return rows
    for file in directory.glob("*.json"):
        try:
            path = conversation_path(file.stem)
            stat = path.stat()
            revision = (stat.st_mtime_ns, stat.st_size, stat.st_ino, stat.st_ctime_ns)
            rows.append({"id":file.stem, "title":_title(path, revision), "updated_at":stat.st_mtime})
        except (OSError, ValueError, AttributeError, TypeError, KeyError, RecursionError):
            continue
    return sorted(rows, key=lambda row:row["updated_at"], reverse=True)


def search_messages(query, ids):
    """Search visible messages only. Never index tool payloads or files."""
    needle = query.strip().lower()
    if len(needle)<2:
        return []
    hits=[]
    for key in dict.fromkeys(ids):
        try:
            path=conversation_path(key)
            with path.open(encoding="utf-8") as stream:
                records=json.load(stream)
            if not isinstance(records,list):
                continue
            for i in range(len(records)-1,-1,-1):
                row=records[i]
                if (not isinstance(row,dict) or row.get("role") not in ("assistant","user")
                        or row.get("tool_calls") or not isinstance(row.get("content"),str)):
                    continue
                value=row["content"]
                at=value.lower().find(needle)
                if at>=0:
                    excerpt=value[max(0,at-36):at+len(needle)+56]
                    hits.append({"id":key,"index":i,"excerpt":" ".join(excerpt.split())})
                    break
        except (OSError,ValueError,RecursionError):
            continue
    return hits


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf-8", dir=path.parent, delete=False
    ) as f:
        tmp = Path(f.name)
        try:
            json.dump(value, f, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        except BaseException:
            f.close()
            tmp.unlink(missing_ok=True)
            raise
    try:
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def save(conv_id, messages):
    for msg in messages:
        if "id" not in msg:
            msg["id"] = uuid.uuid4().hex
    write_json(conversation_path(conv_id), messages)
    _remember(conv_id, messages)


def checkpoint(conv_id, messages, prompt, activity):
    """Save a consistent prefix while leaving any outstanding parallel calls live."""
    snapshot = list(messages)
    index = next(i for i, m in enumerate(snapshot) if m is prompt)
    snapshot[index] = {**prompt, "activity": deepcopy(activity).finish("stopped")}
    call = next(i for i in range(len(messages)-1, index, -1) if messages[i].get("tool_calls"))
    completed = {m["tool_call_id"] for m in messages[call+1:]}
    snapshot[call] = {**messages[call], "tool_calls":[
        t for t in messages[call]["tool_calls"] if t["id"] in completed]}
    for item in messages[index:]:
        if "id" not in item:
            item["id"] = uuid.uuid4().hex
    snapshot[call]["id"] = messages[call]["id"]
    write_json(conversation_path(conv_id), snapshot)


def recoverable(messages):
    if not messages or messages[-1]["role"] not in ("user", "tool"):
        return False
    prompt = next((m for m in reversed(messages) if m["role"]=="user"), {})
    return bool(prompt.get("pending"))


def commit_replacement(conv_id, draft):
    """Publish a completed edit, retaining any rename made during generation."""
    current = load(conv_id)
    if current and current[0].get("type") == "title":
        if draft[0].get("type") == "title":
            draft[0] = current[0]
        else:
            draft.insert(0, current[0])
    save(conv_id, draft)


def load(conv_id):
    path = conversation_path(conv_id)
    if conv_id not in conversations:
        data = (
            json.loads(path.read_text("utf-8"))
            if path.exists()
            else [{"role": "system", "content": config.SYSTEM_PROMPT}]
        )
        if not isinstance(data, list) or any(
            not isinstance(m, dict) or "role" not in m for m in data
        ):
            raise ValueError("Unreadable conversation")
        if path.exists() and any(not m.get("id") for m in data):
            save(conv_id, data)
        _remember(conv_id, data)
    else:
        conversations.move_to_end(conv_id)
    return conversations[conv_id]


def has_research(messages, *, pages_only=False, jobs_only=False):
    """Check only the last turn, matching evidence to an actual search call."""
    start = next((i for i in range(len(messages)-1, -1, -1) if messages[i]["role"] == "user"), None)
    if start is None:
        return False
    searches = set()
    for msg in messages[start+1:]:
        for call in msg.get("tool_calls") or []:
            if call.get("id") and call.get("function", {}).get("name") in {"deep_search", "web_search", "fetch_webpage", "fetch_patent"}:
                searches.add(call["id"])
        if msg["role"] != "tool" or msg.get("tool_call_id") not in searches:
            continue
        try:
            result = json.loads(msg["content"])
        except (KeyError, ValueError, TypeError):
            continue
        if not isinstance(result,dict) or result.get("error"):
            continue
        if jobs_only and not result.get("job_review"):
            continue
        if pages_only:
            if result.get("source_type") == "untrusted_web_content" and (
                    result.get("content") or result.get("hybrid_retrieval_findings")):
                return True
            continue
        if result.get("source_type") in ("search_snippets", "untrusted_web_content") and (
                result.get("hybrid_retrieval_findings") or result.get("results") or result.get("content")):
            return True
    return False


def prepare(
    conv_id,
    action,
    content,
    message_id=None,
    index=None,
    *,
    run_id=None,
    attachments=None,
    artifact=None,
    clarification_id=None,
):
    """Persist new prompts immediately, but stage replacements off the live history."""
    messages = load(conv_id)
    if run_id and any(run_id in m.get("run_ids", []) for m in messages):
        raise ValueError("This run was already accepted")
    if action == "message":
        if clarification_id and (not isinstance(clarification_id,str) or not messages or
                messages[-1].get("id") != clarification_id or not messages[-1].get("clarification")):
            raise ValueError("This question has already been answered. Reload the chat.")
        messages.append({"role": "user", "content": content})
        if clarification_id:
            messages[-1]["clarification_id"] = clarification_id
        if artifact:
            messages[-1]["artifact"] = artifact
        if run_id:
            messages[-1]["pending"] = True
    elif action == "resume_work":
        if not message_id or not recoverable(messages) or messages[-1].get("id") != message_id:
            raise ValueError("This task is no longer pending. Reload the conversation.")
    elif action == "finish_research":
        if (not message_id or not messages or messages[-1]["role"] != "tool"
                or messages[-1].get("id") != message_id or not has_research(messages)):
            raise ValueError("No unfinished research is available for this turn. Reload the conversation.")
        messages = deepcopy(messages)
    elif action == "continue_reply":
        last = messages[-1] if messages else {}
        if (not message_id or message_id != last.get("id") or last.get("role") != "assistant"
                or not last.get("interrupted") or not last.get("content") or last.get("tool_calls")):
            raise ValueError("Only the latest interrupted reply can be continued.")
        messages = deepcopy(messages)
    else:
        if message_id:
            index = next(
                (i for i, m in enumerate(messages) if m.get("id") == message_id), -1
            )
        elif action == "regenerate" and index is None:
            index = len(messages) - 1
        if type(index) is not int or not 0 <= index < len(messages):
            raise ValueError("Message no longer exists. Reload this conversation.")
        if action == "edit_message" and messages[index]["role"] != "user":
            raise ValueError("Only a user message can be edited")
        while index >= 0 and messages[index]["role"] != "user":
            index -= 1
        if index < 0:
            raise ValueError("No user message to regenerate")
        messages = deepcopy(messages[: index + 1])
        messages[index].pop("_writing",None)
        messages[index].pop("interruption",None)
        if action == "edit_message" and content is not None:
            messages[index]["content"] = content
            messages[index].pop("keep", None)
    if run_id:
        messages[-1].setdefault("run_ids", []).append(run_id)
    if attachments:
        messages[-1]["attachments"] = attachments
    if action not in ("message", "resume_work"):
        return messages
    try:
        save(conv_id, messages)
    except OSError:
        conversations.pop(conv_id, None)
        raise
    return messages


def branch(conv_id, message_id):
    original = load(conv_id)
    index = next((i for i,m in enumerate(original) if m.get("id")==message_id),-1)
    if (index < 0 or original[index]["role"] != "assistant"
            or original[index].get("tool_calls") or original[index].get("interrupted")):
        raise ValueError("Choose a finished answer to branch from.")
    messages = deepcopy(original[:index+1])
    if messages[0].get("type")=="title":
        label = messages.pop(0)["content"]
    else:
        label = next((m["content"] for m in messages if m["role"]=="user"),"New chat")
    for m in messages:
        m.pop("id",None)
        m.pop("run_ids",None)
    messages.insert(0,{"type":"title","role":"system","content":"Branch · "+" ".join(label.split())[:75]})
    new_id = uuid.uuid4().hex
    save(new_id,messages)
    return new_id


def for_model(messages):
    result = [{"role": "system", "content": config.SYSTEM_PROMPT}]
    last = next((m for m in reversed(messages) if m["role"] == "user"), None)
    abandoned = False
    for m in messages:
        if m["role"] == "user":
            abandoned = m is not last and m.get("pending", False)
        if m["role"] == "system" or abandoned:
            continue
        item = {
            k: v
            for k, v in m.items()
            if k in {"role", "content", "tool_calls", "tool_call_id", "name"}
        }
        if m["role"]=="user" and m.get("keep"):
            item["_decision"] = m["content"][:500]
        if m.get("attachments"):
            item["_files"] = [a["stored_filename"][:160] for a in m["attachments"][:12]]
            item["_brief"] = m["content"]
            item["_sources"] = [(a["name"], a["stored_filename"], a["content"]) for a in m["attachments"]]
            item["content"] += "\n\n" + "\n\n".join(
                f"Attachment {a['name']} ({a['stored_filename']}):\n{a['content']}"
                for a in m["attachments"]
            )
        result.append(item)
    return result


def repair_tools(messages):
    """Keep completed results and close unfinished calls after cancellation."""
    for i, msg in enumerate(messages):
        if not msg.get("tool_calls"):
            continue
        end = i + 1
        while end < len(messages) and messages[end]["role"] == "tool":
            end += 1
        done = {m.get("tool_call_id") for m in messages[i + 1 : end]}
        for call in msg["tool_calls"]:
            if call["id"] not in done:
                messages.insert(
                    end,
                    {
                        "role": "tool",
                        "tool_call_id": call["id"],
                        "content": '{"error":"Run interrupted"}',
                    },
                )
                end += 1
