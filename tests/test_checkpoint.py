import asyncio
import unittest
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, patch

from test_chat_runs import ReplacementRuns as _Fixture
from test_file_boundaries import config
from test_turn_plan import stream
import agent, history
from chat_runs import ChatRun


def export(name):
    return stream(call=NS(index=0,id=name,function=NS(name=name,arguments="{}")))


class Restart(unittest.IsolatedAsyncioTestCase):
    setUp = _Fixture.setUp

    async def test_resume_from_disk_preserves_first_export(self):
        root = config.CONVERSATIONS_DIR.parent
        for path in ("out.docx","out.xlsx"):
            (root/path).write_bytes(b"saved")
        waiting = asyncio.Event()
        async def provider(**kwargs):
            if self.create.await_count == 1:
                return export("generate_doc")
            waiting.set()
            await asyncio.Event().wait()
        self.create.side_effect = provider
        doc = AsyncMock(return_value={"file":"out.docx"})
        sheet = AsyncMock(return_value={"file":"out.xlsx"})
        with patch.object(config,"OUTPUT_DIR",root), patch.dict(agent.TOOL_EXECUTORS,
                generate_doc=doc, generate_excel=sheet):
            run = ChatRun(self.ws,{"type":"message","conversation_id":"restart",
                "content":"Create a Word document and an Excel spreadsheet for our workshop"},agent.process_message)
            run.start()
            try:
                await asyncio.wait_for(waiting.wait(),5)
                path = config.CONVERSATIONS_DIR/"restart.json"
                disk = path.read_bytes()
            finally:
                await run.cancel()
            # Recreate abrupt shutdown without graceful cancellation writes.
            history.conversations.clear()
            path.write_bytes(disk)
            saved = history.load("restart")
            self.assertTrue(history.recoverable(saved))
            self.assertEqual(saved[-1]["role"],"tool")
            self.assertIn("out.docx",saved[-1]["content"])
            with self.assertRaises(ValueError):
                history.prepare("restart","resume_work",None,"stale")
            self.create.side_effect = [export("generate_excel"),stream("Done.")]
            resume = ChatRun(self.ws, {"type":"resume_work","conversation_id":"restart",
                "message_id":saved[-1]["id"]},agent.process_message)
            resume.start()
            await resume.task
            self.assertEqual(history.load("restart")[-1]["workflow"]["completed"],["generate_doc","generate_excel"])
            self.assertFalse(history.recoverable(saved))
            doc.assert_awaited_once()
            sheet.assert_awaited_once()
            with self.assertRaises(ValueError):
                history.prepare("restart","resume_work",None,resume.request["message_id"])

    async def test_saved_single_slash_export_is_not_repeated(self):
        data = [{"role":"user","content":"/docx workshop","pending":True},
                {"role":"assistant","content":None,"tool_calls":[{"id":"x","type":"function",
                "function":{"name":"generate_doc","arguments":"{}"}}]},
                {"role":"tool","tool_call_id":"x","content":'{"file":"out.docx"}'}]
        history.save("single",data)
        self.create.side_effect = [stream("Finished.")]
        run = ChatRun(self.ws, {"type":"resume_work","conversation_id":"single",
            "message_id":data[-1]["id"]},agent.process_message)
        run.start()
        await run.task
        self.assertNotIn("tools",self.create.await_args.kwargs)
        self.assertIn("out.docx",self.create.await_args.kwargs["messages"][-1]["content"])
        self.assertEqual(data[-1]["content"],"Finished.")
        self.assertNotIn("pending",data[0])

del _Fixture
