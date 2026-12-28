"""Local runtime and activity regressions. All provider and retrieval data are fixtures."""
import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from test_file_boundaries import config, local_test_client, main, unlock_client
from activity import Activity
from chat_runs import ChatRun
from tools import web_search


class ActivityTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(config, "CONVERSATIONS_DIR", Path(tmp)))
        main.conversations.clear()
        self.addCleanup(main.conversations.clear)

    def test_live_draft_split_escapes_and_redaction(self):
        from stream_activity import DraftProgress
        progress = DraftProgress("generate_app")
        raw = json.dumps({"files":[
            {"path":"src/a.js","content":'hello\n"secret code"\\n\nend'},
            {"content":"hidden source","path":"src/b.js"}]})
        events = [event for char in raw if (event := progress.feed(char))]
        self.assertIn("a.js  +3", events[-1]["draft"])
        self.assertIn("b.js  +1", events[-1]["draft"])
        for forbidden in ("hello", "secret code", "hidden source", "src/"):
            self.assertNotIn(forbidden, str(events))
        log = Activity()
        log.prepare("generate_app")
        log.progress(events[-1])
        self.assertIn("draft", log.snapshot()["steps"][0])
        self.assertNotIn("draft", log.finish("stopped")["steps"][0])
        flat = DraftProgress("generate_app").feed(json.dumps({"html":"<html>\nprivate game\n</html>"}))
        self.assertIn("index.html  +3",flat["draft"])
        self.assertNotIn("private",str(flat))

    def test_streamed_section_counts_do_not_reveal_text(self):
        from stream_activity import DraftProgress
        for name, data, count in [
            ("generate_ppt", {"sections":[{"heading":"private"},{"body":"hidden"}]}, "Section 2"),
            ("generate_excel", {"rows":[["private"],["hidden"],[4]]}, "Row 3"),
        ]:
            update = DraftProgress(name).feed(json.dumps(data))
            self.assertIn(count, update["draft"])
            self.assertNotIn("private", str(update))
            self.assertNotIn("hidden", str(update))

    def test_split_pdf_stream_and_resume_do_not_mutate_failed_step(self):
        from stream_activity import DraftProgress
        progress = DraftProgress("generate_pdf")
        data = json.dumps({"html_content":"<h2>Hidden title</h2><p>Private notes</p><p>More</p>"})
        events = [event for c in data if (event := progress.feed(c))]
        self.assertIn("2 paragraphs drafted",events[-1]["draft"])
        self.assertIn("Heading 1",events[-1]["draft"])
        self.assertNotIn("Private",str(events))
        log = Activity()
        log.prepare("generate_pdf")
        log.progress(events[-1])
        old = log.finish("failed")["steps"]
        resumed = Activity()
        resumed.steps = old.copy()
        resumed.prepare("generate_pdf")
        resumed.progress(events[0])
        self.assertEqual([s["status"] for s in resumed.steps],["failed","running"])
        self.assertNotIn("draft",old[0])

    async def test_model_silence_reports_wait_without_resetting_timeout(self):
        import stream_activity
        ws = SimpleNamespace(send_json=AsyncMock())
        progress = stream_activity.PdfStream(ws,"Planning the PDF")
        stopped = asyncio.Event()
        async def silent():
            try:
                await asyncio.Event().wait()
            finally:
                stopped.set()
        with patch.object(stream_activity,"WAIT_INTERVAL",.01):
            with self.assertRaises(TimeoutError):
                await progress.wait(silent(),.1)
        self.assertTrue(stopped.is_set())
        self.assertIn("Waiting for model data",str(ws.send_json.await_args_list))

    async def test_deep_search_tracks_actual_results_and_pages(self):
        events = []

        async def send(event):
            events.append(event)

        async def discover(query, limit, **kwargs):
            return {"results": [{"title": query, "href": "https://example.org/" + query}]}

        async def read(url, **kwargs):
            if url.endswith("/cloud"):
                return {"error": "blocked"}
            return {"content": "A report about storage equipment.", "url": url, "title": "Storage"}

        with patch.object(web_search, "execute", discover), patch.object(web_search, "fetch_webpage", read):
            result = await web_search.deep_search(["storage", "cloud"], websocket=SimpleNamespace(send_json=send))
        self.assertEqual([e["read"] for e in events if "read" in e], [0, 1, 1])
        self.assertTrue(events[-3]["ranking"])
        self.assertEqual(events[-2]["stage"], "Checking missing evidence")
        self.assertEqual(events[-1]["stage"],"Checking dates and comparing sources")
        log = Activity()
        log.start("deep_search", {"queries": ["storage", "cloud"]})
        for event in events:
            log.progress(event)
        log.result({"result": result})
        step = log.finish("done")["steps"][0]
        self.assertEqual(step["sources"], "Read 1 of 2 sources")
        self.assertEqual([q["result"] for q in step["queries"]], ["1 result"] * 2)

    async def test_cancelled_activity_saved_without_model_input_or_raw_code(self):
        ready = asyncio.Event()
        events = []

        async def send(event):
            events.append(json.loads(json.dumps(event)))

        async def slow(content, conversation, channel, mode):
            await channel.send_json({"type": "tool_start", "name": "run_code",
                                     "args": {"code": "NEVER_LOG_THIS"}})
            ready.set()
            await asyncio.Event().wait()

        run = ChatRun(SimpleNamespace(send_json=send), {"type": "message", "content": "test",
                      "conversation_id": "test"}, slow)
        run.start()
        await asyncio.wait_for(ready.wait(), timeout=3)
        await run.cancel()
        main.conversations.clear()
        messages = main.history.load("test")
        log = messages[-1]["activity"]
        self.assertEqual(log["status"], "stopped")
        self.assertEqual(log["steps"][0]["status"], "stopped")
        self.assertEqual(events[-1]["activity"]["steps"][0]["status"], "running")
        self.assertNotIn("activity", main.history.for_model(messages)[-1])
        self.assertNotIn("NEVER_LOG_THIS", json.dumps([events, log]))

    async def test_replacement_does_not_reuse_old_log(self):
        messages = main.history.prepare("edit", "message", "test")
        messages[-1]["activity"] = {"steps": [{"label": "previous"}]}
        main.history.save("edit", messages)
        run = ChatRun(SimpleNamespace(send_json=AsyncMock()), {"type": "regenerate",
                      "conversation_id": "edit"}, AsyncMock())
        run.start()
        await run.task
        self.assertNotIn("activity", run.draft[-1])
        self.assertIn("activity", main.history.load("edit")[-1])

    def test_errors_timeouts_retries_cached_and_redacted_results(self):
        with patch.object(config, "NEMOTRON_API_KEY", "sensitive-value"):
            log = Activity()
            log.start("run_code", {"language":"python", "code":"private"})
            log.result({"result":{"exit_code":1, "error":"private timed out"}})
            log.start("run_code", {})
            log.result({"result":{"exit_code":0, "error":"", "files":["abcdef012345_table.csv"]}})
            log.start("web_search", {"query":"sensitive-value https://example.org/path?token=private"})
            log.result({"result":{"results":[{"snippet":"private"}]}, "cached":True})
            log.start("generate_app", {})
            log.result({"result":{"file":"bundle.zip","source_lines":[{"path":"main.js","lines":12}]}})
            saved = log.finish("done")
        self.assertEqual(saved["steps"][0]["status"], "failed")
        self.assertTrue(saved["steps"][1]["retry"])
        self.assertEqual(saved["steps"][1]["details"], ["Exit code 0", "table.csv"])
        self.assertTrue(saved["steps"][2]["cached"])
        self.assertEqual(saved["steps"][3]["details"], ["bundle.zip", "main.js  +12"])
        self.assertNotIn("private", json.dumps(saved))
        self.assertNotIn("sensitive-value", json.dumps(saved))


class RuntimeTests(unittest.TestCase):
    def test_temporary_key_setup_rejects_bad_inputs_and_replacement(self):
        import agent
        with local_test_client() as client, patch.object(config, "NEMOTRON_API_KEY", ""), \
                patch.object(agent, "client", None), patch.object(agent, "provider_client") as create:
            key = "nvapi-" + "test" * 10
            self.assertEqual(client.post("/runtime-key", data={"key": key}).status_code, 401)
            unlock_client(client)
            self.assertEqual(client.post("/runtime-key", data={"key": key},
                                         headers={"Origin":"https://unrelated.example"}).status_code, 403)
            bad = client.post("/runtime-key", data={"key": "invalid-value"})
            self.assertEqual(bad.status_code, 400)
            self.assertNotIn("invalid-value", bad.text)
            create.assert_not_called()
            saved = client.post("/runtime-key", data={"key": key})
            self.assertEqual(saved.status_code, 200)
            self.assertNotIn(key, saved.text)
            self.assertNotIn(key, client.get("/api/runtime").text)
            self.assertEqual(client.post("/runtime-key", data={"key": key}).status_code, 409)
            create.assert_called_once_with(key)

    def test_runtime_requires_login_and_never_returns_a_key(self):
        with local_test_client() as client, patch.object(config, "NEMOTRON_API_KEY", "server-only-secret"):
            self.assertEqual(client.get("/api/runtime").status_code, 401)
            unlock_client(client)
            response = client.get("/api/runtime")
            self.assertTrue(response.json()["key_configured"])
            self.assertEqual(response.json()["modes"]["Balanced"]["temperature"], 0.5)
            self.assertNotIn("server-only-secret", response.text)
            self.assertEqual(response.headers["cache-control"], "no-store")

    def test_invalid_temperature_rejected_before_history_or_dispatch(self):
        with local_test_client() as client:
            unlock_client(client)
            with client.websocket_connect("ws://127.0.0.1/ws/chat") as ws:
                for value in (-1, 1.01, "1", True, float("nan"), [], {}):
                    ws.send_json({"type":"message", "conversation_id":"invalid", "content":"test",
                                  "temperature":value})
                    self.assertIn("Temperature", ws.receive_json()["message"])
