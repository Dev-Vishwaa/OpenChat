"""Offline tests for tool routing, duplicate work and safe continuation."""
import json
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, patch
import unittest

from test_chat_runs import ReplacementRuns as _Fixture
from test_file_boundaries import config
import agent
import history
import turn_plan
from chat_runs import ChatRun


def stream(text=None, call=None):
    class Stream:
        async def close(self): pass
        async def __aiter__(self):
            yield NS(choices=[NS(delta=NS(content=text,tool_calls=[call] if call else None),
                                finish_reason="tool_calls" if call else "stop")])
    return Stream()


class Routing(unittest.IsolatedAsyncioTestCase):
    setUp = _Fixture.setUp

    def plan(self, text, mode="Balanced", **args):
        return turn_plan.plan(text,mode,agent.TOOL_EXECUTORS,**args)

    def test_explicit_commands_simple_chat_and_ambiguous_requests(self):
        self.assertFalse(self.plan("Hello!").allowed)
        self.assertEqual(self.plan("Create a presentation for the workshop",formats=["generate_ppt"]).first,"generate_ppt")
        self.assertEqual(self.plan("Search for studio hours").first,"web_search")
        self.assertEqual(self.plan("Do deep research on pottery").first,"deep_search")
        self.assertIsNone(self.plan("Explain deep search").first)
        self.assertNotIn("generate_doc",self.plan("Review this Word document",attached=True).allowed)
        self.assertIsNone(self.plan("Create a PDF and spreadsheet",formats=["generate_excel","generate_pdf"]).first)
        self.assertIsNone(self.plan("Make a guide to PDF editing",formats=["generate_pdf"]).first)
        self.assertEqual(self.plan("/docx Studio",forced="generate_doc").first,"generate_doc")

    def test_depth_and_private_constraints(self):
        self.assertEqual(self.plan("Compare two estimates").depth,"careful")
        self.assertEqual(self.plan("Compare two estimates","Fast").depth,"standard")
        self.assertNotIn("deep_search",self.plan("Compare both reports without browsing").allowed)
        self.assertNotIn("web_search",self.plan("Only use the attached file").allowed)
        with self.assertRaises(ValueError):
            self.plan("/search Do not search the internet",forced="web_search")

    def test_pdf_style_constraints_do_not_disable_long_form_writing(self):
        for rule in ("No recaps.", "Avoid repeated headings.", "Do not reveal the ending early.",
                     "Never repeat a scene.", "Without pictures."):
            with self.subTest(rule=rule):
                self.assertEqual(self.plan("Create one illustrated PDF in eight chapters. "+rule,
                                           formats=["generate_pdf"]).first,"generate_pdf")
        for brief in ("Write a story without a PDF.", "Create a PDF template. Do not generate a file.",
                      "Create a guide to PDF editing.", "Write an outline. No PDF yet."):
            self.assertIsNone(self.plan(brief,formats=["generate_pdf"]).first)

    def test_join_partial_sentences_and_code(self):
        self.assertEqual(turn_plan.join_continuation("Call on Satur","day."),"Call on Saturday.")
        self.assertEqual(turn_plan.join_continuation("Print the list of books","the list of books and maps."),"Print the list of books and maps.")
        self.assertEqual(turn_plan.join_continuation("code\n","    body"),"code\n    body")
        with self.assertRaises(ValueError):
            turn_plan.join_continuation("No change","No change")

    async def test_ultra_routing_and_custom_override(self):
        ultra = "nvidia/nemotron-3-ultra-550b-a55b"
        with patch.object(config, "NEMOTRON_MODEL", ultra):
            for i, (text, mode, expected) in enumerate([
                ("Hello", "Precise", False),
                ("Compare these estimates", "Fast", False),
                ("Compare these estimates", "Balanced", True),
                ("Create a Word document about painting", "Precise", False),
            ]):
                with self.subTest(text=text, mode=mode):
                    self.create.return_value = stream("Ready.")
                    await agent.process_message(text, f"ultra{i}", self.ws, mode)
                    args = self.create.await_args.kwargs
                    self.assertEqual(args["model"], ultra)
                    self.assertEqual(args["extra_body"], {"chat_template_kwargs": {"enable_thinking": expected}})
                    self.assertLessEqual(args["max_tokens"], agent.usage.MODES[mode]["output"])
        with patch.object(config, "NEMOTRON_MODEL", "local/other"):
            self.create.return_value = stream("Ready.")
            await agent.process_message("Compare these estimates", "override", self.ws)
            self.assertEqual(self.create.await_args.kwargs["model"], "local/other")
            self.assertNotIn("extra_body", self.create.await_args.kwargs)

    async def test_duplicate_completed_generation_runs_once(self):
        call = NS(index=0,id="one",function=NS(name="generate_doc",arguments='{"title":"Studio"}'))
        repeated = NS(index=0,id="two",function=call.function)
        self.create.side_effect=[stream(call=call),stream(call=repeated),stream("Ready.")]
        generate=AsyncMock(return_value={"file":"studio.docx"})
        with patch.dict(agent.TOOL_EXECUTORS,generate_doc=generate):
            await agent.process_message("Create a Word document about the studio","studio",self.ws)
        generate.assert_awaited_once()
        self.assertEqual([t["function"]["name"] for t in self.create.await_args_list[0].kwargs["tools"]],["generate_doc"])

    async def test_offline_blocks_unoffered_tool_even_if_model_requests_it(self):
        call = NS(index=0,id="one",function=NS(name="web_search",arguments='{"query":"private"}'))
        self.create.return_value = stream(call=call)
        web=AsyncMock()
        with patch.dict(agent.TOOL_EXECUTORS,web_search=web), self.assertLogs("agent","ERROR"):
            await agent.process_message("Only use the attached file","private",self.ws)
        web.assert_not_awaited()

    async def test_failed_continuation_keeps_original_with_tool_results(self):
        history.save("c",[{"role":"user","content":"Prepare a PDF"},
            {"role":"assistant","content":None,"tool_calls":[{"id":"built","type":"function",
             "function":{"name":"generate_pdf","arguments":"{}"}}]},
            {"role":"tool","tool_call_id":"built","content":json.dumps({"file":"x.pdf"})},
            {"role":"assistant","id":"last","content":"Printed text.","interrupted":True}])
        before = (config.CONVERSATIONS_DIR/"c.json").read_bytes()
        self.create.return_value=stream("Printed text.")
        req={"type":"continue_reply","message_id":"last","conversation_id":"c"}
        run=ChatRun(self.ws,req,agent.process_message)
        with self.assertLogs("agent","ERROR"):
            run.start()
            await run.task
        self.assertEqual((config.CONVERSATIONS_DIR/"c.json").read_bytes(),before)
        self.assertNotIn("tools",self.create.await_args.kwargs)
        self.assertTrue(any(m["role"]=="tool" for m in self.create.await_args.kwargs["messages"]))
        with self.assertRaises(ValueError):
            history.prepare("c","continue_reply",None,"stale")

del _Fixture
