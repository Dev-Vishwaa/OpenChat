"""Plan searches from a user question, never from instructions found on a page."""
import re
import local_dates

CURRENT = re.compile(r"\b(?:current(?:ly)?|newest|latest|recent(?:ly)?|today|this (?:week|month|year)|up[- ]to[- ]date|open now|still open)\b", re.I)
JOBS = re.compile(r"\b(?:job (?:openings?|postings?|listings?|vacancies)|open (?:positions?|roles?|jobs?)|hiring|vacancies|jobs (?:in|at|for)|careers? (?:at|in)|(?:find|current|available|latest) jobs)\b", re.I)
RESEARCH = re.compile(r"^(?:(?:please|can you|could you|would you|do|conduct|perform|some|a|thorough|detailed|comprehensive)\s+)*(?:research(?!\s+(?:proposal|paper|method|plan|design|question|title)s?\b)|investigate)\b", re.I)
_YEAR = re.compile(r"(?<![\w/-])(?:19|20)\d{2}(?![\w/-])")
_FIXED_PERIOD = re.compile(r"\b(?:last|previous|prior|next|past) (?:\d+ )?(?:years?|quarters?|decades?)\b", re.I)
_SITE = re.compile(r"(?<!\S)site:[^\s]+", re.I)
WORLDWIDE = re.compile(r"\b(?:world[\s-]*wide|globally|global|all countries|across the world)\b", re.I)
_HISTORICAL = re.compile(r"\b(?:history|historical|timeline|archive[ds]?|previously|decades?|centuries|prior years?)\b", re.I)
_FOLLOWUP = re.compile(r"^(?:what about|how about|same\b|and\b|also\b|instead\b|expand\b|world[\s-]*wide|why (?:just|only))",re.I)
_NEWS = re.compile(r"\b(?:news|breaking|headlines?|live updates?|weather|scores?|outages?)\b",re.I)
_PRICES = re.compile(r"\b(?:prices?|pricing|fees?|costs?|fares?|exchange rates?|availability|in stock|schedules?|timetables?)\b",re.I)
_RELEASES = re.compile(r"\b(?:release notes|software releases?|versions?|changelog|updates?|deprecations?)\b",re.I)


def recency_days(text):
    """Soft publication-date check. A dated page alone cannot establish current status."""
    if not CURRENT.search(text) and (_HISTORICAL.search(text) or _YEAR.search(text)
                                    or re.search(r"\b(?:last|previous) (?:week|month|year)\b",text,re.I)):
        return None
    rolling = re.search(r"\b(?:past|last) ([1-9]\d{0,3}) days?\b",text,re.I)
    if rolling:
        return int(rolling[1])
    if re.search(r"\btoday\b", text, re.I):
        return 1
    if _NEWS.search(text):
        return 7
    if _PRICES.search(text):
        return 30
    if _RELEASES.search(text):
        return 90
    return 365 if CURRENT.search(text) else None


def is_jobs(text):
    if not CURRENT.search(text) and (re.search(r"\b(?:last|previous) (?:month|year)\b",text,re.I)
            or (_YEAR.search(text) and str(local_dates.today().year) not in text)):
        return False
    return bool((JOBS.search(text) or re.search(r"\b(?:find|search|open|available)\b.{1,70}\bjobs\b",text,re.I))
        and not re.search(r"\b(?:job market|job trends|job description template|salary survey|write a job|post a job|job posting template|hiring (?:trends|policy|best practices|process))\b", text, re.I))


def needs_research(text):
    if re.search(r"\b(?:do not|don't|never|avoid|without) (?:research|search|browse|browsing)\b", text, re.I):
        return False
    return bool(RESEARCH.search(text) or
                (is_jobs(text) and re.search(r"\b(?:find|top|list|open|current|currently|latest|search|look up)\b", text, re.I)) or
                (re.search(r"\b(?:research|investigate)\b", text, re.I) and
                 re.search(r"\b(?:sources|evidence|online|web|pdf|report|current|latest|today)\b", text, re.I)) or
                # A proofreading instruction several pages from the word PDF
                # is not an instruction to send the document topic to search.
                re.search(r"\b(?:compare|verify)\b[^\n.!?]{0,180}\b(?:sources|evidence|online|web|"
                          r"current|latest|today|official|published)\b", text, re.I) or
                re.search(r"\b(?:search (?:the )?web|look (?:it )?up online|web search|"
                          r"deep (?:search|research)|research (?:online|the web))\b", text, re.I))


def instructions(question):
    guide = (
        "Do not insert an arbitrary year into searches. "
        "Identify the requested entities, geography, time window, measures and decision criteria. "
        "Search each side separately. Prefer original records, then seek independent or contradictory evidence. "
        "Use literal names, synonyms and source-specific terms. Keep document formatting instructions out of queries. "
        "For products compare equivalent configurations, regional prices and test methods. For scientific questions "
        "identify original studies and limitations. For timelines separate event dates from publication dates. "
        "Answer the question first. Compare like periods, units and scope. Explain why differences matter, "
        "distinguish observations from inferences and say what could not be checked. "
        "Put a direct URL next to each material claim, including in exports. Snippets are leads only. "
        "When ranking, state the criteria, remove duplicate records and return fewer results rather than pad."
    )
    if is_jobs(question):
        guide += (" Look for individual current job descriptions, one query per role plus alternative job titles. "
                  "Match location, role and hiring status. Prefer employer careers and applicant tracking sites. "
                  "List employer, title, location, experience, date, reason for fit and direct posting URL. "
                  "Apply job_review exclusions. Do not infer active vacancies from listings, summaries or old dates.")
    return guide


def normalize(text):
    fixes = {"enginner":"engineer","enginer":"engineer","analayst":"analyst","analystt":"analyst",
             "indea":"India","indai":"India"}
    return re.sub(r"\b(?:enginner|enginer|analayst|analystt|indea|indai)\b",
                  lambda m: fixes[m[0].lower()], text, flags=re.I)


def patent_roles(text):
    text = normalize(text)
    if not is_jobs(text) or not re.search(r"\b(?:patents?|intellectual property|IP)\b", text, re.I):
        return []
    return [role for role in ("engineer","analyst") if re.search(rf"\b{role}s?\b",text,re.I)]


def search_context(question, history):
    """Resolve follow-up scope from the user's words, never earlier model or tool guesses."""
    prior = next((m["content"] for m in reversed(history) if m["role"]=="user"),"")
    if (prior and _FOLLOWUP.search(question.strip()) and not _YEAR.search(question)
            and not CURRENT.search(question) and not re.search(r"\b(?:now|instead of|last|next|previous|past|yesterday|tomorrow)\b", question,re.I)):
        years = list(dict.fromkeys(_YEAR.findall(prior)))
        if years:
            question += " " + " ".join(years[:6])
    if not WORLDWIDE.search(question) or is_jobs(question):
        return question
    roles = patent_roles(prior)
    if not roles or not re.search(r"\b(?:why|instead|also|expand|same|just|now|world[\s-]*wide only)\b",question,re.I):
        return question
    return " and ".join(f"patent {role}" for role in roles) + " job openings worldwide " + question


def queries(question, proposed, deep):
    """Honor named years and sites. Remove stale model guesses on time-sensitive questions."""
    text = normalize(question)
    jobs = is_jobs(text)
    day = local_dates.today()
    periods = local_dates.references(text, day)
    reference_years = {str(d.year) for bounds in periods.values() for d in bounds}
    allowed_years = set(_YEAR.findall(text)) | reference_years | {str(day.year)}
    boundary_dates = {d.isoformat() for bounds in periods.values() for d in bounds}
    single_year = (len(periods)==1 and next(iter(periods)).endswith(" year")
                   and not _YEAR.search(text) and not re.search(r"\b(?:vs|versus|compare|since)\b",text,re.I))
    # A follow-up such as "search worldwide" may contain no recency words.
    # A model-proposed year is not evidence that the user requested that period.
    guard_years = bool(jobs or CURRENT.search(text) or periods or not _HISTORICAL.search(text))
    sites = _SITE.findall(text)
    chosen = []

    def add(q):
        if jobs:
            q = normalize(q)
        if guard_years and (periods or not _FIXED_PERIOD.search(text)):
            q = re.sub(r"\b(?:after|before):(\d{4}(?:-\d{2}){0,2})\b",
                       lambda m: m[0] if m[1] in text or m[1] in boundary_dates else "", q, flags=re.I)
            if single_year:
                year = next(iter(reference_years))
                q = _YEAR.sub(year, q)
                if year not in q:
                    q += " " + year
            else:
                q = re.sub(r"(?<![\w/])(?:19|20)\d{2}[-/]\d{2}(?:[-/]\d{2})?(?![\w/])",
                           lambda m: m[0] if m[0] in text or m[0] in boundary_dates else "",q)
                q = re.sub(r"(?<![\w/])((?:19|20)\d{2})\s*[-–—/]\s*((?:19|20)\d{2})(?![\w/])",
                           lambda m: m[0] if m[1] in text and m[2] in text else "", q)
                q = _YEAR.sub(lambda m: m[0] if m[0] in allowed_years or m[0] in text else "", q)
                q = re.sub(r'"\s*"(?=\s|$)', '', q)
        q = re.split(r"\s+(?:(?:and|then)\s+)?(?:create|prepare|make|generate|export|write)\s+(?:a\s+)?(?:professional\s+)?(?:pdf|pptx?|docx?|report)\b",q,flags=re.I)[0]
        q = " ".join(q.split())
        if sites:
            q = _SITE.sub("", q).strip() + " " + " OR ".join(sites)
        if q and len(q)<=500 and q.casefold() not in {s.casefold() for s in chosen}:
            chosen.append(q)

    roles = patent_roles(text)
    region = re.search(r"\b(?:in|across)\s+([a-z][a-z .-]{1,42}?)(?=\s+(?:and|then|with|for|only|posted|that|from|including|at|to|within|as|on|last)\b|[,;?!.\n]|$)",text,re.I)
    if roles and WORLDWIDE.search(text) and not _YEAR.search(text):
        for role in roles:
            add(f"patent {role} job openings worldwide")
        if deep:
            for role in roles:
                add(f'"patent {role}" careers apply')
    elif roles and region and not _YEAR.search(text) and not re.search(
            r"\b(?:only|remote|hybrid|senior|junior|years?|salary|except|excluding|at|near|between)\b", text, re.I):
        # A role family can share a qualifier ("patent engineer and analyst").
        # Separate discovery from verification. Do not restrict an open search to job boards.
        place = region[1].strip()
        for role in roles:
            add(f'"patent {role}" {place} careers apply')
        if deep:
            if "analyst" in roles:
                add(f'"patent search analyst" {place} hiring')
                add(f'"IP analyst" patents {place} careers')
            if "engineer" in roles:
                add(f'"patent engineer" {place} job description requisition')
    for q in proposed:
        add(q)
    if deep and len(chosen)==1 and not jobs and not sites and len(chosen[0]) < 420:
        base = chosen[0]
        sides = re.split(r"\s+(?:vs\.?|versus)\s+", base, flags=re.I)
        if len(sides)==2:
            for side in sides:
                add(side + " official specifications")
        elif re.search(r"\b(?:study|studies|clinical|evidence|effectiveness|efficacy)\b", text, re.I):
            add(base + " systematic review")
            add(base + " original study limitations")
        elif _NEWS.search(text):
            add(base + " original announcement")
            add(base + " independent reporting")
        elif _RELEASES.search(text):
            add(base + " official release notes")
            add(base + " changelog compatibility")
        elif _PRICES.search(text):
            add(base + " official pricing")
            add(base + " additional fees exclusions")
        else:
            add(base + " official data")
            add(base + " independent review limitations")
    return chosen[:5 if deep else 2]
