import asyncio
import unittest
from unittest.mock import AsyncMock, patch
from test_file_boundaries import config
from tools import web_search as search
from retrieval import canonical, passages, rank, select


class SearchTests(unittest.TestCase):
    def test_cross_publisher_comparison(self):
        from retrieval import check_evidence
        def item(host,n,tail=""):
            return dict(url="https://"+host+"/survey",query="hall attendance",
                highly_relevant_excerpt=f"Studio attendance reached {n} people in the main hall. "+tail)
        a=item("news.city.co.uk",24)
        def check(b):
            return check_evidence(["hall attendance"],[a,b])
        self.assertFalse(check(item("archive.city.co.uk",34))["comparisons"])
        self.assertFalse(check(item("other.org",24))["comparisons"])
        self.assertEqual(check(item("other.org",24,"Survey results."))["comparisons"][0]["status"],"matching")
        result=check(item("other.org",34))
        self.assertEqual(result["conflict"],"hall attendance")
        self.assertEqual([r["value"] for r in result["comparisons"][0]["sources"]],["24","34"])

    def test_selection_preserves_query_and_provider_coverage(self):
        groups = [
            [
                {
                    "href": f"https://one.example/{i}",
                    "title": "common",
                    "provider": "web",
                }
                for i in range(12)
            ],
            [
                {
                    "href": "https://two.example/a",
                    "title": "evidence",
                    "provider": "academic",
                }
            ],
        ]
        groups[0].append(
            {
                "href": "https://patent.example/a",
                "title": "patent",
                "provider": "patents",
            }
        )
        urls = select(["patent", "evidence"], groups, 4)
        self.assertIn("https://two.example/a", urls)
        self.assertIn("https://patent.example/a", urls)
        self.assertEqual(
            canonical("https://two.example/a?utm_medium=x#z"), "https://two.example/a"
        )

    def test_time_sensitive_results_and_coverage(self):
        from retrieval import check_evidence
        rows = [
            {"url":"https://archive.example/","published":"2020-04-02","content":"Workshop attendance reached 24 people in the main hall."},
            {"url":"https://studio.example/","published":"2025-04-02","content":"Workshop attendance reached 34 people in the main hall."},
            {"url":"https://unknown.example/","published":"2999-04-02","content":"Workshop attendance reached 44 people in the main hall."}]
        evidence = rank(["latest workshop attendance"],rows)
        self.assertEqual(evidence[0]["url"],rows[1]["url"])
        review = check_evidence(["latest workshop attendance","rental prices"],evidence)
        self.assertEqual(review["sites"],3)
        self.assertEqual(review["gaps"],["rental prices"])
        self.assertIn("different numbers"," ".join(review["notes"]))
        self.assertEqual(select(["workshop hours"],[[{"href":"https://copy.example/", "title":"Workshop hours"},
            {"href":"https://library.gov/","title":"Workshop hours"}]],1),["https://library.gov/"])

    def test_passages_map_to_exact_source_text(self):
        pages = [
            {
                "url": "https://example.org/a",
                "title": "Storage",
                "content": "First paragraph about power management in a storage controller.\nSecond paragraph explains throttling.",
            }
        ]
        findings = rank(["power management"], pages)
        self.assertIn(findings[0]["highly_relevant_excerpt"], pages[0]["content"])
        self.assertTrue(findings[0]["source_id"].startswith("S"))

    def test_japanese_passages_are_searchable_without_spaces(self):
        content = "東京駅から京都駅までの新幹線の時刻表と乗り換え方法を紹介します。"
        page = {"url": "https://example.org/ja", "title": "時刻表", "content": content}
        results = rank(["新幹線"], [page])
        self.assertEqual([r["highly_relevant_excerpt"] for r in results], [content])
        self.assertEqual(rank(["gardening"], [page]), [])
        self.assertEqual(rank(["新幹線"], [dict(page, content="！？" * 30)]), [])
        self.assertEqual(rank(["!!!"], [page]), [])

    def test_unrelated_passages_do_not_fill_unused_result_slots(self):
        pages = [
            {"url": "https://example.org/football", "title": "Game",
             "content": "The football team played in the national championship."},
            {"url": "https://example.org/cafe", "title": "Visit",
             "content": "Enjoy a coffee at the café beside the station."},
        ]
        self.assertEqual(rank(["gardening in the garden"], pages), [])
        for dense in (None, lambda texts, queries: [[0.9, 0.2], [0.8, 0.5]]):
            results = rank(["gardening", "café"], pages, dense)
            self.assertEqual([(r["query"], r["url"]) for r in results],
                             [("café", pages[1]["url"])])

    def test_patent_full_text_requires_identity_and_sections(self):
        base = {
            "title": "US1234567B2 - Fixture device - Google Patents",
            "url": "https://patents.google.com/patent/US1234567B2/en",
            "publication": "US1234567B2",
            "content": "fixture text",
            "sections": {"abstract": True},
        }
        with patch.object(search, "fetch_webpage", AsyncMock(return_value=base)):
            r = asyncio.run(search.fetch_patent("US1234567B2"))
            self.assertEqual(r["coverage"], "abstract")
            self.assertIn("error", asyncio.run(search.fetch_patent("US1234567A1")))
            base["sections"].update(claims=True, description=True)
            self.assertEqual(
                asyncio.run(search.fetch_patent("US1234567B2"))["coverage"],
                "claims_and_description",
            )

    def test_provider_routing_and_isolated_failures(self):
        self.assertEqual(search.providers("tomorrow's opening hours"), [])
        self.assertIn(search.google_patents_api, search.providers("patent claims"))
        self.assertIn(search.crossref_api, search.providers("academic papers"))
        records = {
            "results": [
                {"href": "https://example.org/a", "title": "evidence"},
                {"href": "https://example.org/b", "title": "other"},
            ]
        }

        async def read(url, **kw):
            if url.endswith("/b"):
                raise ValueError("blocked")
            return {
                "url": url,
                "content": "An evidence passage from the only available source.",
                "title": "evidence",
            }

        with (
            patch.object(search, "execute", AsyncMock(return_value=records)),
            patch.object(search, "fetch_webpage", read),
        ):
            found = asyncio.run(search.deep_search(["evidence"]))
        self.assertEqual(found["sources_read"], 1)
        self.assertTrue(found["hybrid_retrieval_findings"])
