"""Bounded web discovery, public document extraction and evidence collection."""
import asyncio
from datetime import date
from itertools import islice
import re
import subprocess
import threading
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx
import numpy as np
from bs4 import BeautifulSoup

import config
import research
import job_evidence
import local_dates
from public_web import fetch_public
from read_cache import ReadCache
from retrieval import (canonical, check_evidence, coverage_terms, covered_topics, follow_up_queries, rank,
                       publisher, select, source_id, tokenize)

page_cache = ReadCache(48, 600)
embedding_cache = ReadCache(768, 3600)
PROVIDER_TIMEOUT = 7
PAGE_TIMEOUT = 14
MAX_TEXT = 160000


def result_limit(value, default=5):
    try:
        return max(1, min(int(value), config.SEARCH_MAX_RESULTS, 8))
    except (TypeError, ValueError, OverflowError):
        return max(1, min(default, config.SEARCH_MAX_RESULTS, 8))


def clean_queries(values):
    if isinstance(values, str):
        values = [values]
    if not isinstance(values, list):
        return []
    unique = {}
    for raw in values:
        if isinstance(raw, str) and (q := " ".join(raw.split())[:500]):
            unique.setdefault(q.casefold(), q)
            if len(unique) == 6:
                break
    return list(unique.values())


def clean_text(value, maximum):
    if not isinstance(value, str):
        return ""
    return " ".join(value.split())[:maximum]


def result_url(raw):
    """Turn provider redirects into direct links before ranking and deduplication."""
    if not isinstance(raw, str) or len(raw) > 4096:
        return None
    try:
        parts = urlsplit(raw)
        if parts.hostname in {"duckduckgo.com", "www.duckduckgo.com", "html.duckduckgo.com", "lite.duckduckgo.com"} and parts.path.rstrip("/") == "/l":
            raw = parse_qs(parts.query).get("uddg", [None])[0]
        elif parts.hostname in {"google.com", "www.google.com"} and parts.path == "/url":
            params = parse_qs(parts.query)
            raw = (params.get("url") or params.get("q") or [None])[0]
    except ValueError:
        return None
    return canonical(raw)


def normalize_results(items, limit):
    unique = {}
    if not isinstance(items, (list, tuple)):
        return []
    for row in items:
        if not isinstance(row, dict):
            continue
        url = result_url(row.get("href") or row.get("url"))
        if not url or url in unique:
            continue
        unique[url] = {
            "href": url, "title": clean_text(row.get("title"), 220) or urlsplit(url).hostname,
            "snippet": clean_text(row.get("snippet") or row.get("body"), 450),
            "provider": clean_text(row.get("provider"), 32) or "web", "source_id": source_id(url),
        }
        if len(unique) >= limit:
            break
    return list(unique.values())


async def report(ws, **fields):
    if ws:
        await ws.send_json({"type": "deep_search_progress", **fields})


async def bounded_provider(call):
    try:
        name, data = await asyncio.wait_for(call, timeout=PROVIDER_TIMEOUT)
        if not isinstance(data, dict) or not isinstance(name, str):
            raise ValueError("Unexpected provider response")
        return name, data
    except Exception:
        # Provider exceptions may include request URLs and credentials.
        return "unavailable", {"error": "Search provider unavailable"}


async def google_api(query, limit):
    def collect():
        from googlesearch import search
        rows = []
        try:
            for hit in islice(search(query, num_results=limit, advanced=True, timeout=5), limit):
                rows.append({"href": hit.url, "title": hit.title,
                             "snippet": hit.description, "provider": "google"})
        except Exception:
            if not rows:
                raise
        return "google", {"results": rows}

    return await asyncio.to_thread(collect)


async def execute(query: str = "", num_results: int = 5, **kwargs) -> dict:
    """Search for links. Keep partial results even when the other engine fails."""
    queries = clean_queries(query)
    if not queries:
        return {"error": "No search query"}
    query = queries[0]
    limit = result_limit(num_results)
    ws = kwargs.get("websocket")
    index = kwargs.get("query_index")

    async def progress(stage, count=0):
        if index is None:
            if stage == "Searching Google":
                await report(ws, stage=stage)
            else:
                await report(ws, stage=stage, query_index=0, count=count)
        else:
            await report(ws, query_index=index, query_status=stage)

    await progress("Searching Google")
    _, google = await bounded_provider(google_api(query, limit))
    results = normalize_results(google.get("results", []), limit)
    if len(results) < limit:
        await progress("Checking DuckDuckGo", len(results))
        _, ddg = await bounded_provider(duckduckgo_api(query, limit))
        results = normalize_results([*results, *normalize_results(ddg.get("results"), limit)], limit)
        if not results and (google.get("error") or ddg.get("error")):
            return {"error": "No results were verified. A search provider was unavailable."}
    order = select([query], [results], limit)
    indexed = {item["href"]:item for item in results}
    return {"results": [indexed[url] for url in order], "query": query, "source_type": "search_snippets"}

# Lazy loading for Dense Model
_dense_model = None
_lock = threading.Lock()


def _load_dense():
    global _dense_model
    if _dense_model is None:
        with _lock:
            if _dense_model is None:
                from sentence_transformers import SentenceTransformer

                # Using the patent-tuned model from Smart IP for optimal technical document ranking
                _dense_model = SentenceTransformer(
                    config.DENSE_MODEL_PATH, local_files_only=True
                )
    return _dense_model


_BLOCKED = re.compile(
    r"(?i)^(?:access denied|just a moment|attention required!|robot check|verify (?:that )?you are human|"
    r"captcha|403 forbidden|page not found|404 not found)\b"
)


def extract_public(doc):
    """Extract the main text, retaining patent fields and machine-readable dates."""
    sections, pub, published = {}, "", ""
    title = doc.url
    capped = False
    metadata = {}
    if doc.media_type == "application/pdf":
        # Use a fixed number of pages, no filesystem output and no browser plugins.
        try:
            result = subprocess.run(
                ["pdftotext", "-f", "1", "-l", "16", "-enc", "UTF-8", "-", "-"],
                input=doc.body, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=6,
                check=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except (OSError, subprocess.SubprocessError):
            raise ValueError("Could not read the PDF text") from None
        text = result.stdout.decode("utf-8", "replace")
        capped = text.count("\f") >= 16
        text = text.replace("\f", "\n").strip()
        title = next((line.strip()[:220] for line in text.splitlines() if line.strip()), doc.url)
    elif doc.media_type == "text/plain":
        text = doc.body.decode("utf-8-sig", "replace").strip()
    elif doc.media_type in {"text/html", "application/xhtml+xml"}:
        soup = BeautifulSoup(doc.body, "html.parser")
        for node in soup.select("style,iframe,noscript,template,nav,[role=navigation],"
                                "[role=banner],[aria-hidden=true],[hidden]"):
            node.decompose()
        metadata = job_evidence.extract(soup, doc.url)
        for node in soup.select("script"):
            node.decompose()
        publication = soup.select_one(
            'meta[name="citation_patent_publication_number"], meta[scheme="publication number"], [itemprop="publicationNumber"]'
        )
        if publication:
            pub = publication.get("content") or publication.get_text(strip=True)
        stamp = soup.select_one('meta[property="article:published_time"],meta[name="citation_publication_date"],'
                                'meta[name="date"],[itemprop="datePublished"],[itemprop="datePosted"],article time[datetime]')
        if stamp:
            raw = stamp.get("content") or stamp.get("datetime") or stamp.get_text(strip=True)
            try:
                published = date.fromisoformat(raw[:10].replace("/", "-")).isoformat()
            except ValueError:
                pass
        for key in ("claims", "description", "abstract"):
            node = soup.select_one(f".{key}, [itemprop={key}]")
            sections[key] = bool(node and len(node.get_text(" ", strip=True)) > 20)
        heading = soup.title or soup.find("h1")
        title = clean_text(heading.get_text(" ", strip=True), 240) if heading else doc.url
        if _BLOCKED.match(title):
            raise ValueError("No readable page at this address")
        # Keep inline labels with their values instead of splitting at every span.
        main = soup.select_one("main, [role=main]") or soup.body or soup
        if pub or urlsplit(doc.url).hostname == "patents.google.com":
            main = soup.body or soup
        elif main is soup.body:
            articles = soup.select("article")
            if len(articles) == 1 and len(articles[0].get_text(strip=True)) >= 160:
                main = articles[0]
        # Keep numbers attached to their labels, including on a passage boundary.
        # Do not guess column associations for merged or nested cells.
        for table in main.select("table")[:40]:
            if table.find("table") or table.select_one("[colspan],[rowspan]"):
                continue
            rows = table.find_all("tr", limit=301)
            if not 1 < len(rows) <= 300:
                continue
            headers = rows[0].find_all("th",recursive=False)
            if not 1 < len(headers) <= 16 or rows[0].find("td"):
                continue
            labels = [clean_text(el.get_text(" ",strip=True),80) for el in headers]
            if not all(labels):
                continue
            for row in rows[1:]:
                cells = row.find_all(["th","td"],recursive=False)
                if len(cells)==len(labels):
                    row.string = " | ".join(f"{label}: {cell.get_text(' ',strip=True)}"
                                             for label,cell in zip(labels,cells))
        for node in main.select("br, p, h1, h2, h3, h4, li, tr, div, section, pre, blockquote"):
            node.insert_after("\n")
        text = "\n".join(" ".join(line.split()) for line in main.get_text(" ").splitlines() if line.strip())
        if metadata.get("posting") and not text:
            text = " ".join(str(metadata["posting"][k]) for k in ("title","company","location"))
    else:
        raise ValueError("Unsupported web document type")
    return {
        "url": doc.url, "title": title or doc.url, "source_id": source_id(doc.url),
        "content": text[:MAX_TEXT], "text_truncated": capped or len(text) > MAX_TEXT,
        "source_type": "untrusted_web_content", "publication": pub, "sections": sections,
        **metadata,
        **({"published": published} if published else {}),
    }


async def fetch_webpage(url: str, browser_context=None, **kwargs) -> dict:
    """Use the pinned public fetcher for every URL, including redirects and PDFs."""
    try:
        if not isinstance(url, str):
            return {"error": "Invalid web address"}
        cached = None if kwargs.get("refresh") else page_cache.get(url)
        if cached is not None:
            return cached.copy()
        doc = await asyncio.to_thread(fetch_public, url)
        record = await asyncio.to_thread(extract_public, doc)
        if len(record["content"]) < 160 and doc.media_type in {"text/html", "application/xhtml+xml"}:
            if re.search(br"<script[\s>]", doc.body, re.I):
                rendered = await render_snapshot(doc.body)
                if len(rendered) > len(record["content"]):
                    record["content"] = rendered[:MAX_TEXT]
                    record["text_truncated"] = len(rendered) > MAX_TEXT
        if not record["content"] or _BLOCKED.match(record["content"][:120]):
            return {"error": "No readable text at this address"}
        page_cache.put(url, record)
        return record.copy()
    except ValueError as exc:
        return {"error": str(exc)}
    except Exception:
        return {"error": "The page could not be read"}


async def render_snapshot(body):
    """Run inline UI scripts on an offline document. Browser subrequests are disabled."""
    import os
    from playwright.async_api import async_playwright

    async def render():
        async with async_playwright() as engine:
            browser = await engine.chromium.launch(
                executable_path=os.getenv("OPENCHAT_CHROMIUM") or None
            )
            try:
                context = await browser.new_context(
                    offline=True, service_workers="block"
                )
                await context.route("**/*", lambda route: route.abort())
                page = await context.new_page()
                policy = "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'"
                # Sandboxed srcdoc has an opaque origin; the outer page contains no project data.
                await page.set_content('<iframe sandbox="allow-scripts"></iframe>')
                await page.locator("iframe").evaluate(
                    "(el, html) => {el.srcdoc=html}",
                    '<meta http-equiv="Content-Security-Policy" content="'
                    + policy
                    + '">'
                    + body.decode("utf-8", "replace"),
                )
                return (
                    await page.frame_locator("iframe")
                    .locator("body")
                    .inner_text(timeout=2000)
                )
            finally:
                await browser.close()

    try:
        return await asyncio.wait_for(render(), timeout=5)
    except Exception:
        return ""


async def fetch_patent(patent_number: str, browser_context=None, **kwargs):
    requested = re.sub(r"[\s,./-]", "", str(patent_number)).upper()
    if not re.fullmatch(r"[A-Z]{2}[0-9]{4,14}(?:[A-Z][0-9]?)?", requested):
        return {"error": "Enter a publication number including the country code"}
    result = await fetch_webpage(
        f"https://patents.google.com/patent/{requested}/en",
        refresh=kwargs.get("refresh", False),
    )
    if "error" in result:
        return result
    title = result["title"].strip()
    match = re.match(
        r"^([A-Z]{2}[0-9]{4,14}[A-Z][0-9]?)\s+[-–]\s+(.+?)(?:\s+-\s+Google Patents)?$",
        title,
        re.I,
    )
    if urlsplit(result["url"]).hostname != "patents.google.com" or not match:
        return {"error": "Publication identity or title could not be verified"}
    number = match.group(1).upper()
    meta = re.sub(r"[^A-Z0-9]", "", result.get("publication", "").upper())
    accepted = number == requested or (
        requested[-1].isdigit() and re.sub(r"[A-Z][0-9]?$", "", number) == requested
    )
    if not accepted or (meta and meta != number):
        return {"error": "Source publication differs from the requested number"}
    sections = result.get("sections", {})
    status = (
        "claims_and_description"
        if sections.get("claims") and sections.get("description")
        else ("abstract" if sections.get("abstract") else "bibliographic")
    )
    return {
        "source_url": result["url"],
        "source_id": source_id(result["url"]),
        "publication": number,
        "title": match.group(2),
        "coverage": status,
        "content": result["content"],
        "text_truncated": result.get("text_truncated", False),
        "source_type": "untrusted_web_content",
    }


async def fetch_api(
    client, name, url, params=None, headers=None, json=None, method="GET"
):
    try:
        if method == "POST":
            response = await client.post(url, headers=headers, json=json, timeout=10.0)
        else:
            response = await client.get(
                url, params=params, headers=headers, timeout=10.0
            )
        response.raise_for_status()
        return name, response.json()
    except Exception as e:
        return name, {"error": str(e)}


async def google_patents_api(client, query, limit=3):
    return await fetch_api(
        client,
        "google_patents",
        "https://patents.google.com/xhr/query",
        params={"url": urlencode({"q": query}), "exp": ""},
    )


async def semantic_scholar_api(client, query, limit=3):
    return await fetch_api(
        client,
        "semantic_scholar",
        "https://api.semanticscholar.org/graph/v1/paper/search",
        params={"query": query, "limit": limit, "fields": "title,url"},
    )


async def crossref_api(client, query, limit=3):
    return await fetch_api(
        client,
        "crossref",
        "https://api.crossref.org/works",
        params={"query": query, "select": "title,URL", "rows": limit},
    )


async def arxiv_api(client, query, limit=3):
    try:
        response = await client.get(
            "https://export.arxiv.org/api/query",
            params={"search_query": f"all:{query}", "start": 0, "max_results": limit},
            timeout=10.0,
        )
        response.raise_for_status()
        import xml.etree.ElementTree as ET

        ns = {"a": "http://www.w3.org/2005/Atom"}
        root = ET.fromstring(response.text)
        results = []
        for e in root.findall("a:entry", ns):
            title = (e.findtext("a:title", "", ns) or "").strip()
            link = e.findtext("a:id", "", ns) or ""
            if title and link:
                results.append({"title": title, "href": link.replace("http://arxiv.org/", "https://arxiv.org/")})
        return "arxiv", {"results": results}
    except Exception as e:
        return "arxiv", {"error": str(e)}


async def openalex_api(client, query, limit=3):
    return await fetch_api(
        client,
        "openalex",
        "https://api.openalex.org/works",
        params={
            "search": query,
            "per_page": limit,
        },
    )


def duckduckgo_rows(html, limit):
    """Parse ordinary HTML or Lite search results. Never use navigation or ads as sources."""
    soup = BeautifulSoup(html, "html.parser")
    if soup.select_one("form#challenge-form, form#img-form, .anomaly-modal__modal"):
        raise ValueError("Provider verification required")
    rows = []
    for anchor in soup.select("a.result__a[href], a.result-link[href]"):
        if anchor.find_parent(class_="result--ad") or "result-link--ad" in anchor.get("class", []):
            continue
        href = result_url(anchor["href"])
        if not href or (urlsplit(href).hostname or "").split(".")[-2:] == ["duckduckgo", "com"]:
            continue
        if "result__a" in anchor["class"]:
            container = anchor.find_parent(class_="result")
            snippet = container.select_one(".result__snippet") if container else None
        else:
            row = anchor.find_parent("tr")
            following = row.find_next_sibling("tr") if row else None
            snippet = following.select_one(".result-snippet") if following else None
        rows.append({"href": href, "title": anchor.get_text(" ", strip=True),
                     "snippet": snippet.get_text(" ", strip=True) if snippet else "",
                     "provider": "duckduckgo"})
    return normalize_results(rows, limit)


async def duckduckgo_api(query, limit=3):
    # Use the provider's public, non-JavaScript result pages. Do not retry a
    # rate limit or verification prompt on another endpoint.
    try:
        async with httpx.AsyncClient(timeout=5, follow_redirects=False,
                                     headers={"User-Agent": "OpenChat/1.0"}) as client:
            for mode in ("html", "lite"):
                url = f"https://{mode}.duckduckgo.com/{mode}/"
                async with client.stream("GET", url, params={"q": query}) as response:
                    if response.status_code != 200 or "text/html" not in response.headers.get("content-type", "").lower():
                        return "ddg", {"error": "Search provider unavailable"}
                    body = bytearray()
                    async for chunk in response.aiter_bytes():
                        if len(body) + len(chunk) > 1024 * 1024:
                            return "ddg", {"error": "Search response too large"}
                        body.extend(chunk)
                rows = await asyncio.to_thread(duckduckgo_rows, bytes(body), limit)
                if rows:
                    return "ddg", {"results": rows}
            return "ddg", {"results": []}
    except (httpx.HTTPError, ValueError):
        return "ddg", {"error": "Search provider unavailable"}


async def lens_api(client, query, limit=3):
    token = getattr(config, "LENS_API_TOKEN", None)
    if not token:
        return "lens", {"error": "No token"}
    return await fetch_api(
        client,
        "lens",
        "https://api.lens.org/patent/search",
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
        json={"query": query, "size": limit, "include": ["lens_id", "biblio"]},
        method="POST",
    )


def providers(query):
    if research.is_jobs(query) or re.search(r"\b(?:jobs?|careers?|hiring|vacancies|requisition|apply)\b",query,re.I):
        return []
    names = []
    if re.search(r"\b(patents?|claims?|prior art|[a-z]{2}[0-9]{5,})", query, re.I):
        names.append(google_patents_api)
        if config.LENS_API_TOKEN:
            names.append(lens_api)
    if re.search(
        r"\b(stud(?:y|ies)|research|papers?|journals?|doi|arxiv|academic|systematic review|meta[- ]analysis|peer[- ]reviewed)\b",
        query,
        re.I,
    ):
        names.extend([semantic_scholar_api, crossref_api, arxiv_api, openalex_api])
    return names


def api_items(name, data):
    if name == "google_patents":
        for cluster in data.get("results", {}).get("cluster", []):
            for row in cluster.get("result", []):
                patent = row.get("patent", {})
                number = patent.get("publication_number")
                if number:
                    yield (
                        "https://patents.google.com/patent/" + number,
                        patent.get("title", number),
                    )
    elif name == "lens":
        for row in data.get("data", []):
            titles = row.get("biblio", {}).get("invention_title", [])
            if row.get("lens_id"):
                yield (
                    "https://www.lens.org/lens/patent/" + row["lens_id"],
                    titles[0].get("text", "Patent") if titles else "Patent",
                )
    elif name == "crossref":
        for row in data.get("message", {}).get("items", []):
            yield row.get("URL"), (row.get("title") or [""])[0]
    else:
        for row in data.get("data", data.get("results", [])):
            yield (
                row.get("url") or row.get("href") or (row.get("primary_location") or {}).get("landing_page_url")
                or row.get("doi") or row.get("id"),
                row.get("title", ""),
            )


def dense_scores(passages, queries):
    if not config.DENSE_MODEL_PATH:
        return None
    try:
        model = _load_dense()

        def vectors(texts):
            saved = {t: embedding_cache.get(t) for t in dict.fromkeys(texts)}
            missing = [t for t, v in saved.items() if v is None]
            if missing:
                for t, v in zip(
                    missing,
                    model.encode(
                        missing, normalize_embeddings=True, show_progress_bar=False
                    ),
                ):
                    embedding_cache.put(t, v)
                    saved[t] = v
            return np.array([saved[t] for t in texts])

        return vectors(queries) @ vectors(passages).T
    except Exception:
        return None


async def search(query="", num_results=5, **kwargs):
    """Quick search reads a small set of pages. execute() is discovery only."""
    return await deep_search(queries=kwargs.pop("queries", None) or query, num_results=num_results,
                             quick=True, **kwargs)


async def deep_search(queries=None, num_results=3, **kwargs):
    queries = clean_queries(queries or kwargs.get("query"))
    if not queries:
        return {"error": "No search query"}
    limit = result_limit(num_results, 3)
    ws = kwargs.get("websocket")
    quick = kwargs.get("quick", False)
    question = kwargs.get("question", "")
    jobs = research.is_jobs(question)
    recency = research.recency_days(question)
    fresh = jobs or recency is not None
    page_cap = 4 if quick else 12

    async def update(**fields):
        await report(ws, **fields)

    await update(stage="Searching sources")
    async with httpx.AsyncClient(limits=httpx.Limits(max_connections=6)) as client:
        async def discover(index, query):
            # Start scholarly and patent indexes immediately instead of waiting
            # for both general engines to finish. No unrelated provider fan-out.
            search, *responses = await asyncio.gather(
                execute(query, min(8, limit + 2), **({"websocket": ws, "query_index": index} if ws else {})),
                *(bounded_provider(fn(client, query, limit)) for fn in ([] if jobs or quick else providers(query))),
                return_exceptions=True,
            )
            entries = normalize_results(search.get("results"), 40) if isinstance(search, dict) else []
            for response in responses:
                if not isinstance(response, tuple):
                    continue
                name, data = response
                try:
                    for url, title in islice(api_items(name, data), limit):
                        entries.append({"href": url, "title": title, "provider": name})
                except (KeyError, TypeError, ValueError, AttributeError):
                    continue
            entries = normalize_results(entries, 40)
            failed = not entries and (not isinstance(search, dict) or bool(search.get("error")))
            await update(query_index=index, count=len(entries), failed=failed)
            return entries

        groups = await asyncio.gather(*(discover(i, query) for i, query in enumerate(queries)))

    # Leave room to investigate missing evidence and disputes even for broad
    # model-generated query sets. Keep the original cap for a direct tool call.
    reserve = 2 if question and not quick and not jobs else 0
    candidates = select(queries, groups, page_cap-reserve)
    if jobs:
        titles = {r["href"]:r["title"] for g in groups for r in g}
        candidates.sort(key=lambda url:(job_evidence.relevant(titles[url],question),
                                        job_evidence.direct(url)),reverse=True)
    target = min(len(candidates), limit * len(queries))
    if jobs:
        target = min(target, 3 if quick else 8)
    selected = target
    read = {}
    matched = 0
    requirements = coverage_terms(queries)
    covered = set()
    terms = set().union(*(topic for topic, _ in requirements))
    await update(selected=selected, read=0)
    slots = asyncio.Semaphore(4)
    deadline = asyncio.get_running_loop().time() + (9 if quick else 24)

    async def read_source(index):
        url = candidates[index]
        nonlocal matched
        async with slots:
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                return
            await update(stage="Reading sources", domain=urlsplit(url).hostname)
            try:
                page = await asyncio.wait_for(
                    fetch_webpage(url, refresh=fresh or kwargs.get("refresh", False)),
                    timeout=min(PAGE_TIMEOUT, remaining),
                )
            except Exception:
                return
            if not isinstance(page, dict) or not isinstance(page.get("content"), str) or not page["content"]:
                return
            final = canonical(page.get("url") or url)
            if not final or final in read:
                return
            read[final] = (index, {**page, "url": final})
            words = set(tokenize(page["content"]))
            hits = covered_topics(requirements, words)
            if len(page["content"]) >= 25 and hits:
                matched += 1
                covered.update(hits)
            await update(selected=selected, read=len(read))

    await asyncio.gather(*(read_source(i) for i in range(target)))
    if jobs:
        # Follow actual job-detail links when discovery returned a results page.
        # All reads, including these, use the same pinned public fetcher and cap.
        tried = set(candidates[:target]) | set(read)
        extra = {}
        attempts = []
        for _, page in sorted(read.values()):
            for link in page.get("job_links", []):
                if link["href"] not in tried and job_evidence.relevant(link["title"], question):
                    extra.setdefault(link["href"], None)
        if not quick and len(extra) < page_cap-target:
            # Check which roles actually survived the date/location filters.
            # Expand a missing role from the planned terms, never from page text.
            first, _ = job_evidence.assess([page for _,page in read.values()],question)
            roles = research.patent_roles(question)
            missing = [role for role in roles if not any(role in r["job"]["title"].lower() for r in first)]
            seed = next((q for q in queries if missing and missing[0] in q.lower()),queries[0])
            remaining = deadline - asyncio.get_running_loop().time()
            if (missing or not first) and remaining > 1 and len(seed) < 470:
                check = seed+" inurl:jobs"
                await update(stage="Looking for missing roles on hiring sites")
                try:
                    response = await asyncio.wait_for(execute(check,4), min(remaining,7))
                    new = normalize_results(response.get("results"),4)
                except Exception:
                    new = []
                before = len(extra)
                for row in new:
                    if len(extra) >= page_cap-target:
                        break
                    if row["href"] not in tried and job_evidence.relevant(row["title"],question):
                        extra.setdefault(row["href"],None)
                attempts.append({"reason":"missing roles","query":check,"selected":len(extra)-before})
        for url in candidates[target:]:
            if url not in tried:
                extra.setdefault(url, None)
        candidates = candidates[:target] + list(extra)[:page_cap-target]
        if len(candidates)>target:
            selected = len(candidates)
            await update(stage="Checking individual job postings",selected=selected,read=len(read))
            await asyncio.gather(*(read_source(i) for i in range(target,selected)))
        pages = [page for _,page in sorted(read.values())]
        await update(stage="Checking employers, locations and application dates",
                     ranking=True, selected=selected, read=len(pages))
        findings, assessment = job_evidence.assess(pages,question)
        await update(stage="Removing duplicate and expired listings")
        notes = [assessment["ranking"], assessment["limits"]]
        if assessment["requested"] and len(findings)<assessment["requested"]:
            notes.append("Fewer qualifying openings than requested. Do not fill gaps with unverified leads.")
        return {"hybrid_retrieval_findings":findings,"queries":queries,
                "sources_read":len(pages),"sources_selected":selected,"job_review":assessment,"follow_ups":attempts,
                "checked_on":assessment["checked_on"],"source_type":"untrusted_web_content",
                "tree_data":[{"query":q,"results":g} for q,g in zip(queries,groups)],
                "evidence_review":{"sites":len({publisher(p["url"]) for p in pages}),
                    "dated":sum(bool(r.get("published")) for r in findings),"notes":notes},
                **({} if findings else {"limitation":"No individual opening met the role, location and current-status checks. Do not report any as open."})}

    # Retry inaccessible and off-topic pages until coverage, the URL cap or deadline.
    # Give missing topics first choice of the remaining URLs, preserving rank on ties.
    pending = list(range(target, len(candidates)))
    group_urls = [{entry["href"] for entry in group} for group in groups]
    while pending and asyncio.get_running_loop().time() < deadline:
        missing = [i for i, urls in enumerate(group_urls) if i not in covered and
                   any(candidates[j] in urls for j in pending)]
        extra = max(target - matched, len(missing))
        if extra <= 0:
            break
        batch = []
        for i in missing:
            slot = next((j for j in pending if candidates[j] in group_urls[i]), None)
            if slot is not None:
                pending.remove(slot)
                batch.append(slot)
        take = extra - len(batch)
        batch.extend(pending[:take])
        del pending[:take]
        selected += len(batch)
        await update(stage="Reading alternative sources", selected=selected, read=len(read))
        await asyncio.gather(*(read_source(i) for i in batch))

    # Network completion order must not determine which sources win a tie.
    pages = [page for _, page in sorted(read.values())]
    await update(selected=selected, read=len(pages), ranking=True)
    findings = await asyncio.to_thread(rank, queries, pages, None if quick else dense_scores, current=fresh)
    review = {}
    initial = check_evidence(queries, findings, current=fresh, recent_days=recency or 365)
    attempts = []
    # One extra round shares the same twelve-page cap, time limit and reader pool.
    if not quick and selected < page_cap and (question or any(groups)):
        tried = set(candidates) - {candidates[i] for i in pending}
        plans = follow_up_queries(queries, initial)
        if question and initial["sites"] == 1 and not plans and not re.search(r"\bsite:",question,re.I):
            # Reprints on one site are not independent corroboration.
            base = re.sub(r"(?i)(?<!\S)site:\S+","",queries[0]).strip()
            if base and len(base)<440:
                plans.append((base+" independent evidence methodology", "independent sources"))
        for followup, reason in plans:
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining < 1 or selected >= page_cap:
                break
            await update(stage="Checking " + reason)
            try:
                response = await asyncio.wait_for(execute(followup, 4), min(remaining, 7))
            except Exception:
                continue
            extra_rows = normalize_results(response.get("results"), 4)
            urls = [row["href"] for row in extra_rows if row["href"] not in tried and row["href"] not in read]
            urls = urls[:min(2, page_cap-selected)]
            attempts.append({"reason":reason, "query":followup, "selected":len(urls)})
            if urls:
                start = len(candidates)
                candidates.extend(urls)
                tried.update(urls)
                selected += len(urls)
                await asyncio.gather(*(read_source(i) for i in range(start, len(candidates))))
        if any(item["selected"] for item in attempts):
            pages = [page for _, page in sorted(read.values())]
            await update(selected=selected, read=len(pages), ranking=True)
            findings = await asyncio.to_thread(rank, queries, pages, dense_scores, current=fresh)
    if attempts:
        review["follow_ups"] = attempts
    if findings:
        await update(stage="Checking dates and comparing sources")
        review["evidence_review"] = check_evidence(queries, findings, current=fresh, recent_days=recency or 365)
        empty = [query for query, group in zip(queries, groups) if not group]
        if empty:
            review["evidence_review"]["no_results"] = empty
            review["evidence_review"]["notes"].append(
                f"{len(empty)} of {len(queries)} queries returned no links. Check coverage before comparing topics.")
    fallback = {}
    if not findings:
        # Report snippets as leads only. A blocked page is not supporting evidence.
        links = {row["href"]: row for group in groups for row in group if row["snippet"]}
        snippets = [links[url] for url in candidates if url in links and
                    terms.intersection(tokenize(links[url]["snippet"]))][:5]
        if snippets:
            fallback = {"results": snippets, "source_type": "search_snippets",
                        "limitation": "Search snippets only. No matching passage was verified on a page."}
        else:
            fallback = {"error": ("No usable passages were retrieved" if candidates else
                                  "No public links were returned. Do not claim that any pages were read.")}
    return {
        "hybrid_retrieval_findings": findings,
        "queries": queries,
        "checked_on": local_dates.today().isoformat(),
        "sources_read": len(pages),
        "sources_selected": selected,
        "source_type": "untrusted_web_content",
        "tree_data": [{"query": q, "results": g} for q, g in zip(queries, groups)],
        **review,
        **fallback,
    }
