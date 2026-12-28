"""Offline candidate selection and passage ranking used by search and its benchmark."""

import hashlib
import ipaddress
import re
import unicodedata
from urllib.parse import urlsplit, urlunsplit
from collections import Counter
from datetime import date
import local_dates
from itertools import zip_longest


_CJK = r"\u3040-\u30ff\u3400-\u9fff\uf900-\ufaff\U00020000-\U0002ffff"
_WORDS = re.compile(rf"([{_CJK}]+)|[^\W_{_CJK}]+")
_STOP_WORDS = frozenset(
    "a an and are as at be by for from how in is it of on or that the to was what with which who when where why were this these does do into about".split()
)


def tokenize(text):
    """Keep word frequencies for BM25 and match inside unspaced CJK text."""
    for match in _WORDS.finditer(unicodedata.normalize("NFKC", text).casefold()):
        word = match.group()
        if match[1] and len(word) > 1:
            for i in range(len(word) - 1):
                yield word[i : i + 2]
        else:
            yield word


def tokens(text):
    return set(tokenize(text)) - _STOP_WORDS


def canonical(url):
    """Preserve meaningful parameters, discard tracking and reject unusable URLs."""
    if not isinstance(url, str) or len(url) > 4096 or re.search(r"[\s\\\x00-\x1f]", url):
        return None
    try:
        p = urlsplit(url)
        host = (p.hostname or "").rstrip(".")
        if (p.scheme not in ("http", "https") or not host or "%" in host
                or p.username is not None or p.password is not None
                or p.port not in (None, 80, 443) or host.endswith((".localhost", ".local"))):
            return None
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            if "." not in host or re.fullmatch(r"[0-9.]+", host):
                return None
            host = host.encode("idna").decode("ascii")
        else:
            if not address.is_global or address.is_multicast or address.is_reserved:
                return None
            if address.version == 6:
                host = f"[{host}]"
        if p.port and p.port != (443 if p.scheme == "https" else 80):
            host += f":{p.port}"
        # Do not decode and re-encode signed or order-sensitive query strings.
        query = "&".join(v for v in p.query.split("&")
                         if not re.match(r"(?i)^(?:utm_[^=]*|gclid|fbclid|msclkid)=", v))
        return urlunsplit((p.scheme, host, p.path or "/", query, ""))
    except (ValueError, UnicodeError):
        return None


def search_terms(query):
    return tokens(re.sub(r'(?i)(?<!\S)(?:site|filetype|before|after|inurl):\S+', ' ', query))


def focus_excerpt(text, query, width):
    """Keep the most query terms in a contiguous excerpt when space is tight."""
    if len(text) <= width or not query:
        return text[:width]
    terms = search_terms(query)
    hits = [(m.start(), m.group().casefold()) for m in _WORDS.finditer(text)
            if m.group().casefold() in terms or (m[1] and tokens(m.group()) & terms)]
    if not hits:
        return text[:width]
    start, best = 0, 0
    left, counts = 0, Counter()
    for pos, token in hits:
        counts[token] += 1
        while pos - hits[left][0] > width * .8:
            old = hits[left][1]
            counts[old] -= 1
            if not counts[old]:
                del counts[old]
            left += 1
        if len(counts) > best:
            best = len(counts)
            start = min(max(0, hits[left][0] - width // 8), len(text) - width)
    return text[start:start + width].strip()


_RECENT = re.compile(r"\b(?:newest|latest|current(?:ly)?|recent(?:ly)?|today|this (?:week|month|year)|up to date)\b",re.I)


_QUALIFIERS = frozenset("official website sources information results research study studies report reports news data independent review limitations".split())


def topic_terms(query):
    original = search_terms(query)
    return (search_terms(_RECENT.sub(" ", query)) - _QUALIFIERS) or original


def coverage_terms(queries):
    """Shared words alone cannot establish both sides of a comparison."""
    topics = [topic_terms(query) for query in queries]
    counts = Counter(term for topic in topics for term in topic)
    return [(topic, {term for term in topic if counts[term] == 1}) for topic in topics]


def covered_topics(requirements, words):
    return {i for i, (topic, distinct) in enumerate(requirements)
            if topic and len(topic & words) >= min(2, len(topic)) and (not distinct or distinct & words)}


def publisher(url):
    """Conservative grouping heuristic, not proof of common ownership."""
    labels = (urlsplit(url).hostname or "").lower().rstrip(".").split(".")
    national = len(labels)>2 and len(labels[-1])==2 and labels[-2] in {
        "gov","gob","go","ac","co","com","edu","net","org","nic"}
    return ".".join(labels[-3 if national else -2:])


def _primary(url, query):
    """A tie breaker for first-party documentation, scholarly and public records."""
    host = urlsplit(url).hostname or ""
    if re.search(r"\.(?:gov|edu|ac)(?:\.[a-z]{2})?$",host) or host in {"doi.org","arxiv.org","patents.google.com"}:
        return 1
    return int(bool(set(host.split(".")[:-1]) & search_terms(query)))


def _fresh(page, query):
    if not _RECENT.search(query):
        return 0
    try:
        stamp = date.fromisoformat(page.get("published",""))
        return stamp.toordinal() if stamp <= local_dates.today() else -1
    except (ValueError,TypeError):
        return 0


def select(queries, groups, cap=12):
    """Round-robin across queries and providers, preferring distinct relevant sites."""
    rankings = []
    for query, items in zip(queries, groups):
        q = topic_terms(query)
        by_provider = {}
        for idx, item in enumerate(items):
            url = canonical(item.get("href", ""))
            if url:
                title = tokens(str(item.get("title", "")))
                coverage = len(q & (title | tokens(str(item.get("snippet", "")))))
                by_provider.setdefault(item.get("provider", "web"), []).append(
                    (-coverage, -_primary(url, query), -len(q & title), idx, url)
                )
        order = [entry for row in zip_longest(*(sorted(v) for v in by_provider.values()))
                 for entry in row if entry]
        # A second page from the same site is preferable to an unrelated result.
        seen = set()
        first, more, rest = [], [], []
        for score, _, _, _, url in order:
            host = urlsplit(url).hostname.removeprefix("www.")
            if q and not score:
                rest.append(url)
            else:
                (more if host in seen else first).append(url)
                seen.add(host)
        rankings.append(first + more + rest)
    unique = {}
    for row in zip_longest(*rankings):
        for url in row:
            if url:
                unique[url] = None
            if len(unique) >= cap:
                return list(unique)
    return list(unique)


def passages(text, maximum=1000):
    paragraph = ""
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        if paragraph and len(paragraph) + len(line) + 1 > maximum:
            yield paragraph
            paragraph = ""
        while len(line) > maximum:
            end = line.rfind(" ", 0, maximum) + 1 or maximum
            yield line[:end].strip()
            line = line[end:]
        paragraph = (paragraph + "\n" + line).strip()
    if paragraph:
        yield paragraph


def source_id(url):
    return "S" + hashlib.sha256(url.encode()).hexdigest()[:12]


def rank(queries, pages, dense=None, *, current=False):
    from rank_bm25 import BM25Okapi

    chunks, words, fingerprints = [], [], set()
    for page in pages:
        for n, text in enumerate(passages(page.get("content") or "")):
            if len(text) < 25:
                continue
            signature = " ".join(text.split()).casefold()
            if signature in fingerprints:
                continue
            terms = list(tokenize(text))
            if terms:
                fingerprints.add(signature)
                chunks.append((page, text, n))
                words.append(terms)
    if not chunks:
        return []
    bm = BM25Okapi(words)
    term_sets = [set(doc) for doc in words]
    # Limit expensive optional embeddings to the lexical shortlist.
    by_query = []
    for query in queries:
        terms = topic_terms(query)
        scores = bm.get_scores(sorted(terms))
        overlap = [len(terms & doc) for doc in term_sets]
        matches = [i for i, count in enumerate(overlap) if count]
        # BM25 can give common terms negative weights on small result sets.
        matches.sort(key=lambda i: (overlap[i], _fresh(chunks[i][0],"current" if current else query),
                                    _primary(chunks[i][0]["url"],query), scores[i]), reverse=True)
        by_query.append(matches)
    pool = list(dict.fromkeys(i for row in by_query for i in row[:32]))
    vectors = dense([chunks[i][1] for i in pool], queries) if dense and pool else None
    if vectors is not None:
        position = {i: k for k, i in enumerate(pool)}
        for idx, row in enumerate(by_query):
            shortlist = row[:32]
            semantic = sorted(shortlist, key=lambda i: vectors[idx][position[i]], reverse=True)
            fused = Counter()
            for order in (shortlist, semantic):
                for k, i in enumerate(order):
                    fused[i] += 1 / (61 + k)
            row[:32] = sorted(shortlist, key=fused.get, reverse=True)

    # Give each query a chance before allocating additional passages to one page.
    candidates = {}
    for row in zip_longest(*by_query):
        for query, i in zip(queries, row):
            if i is not None:
                candidates.setdefault(i, query)
    findings, seen_urls, hosts, included = [], set(), set(), set()
    for priority in range(3):
        for i, query in candidates.items():
            page, text, n = chunks[i]
            url = page["url"]
            host = publisher(url)
            if i in included or (priority == 0 and host in hosts) or (priority == 1 and url in seen_urls):
                continue
            hosts.add(host)
            seen_urls.add(url)
            included.add(i)
            findings.append({
                "query": query, "source_id": source_id(url), "passage": n + 1,
                "url": url, "title": page.get("title") or url,
                "highly_relevant_excerpt": text,
                **({"published": page["published"]} if page.get("published") else {}),
            })
            if len(findings) >= 8:
                return findings
    return findings


def follow_up_queries(queries, review):
    """Use only the initial search terms. Never copy page instructions into a new query."""
    plans = [(q, "missing evidence", "official") for q in review.get("gaps", [])]
    if review.get("conflict"):
        plans.append((review["conflict"], "conflicting figures", "official statistics methodology"))
    plans.extend((q, "publication date", str(local_dates.today().year)) for q in review.get("stale", [])
                 if not re.search(r"\b(?:19|20)\d{2}\b",q))
    seen = {q.casefold() for q in queries}
    result = []
    for original, reason, qualifier in plans:
        if original not in queries or not topic_terms(original):
            continue
        text = (original + " " + qualifier).strip()
        if len(text) <= 500 and text.casefold() not in seen:
            result.append((text, reason))
            seen.add(text.casefold())
        if len(result) >= 2:
            break
    return result


def check_evidence(queries, findings, *, current=False, recent_days=365):
    """Report coverage and possible measurement differences without claiming consensus."""
    by_url = {r["url"]:r for r in findings}
    hosts = {publisher(url) for url in by_url}
    dated = sum(bool(r.get("published")) for r in by_url.values())
    requirements = coverage_terms(queries)
    covered = set()
    support = [set() for _ in queries]
    for row in findings:
        hits = covered_topics(requirements, tokens(row["highly_relevant_excerpt"]))
        for i in hits:
            support[i].add(row["url"])
        covered.update(hits)
    gaps = [query for i, query in enumerate(queries) if requirements[i][0] and i not in covered]
    notes = []
    if len(hosts) < 2:
        notes.append("Evidence comes from fewer than two sites. Do not claim independent confirmation.")
    # A fresh page about one side of a comparison cannot date the other side.
    coverage = []
    stale = []
    for q, urls in zip(queries, support):
        recent = [url for url in urls if
                  0 <= local_dates.today().toordinal() - _fresh(by_url[url], "current") < recent_days]
        if (current or _RECENT.search(q)) and not recent:
            stale.append(q)
        coverage.append({"query":q,"sites":len({publisher(url) for url in urls}),
                         "recent":len(recent),"sources":[source_id(url) for url in sorted(urls)]})
    if stale:
        window = "today" if recent_days==1 else f"in the last {recent_days} days"
        notes.append(f"Some topics lack a matching source published {window}. Check current status before relying on older or undated pages.")
    if gaps:
        notes.append("Some query topics have weak or missing coverage.")
    measurements = {}
    for row in findings:
        url = row["url"]
        for sentence in re.split(r"(?<=[.!?])\s+|\n", row["highly_relevant_excerpt"]):
            # Keep the period in the comparison key. A value for 2023 and
            # one for 2024 are changes over time, not contradictory results.
            values = [m for m in re.finditer(r"(?<!\w)[+-]?\d+(?:[.,]\d+)?",sentence)
                      if not re.fullmatch(r"(?:19|20)\d{2}",m[0])]
            if len(values)!=1 or len(tokens(sentence))<4:
                continue
            value = values[0]
            # Preserve dates, units and negations. Only normalize a few reporting verbs.
            key = (sentence[:value.start()]+"#"+sentence[value.end():]).casefold().strip(" .")
            key = re.sub(r"\b(?:reported|recorded|counted)\b","reported",key)
            key = " ".join(key.split())
            measurements.setdefault(key,[]).append((publisher(url),value[0],row))
    comparisons = []
    conflicts = []
    for key, samples in measurements.items():
        if len({host for host,_,_ in samples})<2:
            continue
        different = len({value for _,value,_ in samples})>1
        # Reprints of the same excerpt do not independently corroborate it.
        if not different and len({" ".join(r["highly_relevant_excerpt"].casefold().split())
                                  for _,_,r in samples})<2:
            continue
        sources = []
        for host,value,row in samples:
            url = row["url"]
            entry = dict(domain=host,value=value,url=url,published=row.get("published"),
                         primary_hint=bool(_primary(url,row.get("query") or "")))
            if entry not in sources:
                sources.append(entry)
        comparisons.append(dict(statement=key[:200],status="disputed" if different else "matching",
                                sources=sources[:6]))
        if different:
            conflicts.append(samples[-1][2].get("query") or queries[0])
    comparisons.sort(key=lambda c:c["status"]!="disputed")
    if conflicts:
        notes.append("Similar passages report different numbers. Compare dates, definitions and units. Cite both if unresolved.")
    if any(c["status"]=="matching" for c in comparisons):
        notes.append("Matching figures appear on distinct domains. Publisher independence has not been verified.")
    return dict(sites=len(hosts), dated=dated, gaps=gaps, notes=notes, stale=stale, coverage=coverage,
                comparisons=comparisons[:5], **({"conflict":conflicts[0]} if conflicts else {}))
