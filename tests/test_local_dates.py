"""Calendar boundaries and real prompt assembly using an offline provider fixture."""
from datetime import date, datetime, timezone
import json
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, patch
import unittest

import test_chat_runs
from test_turn_plan import stream
import agent
import config
import history
import local_dates
import research
import usage


class LocalDateTests(unittest.IsolatedAsyncioTestCase):
    setUp = test_chat_runs.ReplacementRuns.setUp

    def test_calendar_references(self):
        with patch.object(local_dates, "today", return_value=date(2024,3,1)):
            hint = local_dates.guidance("Yesterday, last month and next week")
            self.assertIn("Friday, March 1, 2024 (2024-03-01)",hint)
            self.assertIn("Yesterday means 2024-02-29",hint)
            self.assertIn("Last month means 2024-02-01 through 2024-02-29",hint)
            self.assertIn("Next week means 2024-03-04 through 2024-03-10",hint)
        self.assertEqual(local_dates.period("next month",date(2025,12,31)),
                         (date(2026,1,1),date(2026,1,31)))
        self.assertEqual(local_dates.references("openings in the past 7 days",date(2027,1,2)),
                         {"past 7 days":(date(2026,12,27),date(2027,1,2))})

    async def test_normal_chat_and_document_prompt_refresh_across_midnight(self):
        self.create.side_effect=[stream("Fine."),stream("Ready.")]
        base = config.SYSTEM_PROMPT
        with patch.object(local_dates,"today",return_value=date(2026,12,31)):
            await agent.process_message("What's the date today?", "saved", self.ws)
        with patch.object(local_dates,"today",return_value=date(2027,1,1)):
            await agent.process_message("Prepare a PDF for tomorrow", "saved", self.ws)
            self.assertEqual(usage.today(),datetime.now(timezone.utc).date().isoformat())
        first, second = [args.kwargs["messages"][0]["content"] for args in self.create.await_args_list]
        self.assertIn("Thursday, December 31, 2026 (2026-12-31)",first)
        self.assertIn("Friday, January 1, 2027 (2027-01-01)",second)
        self.assertIn("Tomorrow means 2027-01-02",second)
        self.assertNotIn("2026-12-31",second)
        self.assertEqual(base,config.SYSTEM_PROMPT)
        self.assertNotIn("2027-01-01",json.dumps(history.load("saved")))

    async def test_date_refreshed_between_lookup_and_answer(self):
        current = [date(2026,12,31)]
        async def lookup(**kwargs):
            current[0] = date(2027,1,1)
            return {"source_type":"untrusted_web_content","hybrid_retrieval_findings":[
                {"url":"https://rail.example/hours","highly_relevant_excerpt":"Rail stations operate until midnight."}]}
        tool=NS(index=0,id="hours",function=NS(name="web_search",arguments='{"query":"rail hours 2024"}'))
        self.create.side_effect=[stream(call=tool), stream("Until midnight.")]
        search=AsyncMock(side_effect=lookup)
        with patch.object(local_dates,"today",side_effect=lambda:current[0]), patch.dict(agent.TOOL_EXECUTORS,web_search=search):
            await agent.process_message("/search current rail hours","station",self.ws)
        self.assertEqual(search.await_args.kwargs["query"],"rail hours")
        first,second=[args.kwargs["messages"][0]["content"] for args in self.create.await_args_list]
        self.assertIn("2026-12-31",first)
        self.assertIn("2027-01-01",second)
        self.assertNotIn("2026-12-31",second)

    def test_relative_year_and_user_specified_history(self):
        with patch.object(local_dates,"today",return_value=date(2027,1,1)):
            self.assertEqual(research.queries("last year rail fares",["rail fares 2024"],False),["rail fares 2026"])
            self.assertEqual(research.queries("yesterday rail fares",["rail fares 2026"],False),["rail fares 2026"])
            self.assertEqual(research.queries("Compare 2024 and current fares",["2024 fares"],False),["2024 fares"])
            self.assertEqual(research.queries("next year rail fares",["rail fares"],False),["rail fares 2028"])

    async def test_undated_worldwide_followup_filters_years_before_log_and_dispatch(self):
        import job_evidence
        from chat_runs import ChatRun
        history.save("openings", [
            {"role":"user","content":"Find current job postings for patent engineer and analyst roles in India"},
            {"role":"assistant","content":"Here are the India results."}])
        prompt="why just india search world wide /deep_search"
        bad = ["patent engineer job openings worldwide 2024 2025",
               "patent analyst job openings worldwide 2024 2025"]
        tool=NS(index=0,id="roles",function=NS(name="deep_search",arguments=json.dumps({"queries":bad})))
        self.create.side_effect=[stream(call=tool),stream("No matching openings were confirmed.")]
        search=AsyncMock(return_value={"hybrid_retrieval_findings":[],"tree_data":[]})
        with patch.object(local_dates,"today",return_value=date(2026,12,24)), \
                patch.dict(agent.TOOL_EXECUTORS,deep_search=search):
            run = ChatRun(self.ws,{"type":"message","conversation_id":"openings","content":prompt},agent.process_message)
            run.start()
            await run.task
        first = self.create.await_args_list[0].kwargs
        self.assertIn("Thursday, December 24, 2026 (2026-12-24)",first["messages"][0]["content"])
        self.assertEqual(first["tool_choice"]["function"]["name"],"deep_search")
        sent=search.await_args.kwargs["queries"]
        self.assertEqual(sent[:2],[q.removesuffix(" 2024 2025") for q in bad])
        saved=history.load("openings")
        logged=next(m for m in saved if m.get("activity"))["activity"]["steps"][0]["queries"]
        self.assertEqual([q["text"] for q in logged],sent)
        self.assertNotRegex(str(logged),r"2024|2025")
        self.assertEqual(job_evidence.scope(research.search_context(prompt,saved[:2])),(["engineer","analyst"],""))
        self.assertNotIn("2024",str(self.create.await_args.kwargs["messages"]))

    def test_implicit_recency_needs_no_magic_words(self):
        with patch.object(local_dates,"today",return_value=date(2026,12,24)):
            for deep in (False,True):
                for term in ("2024 2025","2024-2025","after:2025-01-01",'"2024"'):
                    cleaned=research.queries("look worldwide",["vacancies "+term],deep)
                    self.assertEqual(cleaned[0],"vacancies")
                self.assertEqual(research.queries("find reports for 2025",["2025 reports"],deep)[0],"2025 reports")

    def test_domains_and_historical_followups_in_both_modes(self):
        with patch.object(local_dates,"today",return_value=date(2026,12,24)):
            for question, q, age, angle in [
                ("compare prices","electric scooter pricing 2024",30,"official pricing"),
                ("latest software releases","browser release 2025-07-01",90,"official release notes"),
                ("rail news","rail news 2024 2025",7,"original announcement"),
                ("What changed today?","downtown events after:2025-09-14",1,"official data")]:
                self.assertEqual(research.recency_days(question),age)
                for deep in (False,True):
                    planned = research.queries(question,[q],deep)
                    self.assertNotRegex(" ".join(planned),"2024|2025")
                    if deep:
                        self.assertIn(angle," ".join(planned))
            previous=[{"role":"user","content":"Compare 2024 rail prices"},
                      {"role":"assistant","content":"An alternative estimate for 2025."}]
            past=research.search_context("What about France?",previous)
            current=research.search_context("What about France today?",previous)
            self.assertEqual(research.queries(past,["France rail prices 2024 2025"],False),["France rail prices 2024"])
            self.assertEqual(research.queries(current,["France rail prices 2024 2025"],False),["France rail prices"])
