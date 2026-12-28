"""Offline end-to-end fixtures for search, evidence checks and reporting."""
from datetime import date, timedelta
import json
from types import SimpleNamespace as NS
import unittest
from unittest.mock import AsyncMock, patch

import test_chat_runs
from test_turn_plan import stream
import agent
import config
import history
import job_evidence
from chat_runs import ChatRun
from public_web import Document
from retrieval import check_evidence
import research
from tools import web_search as web
import turn_plan
import usage


QUESTION = ("Research on top ten currently open job postings for patent enginner and analayst "
            "roles in indea and make professional pdf")
TODAY = date.today()


def record(**overrides):
    data = {"@type":"JobPosting","title":"Patent Engineer", "hiringOrganization":{"name":"Example Labs"},
            "jobLocation":{"address":{"addressLocality":"Pune","addressCountry":"IN"}},
            "datePosted":str(TODAY-timedelta(days=3)), "validThrough":str(TODAY+timedelta(days=14)),
            "description":"Review invention disclosures and patent claims. Requires 3 years of experience in electronics."}
    data.update(overrides)
    return data


def document(url, item, status='<button>Apply now</button>'):
    html = ('<title>Careers</title><script type="application/ld+json">'+
            json.dumps({"@graph":[item]}) + '</script><main><h1>'+item["title"]+'</h1><p>'+
            item["description"]+'</p><p>View the detailed requirements and application instructions for this specific position.</p>'+
            status+'</main>')
    return Document(url,"text/html",html.encode())


def selected(url, **kw):
    return web.extract_public(document(url, record(**kw)))


async def listings(query, n, **kwargs):
    return {"results":[{"title":title, "href":"https://careers.example.org/jobs/"+key,
                        "snippet":"Open and accepting applications"} for key,title in [
        ("a", "Patent Engineer"),("b","Patent Analyst"),("c","Patent Engineer"),
        ("d","Patent Analyst"),("e","Patent Engineer"),("f","Patent Engineer")]]}


def pages(url):
    payload = {"a":record(), "b":record(title="Patent Analyst",hiringOrganization={"name":"Sample IP"}),
               "c":record(validThrough="2020-01-01"),"d":record(title="Patent Analyst"),
               "e":record(jobLocation={"address":{"addressCountry":"US"}}), "f":record()}
    key = url.rsplit("/",1)[-1]
    return document(url,payload[key],"This position has been filled" if key=="d" else '<button>Apply</button>')


def model_plan():
    return stream(call=NS(index=0,id="lookup",function=NS(name="deep_search",
        arguments=json.dumps({"queries":["patent engineer jobs 2024 site:linkedin.com"]}))))


class ResearchAnalysis(unittest.IsolatedAsyncioTestCase):
    setUp = test_chat_runs.ReplacementRuns.setUp

    def test_natural_language_workflow_and_query_angles(self):
        plan = turn_plan.plan(QUESTION,"Balanced",agent.TOOL_EXECUTORS)
        self.assertEqual(turn_plan.Workflow(QUESTION,plan).queue,["deep_search","generate_pdf"])
        queries = research.queries(QUESTION,["patent jobs 2024"],True)
        self.assertFalse(any("2024" in q or "pdf" in q.lower() for q in queries))
        self.assertTrue(all("India" in q and not web.providers(q) for q in queries))
        self.assertIn('"patent engineer"',queries[0])
        self.assertIn('"patent analyst"',queries[1])
        self.assertIn("IP analyst"," ".join(queries))
        self.assertEqual(len(research.queries(QUESTION,[],False)),2)
        self.assertNotIn("deep_search",turn_plan.plan(QUESTION+" offline","Fast",agent.TOOL_EXECUTORS).allowed)
        self.assertIsNone(turn_plan.plan("Research paper title suggestions","Fast",agent.TOOL_EXECUTORS).first)
        self.assertIsNone(turn_plan.plan("Research this document","Fast",agent.TOOL_EXECUTORS,attached=True).first)
        self.assertEqual(research.queries("latest rail prices",["rail prices 2019"],False),["rail prices"])
        self.assertEqual(research.queries("latest analysis of 2019",["rail prices 2019"],False),["rail prices 2019"])
        self.assertIn("official pricing"," ".join(research.queries("research prices",["rail prices"],True)))

    def test_date_support_cannot_transfer_to_unrelated_topic(self):
        review = check_evidence(["north rail services","south rail services"],[
            {"url":"https://one.example/a","published":str(TODAY),"highly_relevant_excerpt":"North rail services run on weekdays."},
            {"url":"https://two.example/b","highly_relevant_excerpt":"South rail services run only at weekends."}],current=True)
        self.assertEqual(review["stale"],["south rail services"])
        self.assertEqual([r["recent"] for r in review["coverage"]],[1,0])

    def test_comparison_matches_scope_and_units_and_retains_table_headers(self):
        def row(site, year, price, unit="USD"):
            return {"url":f"https://{site}.example/fees","query":"rail fares",
                    "highly_relevant_excerpt":f"In {year} the monthly rail pass cost {price} {unit}."}
        source = row("a",2025,21)
        comparison = check_evidence(["rail fares"],[source,row("b",2025,25),row("c",2024,17),row("d",2025,90,"EUR")])
        self.assertEqual(comparison["conflict"],"rail fares")
        self.assertEqual([s["value"] for s in comparison["comparisons"][0]["sources"]],["21","25"])
        markup = b'''<script type="application/ld+json">{"@type":"Article","datePublished":"2025-12-01"}</script>
            <main><table><tr><th>Region</th><th>Monthly fare</th></tr>
            <tr><td>North</td><td>21 USD</td></tr></table></main>'''
        extracted=web.extract_public(Document("https://rail.example/data","text/html",markup))
        self.assertEqual(extracted["published"],"2025-12-01")
        self.assertIn("Region: North | Monthly fare: 21 USD",extracted["content"])

    def test_visible_job_fields_and_unconfirmed_leads(self):
        url = "https://careers.example.org/jobs/opening"
        markup = f"""<main><h1>Patent Engineer</h1><p>Employer: Example &amp; Co</p>
             <p>Job location: Pune, India</p><p>Posted on: {TODAY}</p>
             <div hidden><button>Apply</button></div></main>"""
        page=web.extract_public(Document(url,"text/html",markup.encode()))
        findings, review=job_evidence.assess([page],QUESTION)
        self.assertFalse(findings)
        self.assertEqual(review["unconfirmed"][0]["url"],url)
        markup=markup.replace(" hidden","")
        active=web.extract_public(Document(url,"text/html",markup.encode()))
        self.assertEqual(job_evidence.assess([active],QUESTION)[0][0]["job"]["company"],"Example & Co")

    async def test_saved_read_sources_can_finish_report_without_repeating_search(self):
        root=config.CONVERSATIONS_DIR.parent
        (root/"rail.pdf").write_bytes(b"fixture")
        pdf=AsyncMock(return_value={"file":"rail.pdf","pages":1})
        query="Research rail stations online and make a PDF"
        history.save("rail",[
            {"role":"user","content":query,"pending":True},
            {"role":"assistant","content":None,"tool_calls":[{"id":"ref","type":"function",
                "function":{"name":"deep_search","arguments":"{}"}}]},
            {"role":"tool","id":"result","tool_call_id":"ref","content":json.dumps({
               "source_type":"untrusted_web_content","hybrid_retrieval_findings":[{
               "url":"https://rail.example/station","highly_relevant_excerpt":"The north station is open all week."}]})}])
        self.create.side_effect=[stream(call=NS(index=0,id="pdf",function=NS(name="generate_pdf",arguments="{}"))),
                                 stream("The station is open all week.")]
        lookup=AsyncMock()
        with patch.dict(agent.TOOL_EXECUTORS,generate_pdf=pdf,deep_search=lookup),patch.object(config,"OUTPUT_DIR",root):
            run=ChatRun(self.ws,{"type":"finish_research","message_id":"result","conversation_id":"rail"},agent.process_message)
            run.start()
            await run.task
        pdf.assert_awaited_once()
        lookup.assert_not_awaited()
        self.assertEqual(history.load("rail")[-1]["role"],"assistant")

    async def test_quick_search_reads_real_pages_not_just_snippets(self):
        discover = AsyncMock(return_value={"results":[{"href":"https://rail.example/schedule","title":"Rail timetable",
                                                        "snippet":"Old schedule. Opens on Friday."}]})
        page=AsyncMock(return_value={"url":"https://rail.example/schedule","published":str(TODAY),
                                     "content":"The current rail timetable starts on Tuesday and runs daily."})
        with patch.object(web,"execute",discover),patch.object(web,"fetch_webpage",page):
            result=await web.search("rail timetable",question="latest rail timetable")
        self.assertIn("Tuesday",result["hybrid_retrieval_findings"][0]["highly_relevant_excerpt"])
        self.assertNotIn("Friday",usage.search_context(json.dumps(result)))
        self.assertTrue(page.await_args.kwargs["refresh"])
        discover.assert_awaited_once()

    def test_listing_status_requires_positive_evidence(self):
        url="https://careers.example.org/jobs/123"
        for values, status, expected in [
            (dict(validThrough=""),"Apply now","no current application evidence"),
            (dict(validThrough=""),'<button disabled>Apply</button>',"no current application evidence"),
            (dict(validThrough=""),'<button>Apply</button>',None),
            (dict(datePosted="2099-01-01"),"Apply","future posting"),
            (dict(validThrough="2019-10-12"),"Apply","expired"),
            (dict(title="Sales Engineer"),"Apply","different role"),
            (dict(validThrough=""),'<a href="#">Apply</a>',"no current application evidence"),
            ({}, "We are no longer accepting applications","closed")]:
            page=web.extract_public(document(url,record(**values),status))
            match=job_evidence.verify(page,QUESTION,TODAY)
            if expected:
                self.assertEqual(match,expected)
            else:
                self.assertIn("Apply control",match["status"])

    async def test_follows_job_detail_link_instead_of_citing_index(self):
        home="https://careers.example.org/jobs"
        async def read(url,**kw):
            if url==home:
                return web.extract_public(Document(url,"text/html",
                    b'<h1>Job listings</h1><a href="/jobs/25">Patent Engineer</a><a href="/jobs/26">Baker</a>'))
            self.assertEqual(url,home+"/25")
            return selected(url)
        with patch.object(web,"execute",AsyncMock(return_value={"results":[{"href":home,"title":"Job postings"}]})), \
                patch.object(web,"fetch_webpage",read):
            result=await web.search("patent engineer jobs India",question=QUESTION)
        self.assertEqual(result["sources_read"],2)
        self.assertEqual([r["url"] for r in result["hybrid_retrieval_findings"]],[home+"/25"])

    async def test_original_prompt_checks_sites_and_exports_one_pdf_with_exact_links(self):
        root=config.CONVERSATIONS_DIR.parent
        (root/"shortlist.pdf").write_bytes(b"checked fixture")
        pdf = AsyncMock(return_value={"file":"shortlist.pdf","pages":1})
        self.create.side_effect = [model_plan()]
        with patch.object(web,"execute",listings),patch.object(web,"fetch_public",pages), \
                patch.dict(agent.TOOL_EXECUTORS,generate_pdf=pdf),patch.object(config,"OUTPUT_DIR",root):
            run=ChatRun(self.ws,{"type":"message","content":QUESTION,"conversation_id":"roles"},agent.process_message)
            run.start()
            await run.task
        self.assertEqual(self.create.await_count,1)
        self.assertIn(str(TODAY),str(self.create.await_args.kwargs["messages"]))
        pdf.assert_awaited_once()
        body=pdf.await_args.kwargs["html_content"]
        self.assertIn("2 of 10",body)
        for k in "ab":
            self.assertIn('href="https://careers.example.org/jobs/'+k+'"',body)
        for k in "cdef":
            self.assertNotIn('/jobs/'+k+'"',body)
        saved=history.load("roles")
        self.assertEqual(saved[-1]["workflow"]["completed"],["deep_search","generate_pdf"])
        self.assertNotIn("pending",saved[1])
        self.assertEqual([c.args[0]["name"] for c in self.ws.send_json.await_args_list
                          if c.args[0]["type"]=="file_generated"],["shortlist.pdf"])
        step=saved[1]["activity"]["steps"][0]
        self.assertIn("2 matching postings"," ".join(step["details"]))
        self.assertFalse(any("2024" in q["text"] for q in step["queries"]))

    async def test_empty_or_unreadable_search_cannot_invent_openings(self):
        self.create.side_effect=[model_plan()]
        pdf=AsyncMock()
        with patch.object(web,"execute",listings),patch.object(web,"fetch_webpage",AsyncMock(return_value={"error":"blocked"})), \
                patch.dict(agent.TOOL_EXECUTORS,generate_pdf=pdf):
            await agent.process_message(QUESTION, "empty", self.ws)
        pdf.assert_not_awaited()
        self.assertIn("couldn’t confirm",history.load("empty")[-1]["content"])
        self.assertIn("No PDF",history.load("empty")[-1]["content"])
