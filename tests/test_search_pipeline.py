"""Offline provider, extraction and context-budget checks for web tools."""
import asyncio
import json
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

import httpx

from test_file_boundaries import config
from public_web import Document
from retrieval import canonical, rank, select
from tools import web_search as search
import usage


def hit(site, path="guide", **fields):
    return {"href": f"https://{site}.example/{path}", "title": "Workshop guide", **fields}


class SearchPipeline(unittest.IsolatedAsyncioTestCase):
    async def test_partial_provider_preserved_and_duplicates_removed(self):
        google = AsyncMock(return_value=("google", {"results":[
            hit("first", "guide?utm_campaign=x#topic"), hit("first"),
            {"href":"javascript:void(0)"}, {"href":"https://name:pw@invalid.example/"}]}))
        other = AsyncMock(return_value=("ddg", {"results":[hit("first"), hit("second")]}))
        events = []

        async def send(event):
            events.append(event)

        with patch.object(search, "google_api", google), patch.object(search, "duckduckgo_api", other):
            result = await search.execute("workshops", 2, websocket=SimpleNamespace(send_json=send))
            self.assertEqual([row["href"] for row in result["results"]],
                             ["https://first.example/guide", "https://second.example/guide"])
            self.assertEqual(result["source_type"], "search_snippets")
            self.assertIn("Checking DuckDuckGo", [e.get("stage") for e in events])
            self.assertEqual(len((await search.execute("workshops", 1))["results"]), 1)
            other.assert_awaited_once()
            self.assertIn("error", await search.execute("  "))
            self.assertEqual(google.await_count, 2)

    async def test_provider_timeout_and_sanitized_failure(self):
        async def slow(*args):
            await asyncio.sleep(1)

        with patch.object(search, "PROVIDER_TIMEOUT", .03), patch.object(search, "google_api", slow), \
             patch.object(search, "duckduckgo_api", AsyncMock(return_value=("ddg", {"results":[hit("ok")]}))) as other:
            self.assertEqual(len((await search.execute("workshops"))["results"]), 1)
            other.side_effect = ValueError("private provider exception")
            result = await search.execute("workshops")
            self.assertIn("error", result)
            self.assertNotIn("private", str(result))

    async def test_substitute_after_failed_page_and_preserve_query_order(self):
        async def discover(query, count):
            return {"results":[hit("blocked"), hit("backup")]}

        async def read(url, **kwargs):
            if "blocked" in url:
                raise TimeoutError("Unavailable")
            return {"url":url,"content":"Workshop hours are posted in the lobby every Friday."}

        with patch.object(search, "execute", discover), patch.object(search, "fetch_webpage", read):
            r = await search.deep_search([" Workshop  hours ", "WORKSHOP hours"], 1)
        self.assertEqual(r["queries"], ["Workshop hours"])
        self.assertEqual((r["sources_read"],r["sources_selected"]), (1,2))
        self.assertEqual(r["hybrid_retrieval_findings"][0]["url"], hit("backup")["href"])

    async def test_specialized_provider_runs_concurrently_with_main_search(self):
        ready = asyncio.Event()

        async def special(client, query, limit):
            ready.set()
            return "crossref", {"message":{"items":[{"title":["Studio history"],"URL":hit("journal")["href"]}]}}

        async def general(query, limit):
            await asyncio.wait_for(ready.wait(), timeout=.5)
            return {"results":[hit("primary")]}

        async def read(url, **kwargs):
            return {"url":url, "title":"Studio", "content":f"Research on studio history by {url}."}

        with patch.object(search, "execute", general), patch.object(search, "providers", return_value=[special]), \
             patch.object(search, "fetch_webpage", read):
            r = await search.deep_search(["studio history research"])
        self.assertEqual(r["sources_read"], 2)
        self.assertEqual(len(r["hybrid_retrieval_findings"]), 2)

    async def test_redirects_and_read_concurrency_are_bounded(self):
        active = peak = 0
        async def read(url, **kwargs):
            nonlocal active, peak
            active += 1
            peak = max(active,peak)
            await asyncio.sleep(.01)
            active -= 1
            return {"url":"https://landing.example/guide", "content":"The studio workshop schedule was updated on Monday."}

        async def discover(query, limit):
            return {"results":[hit(query, str(i)) for i in range(8)]}

        with patch.object(search, "execute", discover), patch.object(search, "fetch_webpage", read):
            r = await search.deep_search(["studio", "workshop", "schedule"], 8)
        self.assertLessEqual(peak,4)
        self.assertEqual((r["sources_read"],r["sources_selected"]), (1,12))

    async def test_html_and_plain_text_extraction(self):
        url = "https://studio.example/hours"
        html = b"""<html><head><title>Studio</title>
            <meta property="article:published_time" content="2026-02-13T12:00:00Z"></head>
            <body><nav>Advertising</nav><main><p>Open <b>Friday</b> mornings.</p>
            <div hidden>Skip</div><p>Bring your own apron.</p></main><footer>Other links</footer></body></html>"""
        item = search.extract_public(Document(url,"text/html",html))
        self.assertEqual(item["published"],"2026-02-13")
        self.assertEqual(item["content"],"Open Friday mornings.\nBring your own apron.")
        plain = search.extract_public(Document(url,"text/plain",b"Keep <example> and 2 < 3."))
        self.assertIn("<example>", plain["content"])
        with self.assertRaises(ValueError):
            search.extract_public(Document(url,"text/html",b"<title>Access denied</title>"))

    async def test_blocked_results_are_only_snippets(self):
        results = [hit("studio", snippet="Workshop hours on the schedule")]
        with patch.object(search, "execute", AsyncMock(return_value={"results":results})), \
             patch.object(search, "fetch_webpage", AsyncMock(return_value={"error":"blocked"})):
            data = await search.deep_search(["workshop hours"])
        self.assertEqual(data["source_type"],"search_snippets")
        self.assertEqual(data["sources_read"],0)
        self.assertFalse(data["hybrid_retrieval_findings"])
        self.assertEqual(data["results"][0]["href"],hit("studio")["href"])

    async def test_provider_redirects_and_empty_index_recovery(self):
        wrapped = "//duckduckgo.com/l/?uddg=https%3A%2F%2Frail.example%2Fhours"
        self.assertIsNone(search.result_url("https://duckduckgo.com/l/?uddg=http%3A%2F%2F127.0.0.1"))
        requests = []
        def respond(request):
            requests.append(request)
            body = ("<html>No matches</html>" if len(requests) == 1 else
                    f'<table><tr><td><a class="result-link" href="{wrapped}">Rail hours</a></td></tr>'
                    '<tr><td class="result-snippet">Leaves at noon.</td></tr></table>')
            return httpx.Response(200, html=body)

        client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
        with patch.object(search, "google_api", AsyncMock(return_value=("google", {"results":None}))), \
             patch.object(search.httpx, "AsyncClient", return_value=client):
            found = await search.execute("rail hours")
        self.assertEqual([r.url.host for r in requests], ["html.duckduckgo.com","lite.duckduckgo.com"])
        self.assertTrue(all(r.method=="GET" and r.url.params["q"]=="rail hours" for r in requests))
        self.assertEqual(found["results"][0]["href"], "https://rail.example/hours")
        self.assertEqual(found["results"][0]["snippet"], "Leaves at noon.")

    async def test_html_result_filters_ads_local_and_duplicate_links(self):
        html = """<div class="result result--ad"><a class="result__a" href="https://ads.example/">Ad</a></div>
            <div class="result"><a class="result__a" href="http://127.0.0.1/">Local</a></div>
            <div class="result"><h2><a class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Frail.example%2Fhours">Rail</a></h2>
            <a class="result__snippet">Opens <b>Monday</b></a></div>
            <div class="result"><a class="result__a" href="https://rail.example/hours">Duplicate</a></div>"""
        rows = search.duckduckgo_rows(html, 3)
        self.assertEqual([(r["href"],r["title"],r["snippet"]) for r in rows],
                         [("https://rail.example/hours","Rail","Opens Monday")])

    async def test_provider_blocks_do_not_trigger_alternate_request(self):
        for status, body in [(202,"challenge"),(429,"limited"),(200,'<form id="challenge-form"></form>')]:
            requests = []
            def respond(request):
                requests.append(request)
                return httpx.Response(status, html=body)
            client = httpx.AsyncClient(transport=httpx.MockTransport(respond))
            with patch.object(search.httpx,"AsyncClient",return_value=client):
                _, result = await search.duckduckgo_api("rail")
            self.assertIn("error",result)
            self.assertEqual(len(requests),1)

    async def test_progress_is_per_query_and_missing_topics_remain_visible(self):
        events = []
        async def send(event):
            events.append(event)
        async def google(query, limit):
            return "google", {"results": [] if "south" in query else [hit("north")]}
        other = AsyncMock(return_value=("ddg", {"results": []}))
        page = AsyncMock(return_value={"content":"North rail departures are listed here every week."})
        with patch.object(search, "google_api", google), patch.object(search, "duckduckgo_api", other), \
             patch.object(search, "fetch_webpage", page):
            data = await search.deep_search(["north rail departures","south rail departures"], 1,
                                             websocket=SimpleNamespace(send_json=send))
        for index in (0,1):
            steps = [e["query_status"] for e in events if e.get("query_index")==index and "query_status" in e]
            self.assertEqual(steps, ["Searching Google", "Checking DuckDuckGo"])
        self.assertEqual(data["evidence_review"]["no_results"], ["south rail departures"])
        self.assertEqual(data["evidence_review"]["gaps"], ["south rail departures"])

    async def test_alternatives_continue_until_missing_topic_is_read(self):
        async def discover(query, count):
            side = query.split()[0]
            return {"results":[hit(side, str(i),title=query) for i in range(3)]}
        visited = []
        async def read(url, **kwargs):
            visited.append(url)
            if "south" in url and not url.endswith("/2"):
                return {"error":"blocked"}
            return {"url":url, "content":("South" if "south" in url else "North")+" rail departures leave every Friday."}
        with patch.object(search, "execute", discover), patch.object(search, "fetch_webpage", read):
            data = await search.deep_search(["north rail departures","south rail departures"], 1)
        self.assertIn(hit("south","2")["href"], visited)
        self.assertNotIn(hit("north","1")["href"], visited)
        self.assertEqual(data["sources_selected"], 4)
        self.assertEqual(data["evidence_review"]["gaps"], [])

    async def test_refresh_bypasses_page_cache(self):
        url = "https://cache.example/schedule"
        with patch.object(search, "page_cache", search.ReadCache(2, 300)), \
             patch.object(search, "fetch_public", side_effect=[Document(url, "text/plain", v) for v in [b"Friday", b"Sunday"]]) as fetch:
            self.assertEqual((await search.fetch_webpage(url))["content"], "Friday")
            self.assertEqual((await search.fetch_webpage(url))["content"], "Friday")
            self.assertEqual((await search.fetch_webpage(url, refresh=True))["content"], "Sunday")
            self.assertEqual(fetch.call_count, 2)

    def test_source_diversity_and_specific_passages(self):
        candidates = [hit("studio","a"),hit("studio","b"),hit("library")]
        self.assertEqual(select(["workshop"], [candidates], 2), [candidates[0]["href"],candidates[2]["href"]])
        self.assertEqual(canonical("https://SITE.example:443/a?utm_src=z&key=a%20b#here"), "https://site.example/a?key=a%20b")
        for bad in ("http://localhost/a", "http://127.0.0.1/path", "https://a.example:bad", "data:text/html,bad"):
            self.assertIsNone(canonical(bad))
        first = "Workshop dates and fees appear in the schedule for this month."
        second = "Workshop dates are confirmed again next week."
        docs = [{"url":"https://one.example/", "content":first+" " + "art "*225+"\n"+second*3},
                {"url":"https://two.example/", "content":second},
                {"url":"https://copy.example/", "content":second}]
        results = rank(["workshop dates fees"],docs)
        self.assertEqual([r["url"] for r in results[:2]], [d["url"] for d in docs[:2]])
        self.assertEqual(sum(r["highly_relevant_excerpt"]==second for r in results),1)

    def test_model_receives_valid_passage_links_even_at_small_budgets(self):
        rows = [{"url":f"https://studio.example/{i}", "title":"Workshop", "passage":1,
                 "query":"reserve seats", "highly_relevant_excerpt":"Studio information. "*44+"Reserve seats on Friday."} for i in range(6)]
        raw = json.dumps({"tree_data":["unused discovery "*1200], "hybrid_retrieval_findings":rows})
        turn = [{"role":"user", "content":"workshop"},
                {"role":"assistant", "tool_calls":[{"id":"abc", "function":{"name":"deep_search"}}]},
                {"role":"tool", "tool_call_id":"abc", "content":raw}]
        result = usage.fit_context(turn, [], 2300)
        self.assertLessEqual(usage.estimate(result), 2300)
        evidence = json.loads(result[-1]["content"])
        self.assertNotIn("tree_data", evidence)
        shown = evidence["hybrid_retrieval_findings"]
        self.assertGreaterEqual(len(shown), 3)
        self.assertTrue(all(i["url"] and "Friday" in i["highly_relevant_excerpt"] for i in shown))
        self.assertEqual(turn[-1]["content"],raw)
