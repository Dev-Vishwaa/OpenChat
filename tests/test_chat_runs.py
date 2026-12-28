import asyncio
import json
from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, patch

from test_file_boundaries import config, local_test_client, main, unlock_client
import agent
import history
from chat_runs import ChatRun


class ReplacementRuns(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(config, "CONVERSATIONS_DIR", root / "chats"))
        history.conversations.clear()
        self.addCleanup(history.conversations.clear)
        self.ws = NS(send_json=AsyncMock())
        self.create = AsyncMock()
        client = NS(chat=NS(completions=NS(create=self.create)))
        self.enterContext(patch.object(agent, "client", client))
        self.original = [
            {"role": "system", "content": "rules"},
            {"role": "user", "content": "first", "run_ids": ["old"]},
            {"role": "assistant", "content": "answer"},
            {"role": "user", "content": "second"},
            {"role": "assistant", "content": "follow-up"},
        ]
        history.save("saved", self.original)
        self.path = config.CONVERSATIONS_DIR / "saved.json"
        self.before = self.path.read_bytes()

    def start(self, action):
        editing = action == "edit_message"
        request = {
            "conversation_id": "saved",
            "type": action,
            "message_id": self.original[1 if editing else 2]["id"],
            "content": "changed" if editing else None,
        }
        run = ChatRun(self.ws, request, agent.process_message)
        run.start()
        return run

    def assert_unchanged(self):
        self.assertEqual(history.load("saved"), json.loads(self.before))
        self.assertEqual(self.path.read_bytes(), self.before)
        history.conversations.clear()
        self.assertEqual(history.load("saved"), json.loads(self.before))
        self.assertNotIn("saved", history.active)

    async def test_quota_failure_preserves_both_replacements_before_dispatch(self):
        with patch.object(config, "TASK_CALL_LIMIT", 0):
            for action in ("regenerate", "edit_message"):
                with self.subTest(action=action), self.assertLogs("agent", "ERROR"):
                    await self.start(action).task
                    self.assertEqual(self.ws.send_json.await_args.args[0]["type"], "error")
                    self.assert_unchanged()
        self.create.assert_not_awaited()

    async def test_interrupted_stream_never_publishes_partial_replacement(self):
        started = asyncio.Event()

        class Stream:
            close = AsyncMock()

            async def __aiter__(self):
                yield NS(choices=[NS(delta=NS(content="partial", tool_calls=None))])
                started.set()
                await asyncio.Event().wait()

        self.create.return_value = Stream()
        run = self.start("edit_message")
        await asyncio.wait_for(started.wait(), timeout=3)
        self.assertEqual(history.load("saved"), json.loads(self.before))
        self.assertEqual(self.path.read_bytes(), self.before)
        await run.cancel()
        Stream.close.assert_awaited_once()
        self.assert_unchanged()

    async def test_empty_incomplete_and_interrupted_replies_keep_history(self):
        class Stream:
            close = AsyncMock()

            async def __aiter__(self):
                yield NS(choices=[NS(delta=NS(content=text, tool_calls=None), finish_reason=reason)])
                if reason is None and text == "disconnected":
                    raise ConnectionError("stream interrupted")
                yield NS(choices=[])

        for text, reason in (
            ("", "stop"),
            ("<think>unfinished</think>", "stop"),
            ("partial", "length"),
            ("partial", "content_filter"),
            ("partial", None),
            ("disconnected", None),
        ):
            self.create.return_value = Stream()
            with self.subTest(text=text, reason=reason), self.assertLogs("agent", "ERROR"):
                await self.start("regenerate").task
                self.assert_unchanged()

    async def test_failed_atomic_write_does_not_publish_the_draft(self):
        class Stream:
            close = AsyncMock()

            async def __aiter__(self):
                yield NS(choices=[NS(delta=NS(content="new answer", tool_calls=None), finish_reason="stop")])

        self.create.return_value = Stream()
        with patch.object(history, "write_json", side_effect=OSError("disk full")):
            await self.start("edit_message").task
        self.assertEqual(self.ws.send_json.await_args.args[0]["message"], "disk full")
        self.assert_unchanged()

    async def test_successful_edit_publishes_new_reply_and_keeps_rename(self):
        class Stream:
            close = AsyncMock()

            async def __aiter__(self):
                live = history.load("saved")
                live.insert(0, {"type": "title", "role": "system", "content": "Renamed"})
                history.save("saved", live)
                yield NS(choices=[NS(delta=NS(content="new answer", tool_calls=None), finish_reason="stop")])

        self.create.return_value = Stream()
        run = self.start("edit_message")
        await run.task
        self.assertEqual(self.ws.send_json.await_args.args[0]["type"], "done")
        self.assertEqual(self.create.await_args.kwargs["messages"][-1]["content"], "changed")
        saved = json.loads(self.path.read_bytes())
        self.assertEqual(history.load("saved"), saved)
        self.assertEqual([m["content"] for m in saved], ["Renamed", "rules", "changed", "new answer"])
        self.assertEqual(saved[2]["run_ids"], ["old", run.id])


class Conversations(unittest.TestCase):
    def setUp(self):
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.multiple(config, CONVERSATIONS_DIR=tmp, UPLOAD_DIR=tmp))
        self.client = self.enterContext(local_test_client())
        unlock_client(self.client)
        main.conversations.clear()

    def test_edit_regenerate_and_rename_survive_reload(self):
        messages = main.history.prepare("saved", "message", "first")
        messages.append({"role": "assistant", "content": "original"})
        main.history.save("saved", messages)
        user_id = messages[-2]["id"]
        self.client.put(
            "/api/conversations/saved", json={"title": "renamed"}
        ).raise_for_status()
        main.conversations.clear()
        restored = main.history.prepare("saved", "regenerate", None, messages[-1]["id"])
        self.assertEqual(restored[-1]["content"], "first")
        edited = main.history.prepare("saved", "edit_message", "changed", user_id)
        self.assertEqual(
            [m["content"] for m in edited if m["role"] == "user"], ["changed"]
        )
        self.assertEqual(edited[0]["content"], "renamed")
        self.assertNotIn("id", main.history.for_model(edited)[-1])

    def test_stop_saves_partial_and_releases_conversation(self):
        async def slow(content, conv, channel, mode):
            await channel.send_json({"type": "token", "content": "partial"})
            await asyncio.Event().wait()

        with (
            patch.object(main, "process_message", slow),
            self.client.websocket_connect("ws://127.0.0.1/ws/chat") as ws,
        ):
            ws.send_json(
                {
                    "type": "message",
                    "conversation_id": "stopped",
                    "content": "hello",
                    "run_id": "run1",
                }
            )
            self.assertEqual(ws.receive_json()["type"], "run_started")
            self.assertEqual(ws.receive_json()["content"], "partial")
            ws.send_json(
                {"type": "stop", "conversation_id": "stopped", "run_id": "run1"}
            )
            self.assertEqual(ws.receive_json()["type"], "stopped")
        data = self.client.get("/api/conversations/stopped").json()["messages"]
        self.assertTrue(data[-1]["interrupted"])
        self.assertEqual(data[-1]["content"], "partial")
        self.assertNotIn("stopped", main.history.active)

    def test_attachment_metadata_is_resolved_only_when_selected(self):
        with patch.object(
            main.file_reader,
            "execute",
            AsyncMock(return_value={"content": "file text"}),
        ):
            meta = self.client.post(
                "/api/upload", files={"file": ("notes.txt", b"text")}
            ).json()
        self.assertEqual(main.attachment_records([]), [])
        record = main.attachment_records([meta["file_id"]])[0]
        self.assertEqual(record["content"], "file text")
        with self.assertRaises(ValueError):
            main.attachment_records(["wrong"])
