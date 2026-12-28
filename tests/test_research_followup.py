import unittest
from unittest.mock import patch
from test_file_boundaries import config
from tools import web_search as web
from retrieval import follow_up_queries


class FollowUp(unittest.IsolatedAsyncioTestCase):
    async def test_targeted_second_round(self):
        calls = []
        async def discover(q, n):
            calls.append(q)
            site = "east" if q.startswith("east") else "west"
            if site == "west" and "official" not in q:
                return {"results":[]}
            return {"results":[{"href":"https://"+site+".example/","title":q}]}
        async def read(url, **kw):
            return {"url":url,"content":url.split("//")[1].split(".")[0]+" rail tickets cost four euros at the station."}
        with patch.object(web,"execute",discover), patch.object(web,"fetch_webpage",read):
            r=await web.deep_search(["east rail tickets","west rail tickets"],1)
        self.assertEqual(calls[-1],"west rail tickets official")
        self.assertEqual(r["sources_read"],2)
        self.assertEqual(r["evidence_review"]["gaps"],[])
        self.assertEqual(len(r["follow_ups"]),1)

    def test_conflict_stale_and_no_query_injection(self):
        q="latest fares site:rail.example"
        plans=follow_up_queries([q],{"gaps":["discard this"],"conflict":q,"stale":[q]})
        self.assertEqual(len(plans),2)
        self.assertTrue(all(s.startswith(q) for s, reason in plans))
        self.assertEqual(follow_up_queries([q],{}),[])
