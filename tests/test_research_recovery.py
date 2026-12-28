"""Offline regression cases for the handoff from retrieval to the final answer."""
import json
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, patch
import unittest

from test_chat_runs import ReplacementRuns as _Fixture
from test_turn_plan import stream
from test_file_boundaries import config
import agent
import history
import usage
from chat_runs import ChatRun


def evidence():
    return {
        "source_type": "untrusted_web_content",
        "hybrid_retrieval_findings": [
            {"title": "Rail timetable", "url": f"https://rail.example/{n}",
             "query": "train schedule", "passage": 1,
             "highly_relevant_excerpt": "Station information. " * 42 + "Train schedule starts Friday."}
            for n in range(8)
        ],
        "tree_data": [{"query":"train schedule", "results":[{"title":"extra "*1200}]}],
        "sources_read": 5, "sources_selected": 12,
    }


class ResearchRecovery(unittest.IsolatedAsyncioTestCase):
    setUp = _Fixture.setUp

    def setup_search(self):
        call = NS(index=0, id="research", function=NS(name="deep_search",
                  arguments=json.dumps({"queries":["train schedule"]})))
        self.create.side_effect = [stream(call=call), stream("The train starts Friday.")]
        executor = AsyncMock(return_value=evidence())
        self.enterContext(patch.dict(agent.TOOL_EXECUTORS, deep_search=executor))
        return executor

    async def test_provider_outage_message_and_lightning_model(self):
        import httpx
        from openai import BadRequestError
        detail = "Function id 'private-id': DEGRADED function cannot be invoked"
        failure = BadRequestError(detail, response=httpx.Response(400,
            request=httpx.Request("POST", "https://model.example/")), body={"detail":detail})
        self.create.side_effect = failure
        with patch.object(config, "NEMOTRON_MODEL", "nvidia/nemotron-3.5-lightning-30b-a3b"), \
             self.assertLogs("agent","ERROR") as logs:
            await agent.process_message("/deepsearch train schedule", "rail", self.ws)
        self.assertEqual(self.create.await_count, 1)
        self.assertEqual(self.create.await_args.kwargs["model"], "nvidia/nemotron-3.5-lightning-30b-a3b")
        self.assertNotIn("extra_body", self.create.await_args.kwargs)
        message = self.ws.send_json.await_args.args[0]["message"]
        self.assertIn("temporarily unavailable", message)
        self.assertNotIn("private-id", message + str(logs.output))
        self.assertFalse(agent.provider_degraded(NS(status_code=400,body={"detail":"Invalid parameter"})))

    async def test_answer_fits_remaining_task_allowance(self):
        self.setup_search()
        with patch.object(config, "TASK_TOKEN_LIMIT", 30500):
            await agent.process_message("/deepsearch train schedule", "rail", self.ws)
            self.assertEqual(self.create.await_count, 2)
            self.assertEqual(self.ws.send_json.await_args.args[0]["type"], "done")
            self.assertNotIn("tools", self.create.await_args.kwargs)
            sent = self.create.await_args.kwargs["messages"][-1]["content"]
            self.assertNotIn("tree_data", sent)
            self.assertIn("Train schedule starts Friday", sent)
            self.assertLessEqual(usage.snapshot()["reserved_or_estimated"], config.TASK_TOKEN_LIMIT)
            self.assertIn("tree_data", history.load("rail")[-2]["content"])

    async def test_final_call_in_task_reserved_for_answer(self):
        self.setup_search()
        with patch.object(config, "TASK_CALL_LIMIT", 2):
            await agent.process_message("/deepsearch train schedule", "rail", self.ws)
        self.assertEqual(self.create.await_count, 2)
        self.assertNotIn("tools", self.create.await_args.kwargs)
        self.assertEqual(usage.snapshot()["requests"], 2)

    async def test_resume_after_call_cap_no_research_repeat(self):
        lookup = self.setup_search()
        with patch.object(config, "TASK_CALL_LIMIT", 1), self.assertLogs("agent", "ERROR"):
            run = ChatRun(self.ws, {"type":"message","conversation_id":"rail",
                "content":"/deepsearch train schedule"}, agent.process_message)
            run.start()
            await run.task
            self.assertTrue(self.ws.send_json.await_args.args[0]["saved_sources"])
            saved = history.load("rail")
            self.assertEqual(saved[-1]["role"], "tool")
            self.assertEqual(self.create.await_count, 1)
            request = {"type":"finish_research", "conversation_id":"rail", "message_id":saved[-1]["id"]}
            retry = ChatRun(self.ws, request, agent.process_message)
            with patch.object(config, "TASK_CALL_LIMIT", 0):
                retry.start()
                await retry.task
            self.assertEqual(self.create.await_count, 1)
            self.assertEqual(history.load("rail"), saved)
        with self.assertRaises(ValueError):
            history.prepare("rail", "finish_research", None, "stale")
        again = ChatRun(self.ws, request, agent.process_message)
        again.start()
        await again.task
        self.assertEqual(history.load("rail")[-1]["content"], "The train starts Friday.")
        self.assertEqual(self.create.await_count, 2)
        self.assertNotIn("tools", self.create.await_args.kwargs)
        self.assertIn("https://rail.example/", self.create.await_args.kwargs["messages"][-1]["content"])
        lookup.assert_awaited_once()
        with self.assertRaises(ValueError):
            history.prepare("rail", "finish_research", None, request["message_id"])

    async def test_unrelated_tool_cannot_resume_old_results(self):
        history.save("rail", [
            {"role":"user", "content":"Look up trains"},
            {"role":"assistant", "tool_calls":[{"id":"old","function":{"name":"deep_search"}}]},
            {"role":"tool", "tool_call_id":"old", "content":json.dumps(evidence())},
            {"role":"user", "content":"Build a document"},
            {"role":"assistant", "tool_calls":[{"id":"other","function":{"name":"generate_doc"}}]},
            {"role":"tool", "tool_call_id":"other", "id":"new", "content":json.dumps(evidence())},
        ])
        with self.assertRaises(ValueError):
            history.prepare("rail","finish_research",None,"new")


del _Fixture
