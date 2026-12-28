"""Read individual JobPosting records and keep freshness evidence attached to the URL."""
from collections import Counter
from datetime import date, datetime, timezone
import json
import re
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

import research
import local_dates
from retrieval import canonical, publisher, source_id, tokens

CLOSED = re.compile(r"\b(?:no longer (?:accepting|available|open|taking)|applications? (?:are |have )?(?:closed|ended)|(?:job|role|position|posting|vacancy) (?:has been |has |is )?(?:filled|closed|expired|removed)|not accepting applications|this listing has expired)\b", re.I)
LIST = re.compile(r"\b(?:job search|search results|jobs in|jobs near|job listings|similar jobs)\b", re.I)
BOARD = re.compile(r"(^|\.)(indeed|naukri|linkedin|glassdoor|foundit|ziprecruiter|jobrapido)\.", re.I)
ATS = re.compile(r"(^|\.)(greenhouse\.io|lever\.co|myworkdayjobs\.com|smartrecruiters\.com|ashbyhq\.com|workable\.com)$", re.I)


def clean(value, limit=180):
    if isinstance(value, dict):
        value = value.get("name", "")
    if not isinstance(value, str):
        return ""
    return " ".join(value.split())[:limit]


def structured_records(soup):
    for script in soup.select('script[type="application/ld+json"]')[:24]:
        raw = script.string or ""
        if len(raw) > 400000:
            continue
        try:
            obj = json.loads(raw)
        except (ValueError, RecursionError):
            continue
        items = obj if isinstance(obj, list) else [obj]
        for row in items[:64]:
            if not isinstance(row, dict):
                continue
            graph = row.get("@graph")
            for node in [row, *(graph[:64] if isinstance(graph, list) else [])]:
                if not isinstance(node, dict):
                    continue
                kind = node.get("@type")
                for label in (kind if isinstance(kind, list) else [kind]):
                    if isinstance(label,str):
                        yield label.rsplit("/",1)[-1], node


def addresses(item):
    loc = item.get("jobLocation") or item.get("applicantLocationRequirements") or []
    result = []
    for place in (loc if isinstance(loc, list) else [loc])[:8]:
        if not isinstance(place, dict):
            continue
        addr = place.get("address")
        if isinstance(addr, dict):
            parts = [clean(addr.get(k),70) for k in ("addressLocality","addressRegion","addressCountry")]
            if parts[-1] == "IN":
                parts[-1] = "India"
            result.append(", ".join(dict.fromkeys(p for p in parts if p)))
        else:
            result.append(clean(addr or place))
    return " / ".join(filter(None,result))[:320]


def extract(soup, url):
    """Capture structured evidence before stripping scripts. Never execute page code."""
    data = []
    title = soup.find("h1")
    out = {}
    for kind,node in structured_records(soup):
        if kind=="JobPosting":
            data.append(node)
        elif kind in {"Article","NewsArticle","BlogPosting","ScholarlyArticle","Report","TechArticle"}:
            stamp = day(clean(node.get("datePublished")))
            if stamp:
                out.setdefault("published",stamp.isoformat())
    if len(data) == 1:
        node = data[0]
        details = BeautifulSoup(clean(node.get("description"), 14000), "html.parser").get_text(" ", strip=True)
        out["posting"] = dict(title=clean(node.get("title")), company=clean(node.get("hiringOrganization")),
            location=addresses(node), posted=clean(node.get("datePosted"),40), expires=clean(node.get("validThrough"),40),
            description=clean(details,2200), identifier=clean((node.get("identifier") or {}).get("value"))
                if isinstance(node.get("identifier"), dict) else clean(node.get("identifier")))
    elif not data and title:
        def field(key):
            el = soup.select_one(f'[itemprop="{key}"]')
            return clean(el.get("content") or el.get("datetime") or el.get_text(" ",strip=True)) if el else ""
        def labelled(label):
            for el in soup.find_all(["dt","p","li","tr"],limit=160):
                text=clean(el.get_text(" ",strip=True))
                match = re.fullmatch(rf"(?:{label})\s*[:\-]\s*(.{{1,100}})",text,re.I)
                if match:
                    return match[1]
                if el.name=="dt" and re.fullmatch(label,text.strip(": "),re.I):
                    value=el.find_next_sibling("dd")
                    if value:
                        return clean(value.get_text(" ",strip=True))
            return ""
        company = field("hiringOrganization")
        if company or re.search(r"\b(?:jobs?|careers?|position|apply)\b",url+" "+clean(title.get_text()),re.I):
            company = company or labelled("company|employer|hiring organization")
            location = field("jobLocation") or labelled("job location|location")
            if company and location:
                out["posting"] = dict(title=clean(title.get_text(" ",strip=True)),company=company,
                    location=location,posted=field("datePosted") or labelled("posted|date posted|posted on"),
                    expires=field("validThrough") or labelled("closing date|apply by|application deadline"))
    apply = False
    links = {}
    for a in soup.select("a[href],button")[:500]:
        label = clean(a.get_text(" ", strip=True) or a.get("aria-label"),140)
        if not label or a.has_attr("disabled") or a.get("aria-disabled")=="true" or a.has_attr("hidden"):
            continue
        raw = a.get("href") or ""
        if re.fullmatch(r"(?:apply(?: now| here| for (?:this )?(?:job|role|position))?|start application)",label,re.I):
            if a.name=="button" or (raw and not raw.startswith(("#","javascript:"))):
                apply = True
            continue
        if raw and re.search(r"/(?:jobs?|job-details?|careers?|vacancies|positions?|openings?|viewjob)(?:[/?_-])",raw,re.I):
            try:
                href = canonical(urljoin(url,raw))
            except ValueError:
                continue
            if href and href != url and (publisher(href)==publisher(url) or ATS.search(urlsplit(href).hostname)):
                links[href] = label
    if "posting" in out:
        out["posting"]["apply"] = apply
    if links:
        out["job_links"] = [{"href":u, "title":t} for u,t in list(links.items())[:50]]
    return out


def scope(question):
    text = research.normalize(question).lower()
    roles = research.patent_roles(text)
    if research.WORLDWIDE.search(text):
        return roles, ""
    location = re.search(r"\b(?:in|near|across|based in)\s+([a-z][a-z .-]{1,48}?)(?=\s+(?:and|then|with|for|only|posted|that|from|including|at|to|within|as|on|last)\b|[,;?!.\n]|$)",text)
    place = location[1].strip() if location else ("india" if "india" in tokens(text) else "")
    return roles, place


def relevant(title, question):
    roles, _ = scope(question)
    words = tokens(title)
    if roles:
        return (bool(re.search(r"\b(?:patents?|intellectual property|ip)\b",title,re.I))
                and any(re.search(rf"\b{role}s?\b",title,re.I) for role in roles))
    meaningful = tokens(research.normalize(question)) - set(
        "search job jobs roles postings openings open hiring currently current today available positions vacancies latest india research top find list pdf report".split())
    return bool(words & meaningful)


def direct(url):
    host = urlsplit(url).hostname or ""
    return int(bool(ATS.search(host) or re.search(r"^(careers?|jobs?)\.",host))) - int(bool(BOARD.search(host)))


def day(value):
    try:
        return date.fromisoformat(value[:10])
    except (ValueError,TypeError):
        if isinstance(value,str):
            for form in ("%d %b %Y","%d %B %Y","%B %d, %Y","%b %d, %Y"):
                try:
                    return datetime.strptime(value,form).date()
                except ValueError:
                    continue
    return None


def verify(page, question, today):
    row = page.get("posting") or {}
    if CLOSED.search(page.get("content","")[:3500]) or CLOSED.search(row.get("description","")):
        return "closed"
    if not row or not row.get("title") or LIST.search(row["title"]):
        return "not an individual posting"
    if not relevant(row["title"], question):
        return "different role"
    if research.patent_roles(question) and not re.search(
            r"\b(?:patents?|intellectual property)\b",row["title"]+" "+row.get("description",""),re.I):
        return "different role"
    if not row.get("company") or not row.get("location"):
        return "missing employer or location"
    _, place = scope(question)
    if place and not tokens(place).issubset(tokens(row["location"])):
        return "different location"
    posted, expires = day(row.get("posted")), day(row.get("expires"))
    if posted and posted>today:
        return "future posting"
    if row.get("expires") and not expires:
        return "unclear deadline"
    if expires:
        if expires < today:
            return "expired"
        if "T" in row["expires"]:
            try:
                end = datetime.fromisoformat(row["expires"].replace("Z","+00:00"))
                if end.astimezone(timezone.utc) < datetime.now(timezone.utc):
                    return "expired"
            except ValueError:
                return "unclear deadline"
    elif not (posted and 0 <= (today-posted).days <= 30 and row.get("apply")):
        return "no current application evidence"
    status = f"Listed deadline {expires}" if expires else "Recent listing with Apply control, deadline unstated"
    detail = row.get("description","")
    experience = re.search(r"[^.!?]{0,70}\b\d+(?:\s*[-–]\s*\d+|\+)?\s+years?\b[^.!?]{0,100}", detail, re.I)
    return {"title":row["title"],"company":row["company"],"location":row["location"],
            "status":status, "posted":posted.isoformat() if posted else "", "url":page["url"],
            "experience":experience[0].strip() if experience else "", "summary":detail[:300],
            "has_deadline":bool(expires), "id":row.get("identifier") or ""}


def assess(pages, question):
    today = local_dates.today()
    rejected = Counter()
    accepted = []
    leads = []
    for page in pages:
        match = verify(page, question, today)
        if isinstance(match, str):
            rejected[match] += 1
            if match in {"no current application evidence","unclear deadline"}:
                row = page["posting"]
                leads.append({"title":row["title"]+" — "+row["company"],"url":page["url"],
                              "reason":match,"location":row["location"]})
        else:
            accepted.append(match)
    accepted.sort(key=lambda r:(r["has_deadline"],direct(r["url"]),r["posted"]), reverse=True)
    chosen, seen = [], set()
    for row in accepted:
        clean_key = lambda s: " ".join(re.findall(r"\w+", s.casefold()))
        key = (clean_key(row["company"]), clean_key(row["title"]), clean_key(row["location"]))
        identity = (key[0], row["id"].casefold()) if row["id"] else key
        if identity in seen or key in seen:
            rejected["duplicate"] += 1
            continue
        seen.update((key,identity))
        chosen.append(row)
    count = re.search(r"\b(?:top|first|find|list|show)\s+(\d{1,2}|ten|five)\b", question,re.I)
    requested = int({"ten":"10","five":"5"}.get(count[1].lower(),count[1])) if count else 12
    requested = max(1, requested)
    findings = []
    for r in chosen[:requested]:
        text = " · ".join(filter(None,[r["title"],r["company"],r["location"],r["status"],
            "Posted "+r["posted"] if r["posted"] else "",r["experience"],r["summary"]]))
        findings.append({"url":r["url"],"title":r["title"]+" — "+r["company"],"source_id":source_id(r["url"]),
                         "highly_relevant_excerpt":text, "job":r,
                         **({"published":r["posted"]} if r["posted"] else {})})
    matched = {r["title"].casefold() for r in findings}
    leads = [lead for lead in leads if lead["title"].casefold() not in matched][:4]
    return findings, {"checked_on":str(today),"requested":requested if count else None, "matched":len(findings),
        "unconfirmed":leads,
        "excluded":dict(rejected),"ranking":"Dated deadline, direct hiring source, then posting recency",
        "limits":"An Apply control is a signal, not a tested submission. Verify availability on the linked listing."}
