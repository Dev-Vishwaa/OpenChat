"""Controls must stop only work owned by the current OpenChat instance."""
import asyncio
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

from test_file_boundaries import config, local_test_client, main, unlock_client
from chat_runs import ChatRun
import history
from power import Power


class PowerEndpoint(unittest.TestCase):
    def test_authenticated_local_post_only(self):
        with local_test_client() as client, patch.object(main, "power", Power()):
            for action in ("stop-all", "shutdown"):
                self.assertEqual(client.post("/api/power/"+action).status_code, 401)
            unlock_client(client)
            for action in ("stop-all", "shutdown"):
                path = "/api/power/"+action
                self.assertEqual(client.post(path, headers={"Origin":"http://localhost:9999"}).status_code, 403)
                self.assertNotEqual(client.get(path).status_code, 200)
            self.assertEqual(client.post("/api/power/unknown").status_code, 404)
            self.assertEqual(client.post("/api/power/shutdown").status_code, 409)
            self.assertEqual(client.post("/api/power/stop-all").json()["tasks"], 0)
            shutdown = Mock()
            with patch.object(main.app.state, "request_exit", shutdown, create=True):
                self.assertTrue(client.post("/api/power/shutdown").json()["shutdown"])
                self.assertEqual(client.post("/api/power/shutdown").status_code, 409)
                shutdown.assert_called_once_with()


class PowerTasks(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.power = Power()
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.multiple(config, CONVERSATIONS_DIR=folder/"chats", UPLOAD_DIR=folder))
        self.enterContext(patch.dict(history.conversations, clear=True))
        self.enterContext(patch.dict(history.active, clear=True))

    async def test_stop_runs_across_tabs_then_allow_new_work(self):
        async def process(_, cid, run, mode):
            await run.send_json({"type":"token", "content":"partial "+cid})
            await asyncio.Event().wait()

        runs = []
        for cid in ("one","two"):
            ws = SimpleNamespace(send_json=AsyncMock())
            run = ChatRun(ws, {"conversation_id":cid, "type":"message","content":"test"}, process)
            run.start()
            runs.append(run)
        await asyncio.sleep(0)
        result = await self.power.stop()
        self.assertEqual(result, {"tasks":2, "shutdown":False, "failed":False})
        self.assertFalse(history.active)
        history.conversations.clear()
        for run in runs:
            self.assertTrue(run.task.cancelled())
            self.assertEqual(run.ws.send_json.await_args.args[0]["type"], "stopped")
            self.assertTrue(history.load(run.conv_id)[-1]["interrupted"])
        self.assertEqual(await self.power.track(asyncio.sleep, 0, "ok"),"ok")

    async def test_stop_upload_discards_only_unfinished_file(self):
        from io import BytesIO
        from fastapi import UploadFile
        reading = asyncio.Event()
        async def read(**kwargs):
            reading.set()
            await asyncio.Event().wait()
        saved = config.UPLOAD_DIR/"keep.txt"
        saved.write_bytes(b"saved")
        with patch.object(main,"power",self.power), patch.object(main.file_reader,"execute",read):
            upload = asyncio.create_task(main.upload_file(UploadFile(file=BytesIO(b"hello"),filename="test.txt")))
            await asyncio.wait_for(reading.wait(),2)
            await self.power.stop()
            with self.assertRaises(main.HTTPException) as caught:
                await upload
            self.assertEqual(caught.exception.status_code,409)
        self.assertEqual(list(config.UPLOAD_DIR.iterdir()),[saved])
        self.assertEqual(saved.read_bytes(),b"saved")

    async def test_shutdown_waits_for_cleanup_and_rejects_new_work(self):
        started, cleaning, release = asyncio.Event(), asyncio.Event(), asyncio.Event()
        async def worker():
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                cleaning.set()
                await release.wait()
        exit_server = Mock()
        work = asyncio.create_task(self.power.track(worker))
        await started.wait()
        stop = asyncio.create_task(self.power.stop(exit_server))
        await asyncio.wait_for(cleaning.wait(),2)
        exit_server.assert_not_called()
        with self.assertRaises(main.HTTPException):
            await self.power.track(asyncio.sleep,0)
        with self.assertRaises(main.HTTPException):
            await self.power.stop()
        release.set()
        await stop
        exit_server.assert_called_once_with()
        with self.assertRaises(main.HTTPException):
            await work
        self.assertFalse(self.power.workers)
