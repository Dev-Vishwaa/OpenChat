"""Calculate a one-day precedence schedule from extracted tasks. No calendar access."""
from collections import Counter
import re

CLOCK = re.compile(r"(?<![\d:])([01]?\d|2[0-3]):([0-5]\d)(?![:\d])")
DURATION = re.compile(r"\b(\d{1,4})[\s–‑-]*(minutes?|mins?|hours?|hrs?)\b", re.I)
NAME = "calculate_schedule"


def window(text):
    """Use only unambiguous same-day windows with a stated deadline and time anchor."""
    if not re.search(r"\b(critical path|spare minutes|latest (?:safe )?start|slack|earliest finish)\b",text,re.I):
        return None
    if re.search(r"\b(?:time zones?|overnight|tomorrow|days?|weekends?|json|csv|only answer)\b|\d\s*(?:am|pm)\b",text,re.I):
        return None
    clocks = list(CLOCK.finditer(text))
    if len(clocks)!=2 or len(DURATION.findall(text))<2:
        return None
    deadlines = [m for m in clocks if re.search(r"\b(?:by|deadline(?: is| at| of)?|due(?: at)?)\s*:?\s*$",
                                               text[:m.start()],re.I)]
    if len(deadlines)!=1:
        return None
    start = next(m for m in clocks if m!=deadlines[0])
    if not re.search(r"\b(?:at|from|start(?:s|ing)?|now|time is)\s*:?\s*$",text[:start.start()],re.I):
        return None
    begin,end = [int(m[1])*60+int(m[2]) for m in (start,deadlines[0])]
    return (begin,end) if begin<end else None


def clock(minutes):
    days,rest=divmod(minutes,1440)
    return f"{rest//60:02}:{rest%60:02}" + (f" ({days:+}d)" if days else "")


def delay_in(text):
    found=[]
    for m in DURATION.finditer(text):
        if (re.match(r"(?:\s+[\w-]+){0,3}\s+(?:delay|slip|overrun)\b",text[m.end():],re.I)
                or re.search(r"\b(?:delayed|slips?|overruns?)\s+(?:by\s+)?$",text[:m.start()],re.I)):
            found.append(int(m[1])*(60 if m[2].lower().startswith("h") else 1))
    return found[0] if len(found)==1 else 0


def completed_in(text):
    details=[]
    for sentence in re.split(r"[.;\n]",text):
        match=re.search(r"\b(?:is|are|has been|have been)\s+(?:already\s+)?(?:complete[d]?|done|approved|finished|cleared)\s*$",sentence,re.I)
        if match and len(sentence)<90 and not re.search(r"\b(?:when|if|until|after|once|not)\b",sentence,re.I):
            details.append(sentence.strip())
    return details


def schema(times,text):
    start,end=map(clock,times)
    delay=delay_in(text)
    return {"type":"function","function":{
        "name":NAME,
        "description":f"Compute the schedule from {start} to the {end} deadline. Extract only uncompleted tasks. "
            "List prerequisites before dependents. Include every required gate. Use each duration once. "
            "A delay scenario is separate from normal work. Do not compute start or end times yourself. "
            + (f"Include the {delay} minute delay and identify its affected task." if delay else ""),
        "parameters":{"type":"object","properties":{
            "tasks":{"type":"array","items":{"type":"object","properties":{
                "name":{"type":"string","description":"Short unique activity name"},
                "owner":{"type":"string","description":"Person or role, or Unassigned"},
                "minutes":{"type":"integer","description":"Normal duration excluding possible delays"},
                "after":{"type":"array","items":{"type":"string"},
                         "description":"Exact names of ALL prerequisite tasks. Empty for independent work."}},
                "required":["name","owner","minutes","after"]}},
            "completed":{"type":"string","description":"Exact brief quote for an explicitly completed prerequisite, else empty."},
            "delayed_task":{"type":"string","description":"Exact task name for the hypothetical delay, else empty."},
            "delay_minutes":{"type":"integer","description":"Hypothetical delay in minutes, else 0.",
                             **({"enum":[delay]} if delay else {})}},
            "required":["tasks","completed","delayed_task","delay_minutes"]}}}


def label(value):
    if not isinstance(value,str) or not value.strip() or len(value)>100 or re.search(r"[\r\n|<>\[\]\x60]",value):
        raise ValueError("Use concise plain text names.")
    return value.strip()


def solve(text,times,args):
    start,deadline=times
    jobs={}
    for raw in args["tasks"]:
        name=label(raw["name"])
        duration=raw["minutes"]
        if name in jobs or type(duration)!=int or duration<1 or not isinstance(raw["after"],list):
            raise ValueError("Provide a unique name, positive minutes and dependencies per task.")
        deps=[label(p) for p in raw["after"]]
        if any(n not in jobs for n in deps):
            raise ValueError("List tasks in dependency order. Reference exact earlier names only.")
        jobs[name]=(label(raw["owner"]),duration,deps)
    if not 2<=len(jobs)<=20:
        raise ValueError("Provide between 2 and 20 activities.")
    if re.search(r"\bafter (?:both|all)\b",text,re.I) and not any(len(t[2])>=2 for t in jobs.values()):
        raise ValueError("A task waits for multiple predecessors. Include all of them.")
    extra=delay_in(text) or args.get("delay_minutes",0)
    delayed=args.get("delayed_task")
    if type(extra)!=int or extra<0:
        raise ValueError("Use the exact task name for a hypothetical delay.")
    supplied=Counter(int(n)*(60 if u[0].lower()=="h" else 1) for n,u in DURATION.findall(text))
    used=Counter(job[1] for job in jobs.values())
    if extra:
        used[extra]+=1
    if supplied!=used:
        raise ValueError("Match the supplied durations exactly and separate hypothetical delay from regular work.")
    confirmations=completed_in(text)
    completed=None if confirmations else args.get("completed")
    if completed and (label(completed).casefold() not in text.casefold() or
                      not re.search(r"\b(?:complete[d]?|done|signed off|approved|finished|cleared)\b",completed,re.I)):
        raise ValueError("Use the exact words for completed work, or an empty string.")
    def forward(delay):
        ends={}
        for n,(_,duration,deps) in jobs.items():
            ends[n]=max((ends[p] for p in deps),default=start)+duration+(delay if n==delayed else 0)
        return ends
    ends=forward(0)
    finish=max(ends.values())
    slack=deadline-finish
    latest={}
    for n in reversed(jobs):
        latest[n]=min((latest[s] for s,(_,_,deps) in jobs.items() if n in deps),default=deadline)-jobs[n][1]
    chain=[max(ends,key=ends.get)]
    while jobs[chain[-1]][2]:
        chain.append(max(jobs[chain[-1]][2],key=ends.get))
    path=" → ".join(reversed(chain))
    margin=f"{slack} minutes spare" if slack>=0 else f"{-slack} minutes late"
    lines=[f"**Earliest finish {clock(finish)}** · {margin} against {clock(deadline)}.",""]
    for fact in confirmations or ([completed] if completed else []):
        lines.extend([f"Confirmed — {fact}.",""])
    lines.extend(["**Proposed timeline**","","| Task | Owner | Start–finish | Latest start |","|---|---|---|---|"])
    for n,(owner,duration,_) in jobs.items():
        lines.append(f"| {n} | {owner} | {clock(ends[n]-duration)}–{clock(ends[n])} | {clock(latest[n])} |")
    lines.extend(["",f"Critical path — {path} ({finish-start} minutes)."])
    if extra:
        if delayed in jobs:
            revised=max(forward(extra).values())
            scenario=f"If {delayed} slips by {extra} minutes"
        else:
            revised=finish+extra
            scenario=f"If the full {extra}-minute delay hits the critical path"
        remaining=deadline-revised
        action=(f"Use the buffer and keep all required steps. {remaining} minutes remain."
                if remaining>=0 else f"Move the deadline by at least {-remaining} minutes or reduce critical work by that amount. Keep required reviews.")
        lines.extend(["",f"{scenario}, finish at {clock(revised)}. {action}"])
    return {"answer":"\n".join(lines)}


def calculate(text,times,args):
    try:
        return solve(text,times,args)
    except (KeyError,TypeError,IndexError):
        return {"error":"Check the task names, owners, minutes and dependencies."}
    except ValueError as exc:
        return {"error":str(exc)}
