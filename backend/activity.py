"""Small, display-only summaries of observed tool events. No prompts, code or raw results."""
import re
from time import monotonic
from urllib.parse import urlsplit

import config


ACTIONS = {
    "calculate_schedule": ("Checking dependencies and times", "Calculated schedule"),
    "web_search": ("Searching the web", "Searched the web"),
    "deep_search": ("Researching sources", "Researched sources"),
    "fetch_webpage": ("Reading page", "Read page"),
    "fetch_patent": ("Looking up patent", "Retrieved patent"),
    "read_file": ("Reading file", "Read file"),
    "run_code": ("Running code", "Ran code"),
    "generate_pdf": ("Creating PDF", "Created PDF"),
    "generate_doc": ("Creating document", "Created document"),
    "generate_excel": ("Building spreadsheet", "Created spreadsheet"),
    "generate_ppt": ("Building presentation", "Created presentation"),
    "generate_app": ("Building app", "Built app"),
    "generate_image": ("Generating image", "Generated image"),
}


def display(value):
    if not isinstance(value, str):
        return ""
    for secret in (config.NEMOTRON_API_KEY, config.LENS_API_TOKEN,
                   config.CLOUDFLARE_IMAGE_TOKEN, config.CLOUDFLARE_ACCOUNT_ID):
        if secret:
            value = value.replace(secret, "[redacted]")
    value = re.sub(r"(?i)\b(?:nvapi-|sk-|ghp_|cfut_|cfat_|bearer\s+)[\w.-]+", "[redacted]", value)
    value = re.sub(r"(?i)\b(?:password|secret|token|api[_-]?key|authorization)\s*[:=]\s*\S+",
                   "[redacted]", value)
    value = re.sub(r"https?://\S+", lambda match: hostname(match[0]), value)
    return " ".join(value.split())[:160]


def hostname(value):
    try:
        return (urlsplit(value).hostname or "web page")[:100]
    except (ValueError, TypeError, AttributeError):
        return "web page"


def filename(value):
    if not isinstance(value, str):
        return ""
    name = re.split(r"[/\\]", value)[-1]
    return display(re.sub(r"^(?:[a-f0-9]{12}|[a-f0-9]{32})_", "", name))


def queries(args):
    values = args.get("queries", args.get("query", []))
    if isinstance(values, str):
        values = [values]
    if not isinstance(values, list):
        return []
    return list(dict.fromkeys(q.strip()[:500] for q in values if isinstance(q, str) and q.strip()))[:6]


def results_label(n):
    return f"{n} result" if n == 1 else f"{n} results"


def describe(name, args):
    if name == "read_file":
        return filename(args.get("filepath"))
    if name == "fetch_webpage":
        return display(hostname(args.get("url")))
    if name == "fetch_patent":
        return display(args.get("patent_number"))
    if name == "run_code":
        language = display(args.get("language", "python"))
        return {"python": "Python", "js": "JavaScript", "node": "JavaScript",
                "javascript": "JavaScript", "sh": "Shell", "bash": "Bash"}.get(language, "")
    return ""


class Activity:
    """Tools execute sequentially. A deep search can update several queries concurrently."""
    def __init__(self):
        self.started = monotonic()
        self.steps = []
        self.status = "running"
        self.elapsed_ms = 0
        self.pdf_request_ms = None
        self.pdf_style = None
        self.requested = {}

    def elapsed(self):
        return round((monotonic() - self.started) * 1000)

    def prepare(self, name):
        if (self.steps and self.steps[-1].get("pending") and self.steps[-1]["status"] == "running"
                and self.steps[-1]["tool"] == name):
            return
        # The provider is still streaming arguments. This isn't an execution
        # until the adapter finishes assembling the call and checks the budget.
        self.start(name, {}, preparing=True)
        step = self.steps[-1]
        step["pending"] = True
        if not name.startswith("generate_"):
            step["subject"] = ""
        target = {
            "web_search": "web search", "deep_search": "research queries",
            "fetch_webpage": "to read page", "fetch_patent": "patent lookup",
            "read_file": "to read file", "run_code": "code", "generate_pdf": "PDF",
            "generate_app": "app files", "generate_doc": "document",
            "generate_ppt": "slides", "generate_excel": "spreadsheet",
            "generate_image": "image request",
        }.get(name, "tool")
        step["label"] = "Preparing " + target

    def start(self, name, args, *, preparing=False):
        prepared = None
        if self.steps and self.steps[-1].get("pending") and self.steps[-1]["status"] == "running":
            prepared = self.steps.pop()
        name = name if name in ACTIONS else "tool"
        step = {"tool": name, "status": "running", "start_ms": self.elapsed(),
                "label": ACTIONS.get(name, ("Running tool",))[0],
                "subject": describe(name, args), "details": []}
        if self.steps and self.steps[-1]["tool"] == name and self.steps[-1]["status"] == "failed":
            step["retry"] = True
        if name in ("deep_search", "web_search"):
            step["queries"] = [{"text": display(q)} for q in queries(args)]
        if name.startswith("generate_"):
            began, theme = self.requested.pop(name, (None, None))
            if name == "generate_pdf":
                began, theme = self.pdf_request_ms, self.pdf_style
            if theme:
                step["subject"] = display(theme) + " style"
            elif prepared and prepared["tool"] == name:
                step["subject"] = prepared["subject"]
            if name != "generate_pdf" and prepared and prepared["tool"] == name and prepared.get("draft"):
                step["draft"] = prepared["draft"]
            if prepared and prepared["tool"] == name and prepared.get("details"):
                step["details"].extend(prepared["details"])
            if prepared and prepared["tool"] == name and prepared.get("stage") and not prepared.get("draft"):
                step["details"].append(prepared["stage"])
            if began is None and prepared and prepared["tool"] == name:
                began = prepared["start_ms"]
            if began is not None:
                duration = step["start_ms"] - began
                step["start_ms"] = began
                if not preparing and duration >= 100:
                    step["details"].append(f"Preparation · {duration / 1000:.1f}s")
        self.pdf_request_ms = None
        self.steps.append(step)

    def progress(self, event):
        if not self.steps:
            return
        step = self.steps[-1]
        if event.get("type") in {"pdf_progress", "generation_progress"}:
            if step["tool"] == "generate_pdf" and not event.get("detail") and "draft" not in event:
                step.pop("draft", None)
            if event.get("detail"):
                step["draft"] = [display(event["detail"])]
                if (event["stage"].startswith(("Saved ","Resuming at ","Retrying the unfinished"))
                        and event["stage"] != step.get("stage")):
                    step["details"].append(display(event["stage"]) + " · " + display(event["detail"]))
                    step.pop("draft", None)
            elif "draft" in event:
                step["draft"] = event["draft"]
            elif (step.get("stage") and event["stage"] != step["stage"]
                  and not any(d.startswith(step["stage"] + " · ") for d in step["details"])):
                step["details"].append(step["stage"])
            if "draft" not in event:
                step["stage"] = event["stage"]
            step["label"] = event["stage"]
            if event.get("style"):
                step["style"] = event["style"]
                step["subject"] = event["style"].title() + " style"
            return
        if step["tool"] in {"web_search", "deep_search"}:
            if event.get("stage"):
                step["label"] = display(event["stage"])
            if event.get("domain"):
                step["subject"] = display(event["domain"])
        if "query_index" in event:
            index = event["query_index"]
            if 0 <= index < len(step.get("queries", [])):
                step["queries"][index]["result"] = (
                    display(event.get("query_status")) or
                    ("Failed" if event.get("failed") else results_label(event["count"]))
                )
        if "selected" in event:
            step["sources"] = (f"Read {event['read']} of {event['selected']} sources"
                               if event.get("ranking") else
                               f"Reading {event['selected']} selected sources · {event['read']} read")
            if event.get("ranking"):
                step["label"] = display(event.get("stage")) or "Ranking passages"
                step["subject"] = ""

    def result(self, event):
        result = event["result"]
        step = self.steps[-1]
        name = step["tool"]
        step.pop("draft", None)
        stage = step.pop("stage", None)
        if stage and not result.get("error"):
            step["details"].append(stage)
        step["duration_ms"] = self.elapsed() - step["start_ms"]
        failed = bool(result.get("error") or result.get("exit_code"))
        step["status"] = "failed" if failed else "done"
        verb = ACTIONS.get(name, ("Running tool", "Used tool"))[1]
        if event.get("cached"):
            step["label"] = "Reused previous result"
            step["cached"] = True
        elif failed:
            step["label"] = ACTIONS.get(name, ("Tool",))[0] + " failed"
            if event.get("blocked"):
                step["label"] = "Skipped · tool limit reached"
            elif "timed out" in str(result.get("error")).lower() or "deadline" in str(result.get("error")).lower():
                step["details"].append("Time limit reached")
        else:
            step["label"] = verb

        if name == "web_search" and step["queries"] and isinstance(result.get("results"), list):
            step["queries"][0]["result"] = results_label(len(result["results"]))
        if name in {"web_search", "deep_search"} and "tree_data" in result:
            step["subject"] = ""
            if result.get("source_type") == "search_snippets" and not event.get("cached"):
                step["label"] = "Found search snippets only"
            for attempt in result.get("follow_ups", []):
                step["details"].append("Checked " + display(attempt["reason"]) + " · " + results_label(attempt["selected"]))
            review = result.get("evidence_review")
            if review:
                step["details"].append(f"Compared {review['sites']} sites · {review['dated']} dated sources")
            jobs = result.get("job_review")
            if jobs:
                step["details"].append(f"{jobs['matched']} matching postings · {sum(jobs['excluded'].values())} excluded")
                step["details"].extend(f"{n} {reason}" for reason,n in jobs["excluded"].items() if n)
            for row, group in zip(step["queries"], result.get("tree_data", [])):
                row.setdefault("result", results_label(len(group.get("results", []))))
            if "sources_read" in result and "sources_selected" in result:
                step["sources"] = f"Read {result['sources_read']} of {result['sources_selected']} sources"
        if name == "run_code" and type(result.get("exit_code")) is int:
            step["details"].append(f"Exit code {result['exit_code']}")
        if not failed:
            if result.get("illustration"):
                step["details"].append("Embedded illustration · " + display(result["illustration"]))
            elif result.get("illustration_warning"):
                step["details"].append(display(result["illustration_warning"]))
            if name == "generate_image" and result.get("model") and result.get("width") and result.get("height"):
                info = f"{display(result['model'])} · {result['width']} × {result['height']}"
                if "neurons" in result:
                    info += f" · {result['neurons']:,.2f} neurons"
                step["details"].append(info)
            names = [result.get("file"), result.get("preview_file"), *result.get("files", [])]
            step["details"].extend(filename(n) for n in names[:10] if n)
            if name == "generate_pdf" and result.get("pages"):
                count = result["pages"]
                step["details"].append(f"Checked {count} " + ("page" if count == 1 else "pages"))
            if name in {"generate_doc", "generate_excel", "generate_ppt"} and result.get("file"):
                step["details"].append("Checked Office archive")
                if result.get("count"):
                    step["details"].append(display(result["message"]))
            for item in result.get("source_lines", [])[:16]:
                step["details"].append(f"{filename(item['path'])}  +{item['lines']}")
            if len(result.get("source_lines", [])) > 16:
                step["details"].append(f"{len(result['source_lines']) - 16} more files")

    def finish(self, status):
        if self.status == "running":
            self.status = status
            self.elapsed_ms = self.elapsed()
            for step in self.steps:
                if step["status"] == "running":
                    step.pop("pending", None)
                    step.pop("draft", None)
                    step.pop("stage", None)
                    step["status"] = "stopped" if status == "stopped" else "failed"
                    step["duration_ms"] = self.elapsed_ms - step["start_ms"]
                    step["label"] += " · " + step["status"]
        return self.snapshot()

    def snapshot(self):
        return {"status": self.status, "steps": self.steps,
                "elapsed_ms": self.elapsed() if self.status == "running" else self.elapsed_ms}
