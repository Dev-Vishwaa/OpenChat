import json
import unittest
from unittest.mock import AsyncMock, patch
from types import SimpleNamespace as NS
from test_turn_plan import stream
from test_chat_runs import ReplacementRuns as _Fixture
import usage, agent


class Savings(unittest.IsolatedAsyncioTestCase):
    setUp = _Fixture.setUp

    def test_final_budget_protection(self):
        plan=usage.budget_plan(usage.MODES["Balanced"],18000,3,1)
        self.assertEqual(plan["expected_calls"],2)
        self.assertEqual(plan["limit"]+plan["reserved_for_answer"],18000)
        self.assertTrue(usage.budget_plan(usage.MODES["Balanced"],60000,1,0,optional=True)["final_only"])
        self.assertFalse(usage.budget_plan(usage.MODES["Balanced"],60000,1,1)["final_only"])

    async def test_export_can_use_spare_room_without_spending_the_answer_reserve(self):
        from test_file_boundaries import config
        self.enterContext(patch.object(config,"NEMOTRON_MODEL",config.NEMOTRON_LIGHTNING))
        for i,(units,cap) in enumerate(((20237,16384),(15500,16384),(20237,3200),(12819,16384))):
            with self.subTest(units=units,cap=cap), patch.object(config,"MAX_TOKENS",cap), \
                    patch.object(usage,"model_room",return_value=(units,2)):
                self.create.return_value=stream("Done")
                await agent.process_message("/pdf Create a one-page PDF about plants",str(i),self.ws)
                opts=self.create.await_args.kwargs
                self.assertEqual(opts["extra_body"],{"chat_template_kwargs":{"enable_thinking":False}})
                cost=usage.estimate(opts["messages"])+usage.estimate(opts["tools"])+opts["max_tokens"]
                self.assertLessEqual(cost,units-units//3)
                self.assertLessEqual(opts["max_tokens"],cap)
                if i==0:
                    self.assertEqual(opts["max_tokens"],6144)
        self.create.return_value=stream("Hi")
        await agent.process_message("hello","normal",self.ws)
        self.assertEqual(self.create.await_args.kwargs["max_tokens"],3072)
        self.assertNotIn("extra_body",self.create.await_args.kwargs)

    async def test_final_non_search_request_has_no_optional_tools(self):
        from test_file_boundaries import config
        call=NS(index=0,id="a",function=NS(name="run_code",arguments='{"code":"print(1)"}'))
        self.create.side_effect=[stream(call=call),stream("One.")]
        with patch.dict(agent.TOOL_EXECUTORS,run_code=AsyncMock(return_value={"output":"1"})),patch.object(config,"TASK_CALL_LIMIT",2):
            await agent.process_message("/code Print one","last",self.ws)
        self.assertNotIn("tools",self.create.await_args.kwargs)
        self.assertEqual(self.create.await_count,2)

    def test_old_history_compact(self):
        msgs=[{"role":"user","content":"make a file"},
              {"role":"assistant","tool_calls":[{"id":"1"}]},
              {"role":"tool","tool_call_id":"1","content":json.dumps({"file":"x.pdf","body":"w"*10000})},
              {"role":"assistant","content":"Finished."},{"role":"user","content":"edit it"}]
        compact=usage.fit_context(msgs,[],4000)
        self.assertEqual(len(compact),3)
        self.assertIn("x.pdf",compact[1]["content"])
        self.assertGreater(len(msgs[2]["content"]),10000)

    async def test_identical_queries_share_results(self):
        def search(id,q):
            return stream(call=NS(index=0,id=id,function=NS(name="web_search",arguments=json.dumps({"query":q}))))
        self.create.side_effect=[search("a","Rail hours"),search("b"," rail   HOURS "),stream("No confirmed sources.")]
        lookup=AsyncMock(return_value={"results":[]})
        with patch.dict(agent.TOOL_EXECUTORS,web_search=lookup):
            await agent.process_message("/search rail hours","test",self.ws)
        lookup.assert_awaited_once()
        self.assertNotIn("tools",self.create.await_args.kwargs)
        self.assertEqual(agent.history.load("test")[-1]["metrics"]["reused"],1)

del _Fixture
