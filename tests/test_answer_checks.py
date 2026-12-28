import unittest, json
from test_file_boundaries import config
from answer_checks import review


class Checks(unittest.TestCase):
    def test_evidence_columns_and_quoted_text(self):
        from answer_checks import evidence_chart
        brief='One column per reference. D1 §3 says "Red light." D1 §4 says "Green light." D2 §1 says "Blue light."'
        raw=('|Feature|D1 §3|D1 §4|D2 §1|\n|---|---|---|---|\n'
             '|A|✅ “Red light”|❌ not shown|❌ not shown|\n'
             '|B|not shown|not shown|“The light is blue”|\n\nNo complete match.')
        fixed=evidence_chart(brief,raw)
        self.assertIn('| Feature | D1 | D2 |',fixed)
        self.assertIn('| A | §3 “Red light” | Not shown |',fixed)
        self.assertIn('| B | Not shown | §1 The light is blue |',fixed)
        self.assertTrue(fixed.endswith('No complete match.'))
        self.assertEqual(evidence_chart(brief,fixed),fixed)
        self.assertEqual(evidence_chart(brief.replace("reference","section"),raw),raw)
        self.assertEqual(evidence_chart(brief.replace("D2","D3"),raw),raw)

    def test_arithmetic(self):
        self.assertEqual(review([], "0.1 + 0.2 = 0.3")["notes"],[])
        self.assertIn("gives 12",review([], "3 × 4 = 11")["notes"][0])
        self.assertTrue(review([], "2 / 0 = 3")["notes"])
        self.assertIsNone(review([], "`2 + 3 = 0`"))

    def test_short_references_must_match_exactly_one_page(self):
        from answer_checks import repair_citations
        turn=[{"role":"assistant","tool_calls":[{"id":"one","function":{"name":"deep_search"}}]},
              {"role":"tool","tool_call_id":"one"}]
        url = "https://www.a.example/release/?featured_on=weekly"
        def results(urls):
            turn[-1]["content"]=json.dumps({"hybrid_retrieval_findings":[
                {"url":u, "highly_relevant_excerpt":"Release is Friday"} for u in urls]})
        results([url])
        label = "【a.example/release/】"
        self.assertEqual(repair_citations(turn,label), "【"+url+"】")
        for literal in ("【i.example/release/】","【a.example/release/?id=3】","`"+label+"`"):
            self.assertEqual(repair_citations(turn,literal),literal)
        results([url,"https://a.example/release/"])
        self.assertEqual(repair_citations(turn,label),label)

    def test_event_review_only_checks_delivered_exports(self):
        def export(name, value):
            return [{"role":"assistant","tool_calls":[{"id":name,"function":{
                        "name":"generate_ppt","arguments":json.dumps({"sections":[{"body":value}]})}}]},
                    {"role":"tool","tool_call_id":name,"content":'{"file":"studio.pptx"}'}]
        turn = [{"role":"user","content":"Make a presentation for an open day on 14 June."}]
        turn += export("earlier","Adults only")
        turn += export("final","Live Q&A. Materials provided. Take home your artwork.")
        notes = review(turn,"Attached.")["notes"][0]
        self.assertIn("Q&A",notes)
        self.assertIn("supplies",notes)
        self.assertNotIn("age restrictions",notes)
        turn[0]["content"] += " Live Q&A. Materials provided. Take home your artwork."
        self.assertIsNone(review(turn,"Attached."))
        turn[-1]["content"]='{"error":"failed"}'
        self.assertNotIn("Q&A",review(turn,"Attached.")["notes"][0])

    def test_safe_corrections(self):
        from answer_checks import correct
        text="7 × 8 = 54\n\n```\n7 × 8 = 54\n```\n1 / 3 = 0.33"
        fixed,changes=correct([],text)
        self.assertEqual(fixed,text.replace("54","56",1))
        self.assertEqual(len(changes),1)
        turn=[{"role":"assistant","tool_calls":[{"id":"1","function":{"name":"fetch_webpage"}}]},
              {"role":"tool","tool_call_id":"1"}]
        answer="Studio tickets cost 24 dollars. [Tickets](https://tickets.example/)"
        for source,price in [("Studio tickets cost 34 dollars.","34"),("Studio tickets cost 34 dollars. Studio tickets cost 20 dollars.","24"),("VIP tickets cost 34 dollars.","24")]:
            turn[-1]["content"]=json.dumps({"url":"https://tickets.example/","content":source})
            self.assertEqual(correct(turn,answer)[0],answer.replace("24",price))

    def test_block_invented_services_before_export(self):
        from generation_styles import check_event
        with self.assertRaisesRegex(ValueError,"supplies"):
            check_event("Open day on 14 June",{"html_content":"<p>Materials provided.</p>"})
        check_event("Workshop with materials provided",{"html_content":"<p>Materials provided.</p>"})

    def test_facts_and_links(self):
        turn=[{"role":"assistant","tool_calls":[{"id":"one","function":{"name":"fetch_webpage"}}]},
              {"role":"tool","tool_call_id":"one","content":json.dumps({"url":"https://a.example/",
                 "content":"Rail passes cost 32 dollars in June."})}]
        self.assertFalse(review(turn,"Passes cost 32 dollars【https://a.example/】")["notes"])
        self.assertTrue(review(turn,"Passes cost 22 dollars [link](https://a.example/)")["notes"])
        self.assertFalse(review(turn,"Passes cost 32 dollars [link](https://a.example/). Two cost 64 dollars.")["notes"])
        self.assertTrue(review(turn,"https://other.example/")["notes"])
        self.assertTrue(review(turn,"Unrelated garden flowers bloom here. https://a.example/")["notes"])
