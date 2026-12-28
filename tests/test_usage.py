import asyncio
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, patch
from types import SimpleNamespace as NS

from test_file_boundaries import config
import usage
import agent
from read_cache import ReadCache


class Accounting(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(
            patch.object(config, "CONVERSATIONS_DIR", root / "conversations")
        )
        agent.history.conversations.clear()

    def test_daily_totals_do_not_block_new_tasks(self):
        with closing(usage.connection()) as db, db:
            db.executemany("INSERT INTO calls VALUES(?,?,?,?,?,?,NULL,NULL,NULL,'completed')",
                           [(str(i), usage.today(), f"prior-{i}", "model" if i<60 else "tool",
                             "mock", 5000 if i<60 else 0) for i in range(160)])
        self.assertEqual(usage.model_room("next"), (config.TASK_TOKEN_LIMIT,config.TASK_CALL_LIMIT))
        usage.finish(usage.reserve("next","model","mock",100),"completed",(80,10,0))
        usage.finish(usage.reserve("next","tool","mock"),"completed")
        snap = usage.snapshot()
        self.assertEqual((snap["requests"],snap["tools"],snap["reserved_or_estimated"]),(61,101,300000))
        self.assertNotIn("call_limit",snap)
        self.assertNotIn("token_limit",snap)
        self.assertEqual(usage.model_room("next"), (config.TASK_TOKEN_LIMIT-90,config.TASK_CALL_LIMIT-1))

    def test_book_allowance_never_expands_an_explicit_limit_or_text_calls(self):
        with patch.multiple(config,TASK_CALL_LIMIT=1,BOOK_IMAGE_LIMIT=0):
            usage.finish(usage.reserve("custom","model","writing"),"completed")
            with self.assertRaises(usage.BudgetError):
                usage.reserve("custom","image","illustration",requested_images=7)
        with patch.multiple(config,TASK_CALL_LIMIT=1,BOOK_IMAGE_LIMIT=8):
            usage.finish(usage.reserve("standard","model","writing"),"completed")
            with self.assertRaises(usage.BudgetError):
                usage.reserve("standard","model","writing",requested_images=7)
            with self.assertRaises(usage.BudgetError):
                usage.reserve("standard","image","illustration",requested_images=1)
            for _ in range(8):
                usage.finish(usage.reserve("standard","image","illustration",requested_images=20),"completed")
            self.assertEqual(usage.model_room("standard")[1],0)
            with self.assertRaises(usage.BudgetError):
                usage.reserve("standard","image","illustration",requested_images=20)

    def test_concurrent_reservation_and_unknown_usage(self):
        with patch.object(config, "TASK_CALL_LIMIT", 2):

            def reserve(i):
                try:
                    return usage.reserve("shared-task", "model", "mock", 100)
                except usage.BudgetError:
                    return None

            with ThreadPoolExecutor(4) as executor:
                ids = [v for v in executor.map(reserve, range(4)) if v]
            self.assertEqual(len(ids), 2)
            usage.finish(ids[0], "completed", (12, 7, 3))
            snap = usage.snapshot()
            self.assertEqual(
                (
                    snap["input_tokens"],
                    snap["output_tokens"],
                    snap["reserved_or_estimated"],
                ),
                (12, 7, 100),
            )

    def test_context_keeps_latest_complete_group(self):
        msgs = [
            {"role": "system", "content": "rules"},
            {"role": "user", "content": "old" * 5000},
            {"role": "assistant", "content": "old answer"},
            {"role": "user", "content": "new"},
            {"role": "assistant", "content": None, "tool_calls": [{"id": "call"}]},
            {"role": "tool", "content": "evidence", "tool_call_id": "call"},
        ]
        result = usage.fit_context(msgs, [], 2200)
        self.assertEqual(
            [m["role"] for m in result], ["system", "user", "assistant", "tool"]
        )
        self.assertEqual(result[-1]["tool_call_id"], "call")

    def test_normal_model_stream_is_accounted_and_closed(self):
        class Stream:
            closed = False

            async def close(self):
                self.closed = True

            async def __aiter__(self):
                yield NS(
                    choices=[NS(delta=NS(content="answer", tool_calls=None), finish_reason="stop")],
                    usage=None,
                )
                yield NS(
                    choices=[],
                    usage=NS(
                        prompt_tokens=20,
                        completion_tokens=4,
                        completion_tokens_details=None,
                    ),
                )

        stream = Stream()
        create = AsyncMock(return_value=stream)
        ws = NS(id="sample", send_json=AsyncMock())
        with patch.object(agent, "client", NS(chat=NS(completions=NS(create=create)))):
            asyncio.run(agent.process_message("question", "mode-test", ws, mode="Fast"))
        self.assertTrue(stream.closed)
        self.assertEqual(create.await_args.kwargs["max_tokens"], 1024)
        self.assertEqual(usage.snapshot()["output_tokens"], 4)
        self.assertEqual(agent.history.load("mode-test")[-1]["content"], "answer")

    def test_silent_eof_preserves_interrupted_answer_and_skips_partial_tool(self):
        class Stream:
            close = AsyncMock()

            async def __aiter__(self):
                yield NS(choices=[NS(delta=delta, finish_reason=None)])

        call = NS(index=0, id="code", function=NS(name="run_code", arguments="{}"))
        execute = AsyncMock()
        client = NS(chat=NS(completions=NS(create=AsyncMock(return_value=Stream()))))
        with patch.object(agent, "client", client), patch.dict(agent.TOOL_EXECUTORS, run_code=execute):
            for i, calls in enumerate((None, [call])):
                delta = NS(content="partial", tool_calls=calls)
                ws = NS(id=f"incomplete-{i}", send_json=AsyncMock())
                with self.assertLogs("agent", "ERROR"):
                    asyncio.run(agent.process_message("test", ws.id, ws))
                self.assertEqual(ws.send_json.await_args.args[0]["type"], "error")
                saved = agent.history.load(ws.id)
                if calls:
                    self.assertEqual(saved[-1]["role"], "user")
                else:
                    self.assertTrue(saved[-1]["interrupted"])
                    self.assertEqual(saved[-1]["content"], "partial")
        execute.assert_not_awaited()
        self.assertEqual(usage.snapshot()["errors"], 2)

    def test_code_exit_status_and_empty_error_in_usage_ledger(self):
        class Stream:
            def __init__(self, delta):
                self.delta = delta

            async def close(self):
                pass

            async def __aiter__(self):
                reason = "tool_calls" if self.delta.tool_calls else "stop"
                yield NS(choices=[NS(delta=self.delta, finish_reason=reason)])

        call = NS(index=0, id="code", function=NS(name="run_code", arguments="{}"))
        tool = Stream(NS(content=None, tool_calls=[call]))
        answer = Stream(NS(content="Finished", tool_calls=None))
        create = AsyncMock(side_effect=[tool, answer] * 3)
        client = NS(chat=NS(completions=NS(create=create)))
        execute = AsyncMock(side_effect=[
            {"output": "ok", "error": "", "exit_code": 0, "files": []},
            {"output": "", "error": "failure", "exit_code": 1},
            {"output": "", "error": "", "exit_code": 1},
        ])
        with patch.object(agent, "client", client), patch.dict(agent.TOOL_EXECUTORS, run_code=execute):
            for i in range(3):
                ws = NS(id=f"job-{i}", send_json=AsyncMock())
                asyncio.run(agent.process_message("Run code", ws.id, ws, mode="Fast"))
                self.assertEqual(ws.send_json.await_args.args[0]["type"], "done")
                self.assertEqual(usage.snapshot()["tools"], i + 1)
                self.assertEqual(usage.snapshot()["errors"], i)

    def test_cache_expiry(self):
        cache = ReadCache(1, 10)
        with patch("read_cache.time.monotonic", return_value=1):
            cache.put("a", 1)
            cache.put("b", 2)
            self.assertIsNone(cache.get("a"))
            self.assertEqual(cache.get("b"), 2)
        with patch("read_cache.time.monotonic", return_value=12):
            self.assertIsNone(cache.get("b"))
