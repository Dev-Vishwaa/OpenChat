import json
import unittest
from unittest.mock import AsyncMock,patch
from types import SimpleNamespace as NS
from test_chat_runs import ReplacementRuns as _Fixture
from test_turn_plan import stream
from test_file_boundaries import config
import agent, history, turn_plan


class WorkflowTests(unittest.IsolatedAsyncioTestCase):
    setUp=_Fixture.setUp

    async def test_single_pdf_blocks_same_batch_and_later_variants_only_after_validation(self):
        root = config.CONVERSATIONS_DIR.parent
        def proposal(index, name):
            return NS(index=index,id=name,function=NS(name="generate_pdf",arguments=json.dumps({"filename":name})))
        class Parallel:
            async def close(self): pass
            async def __aiter__(self):
                delta = NS(content=None,tool_calls=[proposal(0,"checked"),proposal(1,"extra")])
                yield NS(choices=[NS(delta=delta,finish_reason="tool_calls")])
        calls = []
        async def export(filename,**kwargs):
            calls.append(filename)
            if filename == "invalid":
                return {"error":"Clipped paragraph"}
            (root/(filename+".pdf")).write_bytes(b"checked")
            return {"file":filename+".pdf","pages":2,"illustration_warning":"No illustration available."}
        self.create.side_effect=[stream(call=proposal(0,"invalid")),Parallel(),stream(call=proposal(0,"third"))]
        with patch.object(config,"OUTPUT_DIR",root),patch.dict(agent.TOOL_EXECUTORS,generate_pdf=export):
            await agent.process_message("Add proper images use different PDF style generate proper storyline",
                                        "revision",self.ws)
        self.assertEqual(calls,["invalid","checked"])
        self.assertEqual([p.name for p in root.glob("*.pdf")],["checked.pdf"])
        self.assertNotIn("tools",self.create.await_args.kwargs)
        events=[a.args[0] for a in self.ws.send_json.await_args_list]
        self.assertEqual([e["name"] for e in events if e["type"]=="file_generated"],["checked.pdf"])
        self.assertEqual(events[-1]["type"],"done")
        saved=history.load("revision")
        self.assertIn("without the requested illustration",saved[-1]["content"])
        self.assertEqual([m["tool_call_id"] for m in saved if m["role"]=="tool"],calls)

    async def test_requested_pair_of_pdfs_is_still_executable(self):
        root = config.CONVERSATIONS_DIR.parent
        self.create.side_effect=[stream(call=NS(index=0,id=name,function=NS(name="generate_pdf",
            arguments=json.dumps({"filename":name})))) for name in ("north","south")] + [stream("Both attached.")]
        async def export(filename,**kwargs):
            (root/(filename+".pdf")).write_bytes(b"checked")
            return {"file":filename+".pdf","pages":1}
        with patch.object(config,"OUTPUT_DIR",root), patch.dict(agent.TOOL_EXECUTORS,generate_pdf=export):
            await agent.process_message("Create two separate PDFs for north and south","pair",self.ws)
        self.assertEqual([a.args[0]["name"] for a in self.ws.send_json.await_args_list
                          if a.args[0]["type"]=="file_generated"],["north.pdf","south.pdf"])

    async def test_single_pdf_retries_context_without_optional_tools(self):
        root=config.CONVERSATIONS_DIR.parent
        (root/"studio.pdf").write_bytes(b"checked")
        call=NS(index=0,id="pdf1",function=NS(name="generate_pdf",arguments='{}'))
        self.create.side_effect=[stream(call=call),stream("13 seats are available.")]
        pdf=AsyncMock(return_value={"file":"studio.pdf","pages":1})
        # Reproduce the live failure after the first call, using the actual tool catalog.
        with patch.object(config,"OUTPUT_DIR",root),patch.dict(agent.TOOL_EXECUTORS,generate_pdf=pdf), \
                patch.object(agent.usage,"model_room",side_effect=[(29810,10),(25531,9)]):
            await agent.process_message("/pdf Create one polished PDF for a Saturday workshop.","small",self.ws)
        self.assertEqual(history.load("small")[-1]["content"],"13 seats are available.")
        self.assertNotIn("tools",self.create.await_args.kwargs)
        self.assertEqual(pdf.await_count,1)
        self.assertEqual([c.args[0]["name"] for c in self.ws.send_json.await_args_list
                          if c.args[0]["type"]=="file_generated"],["studio.pdf"])

    async def test_single_export_survives_exhausted_budget_only_when_verified(self):
        root=config.CONVERSATIONS_DIR.parent
        (root/"done.pdf").write_bytes(b"checked")
        (root/"blank.pdf").touch()
        for index,result in enumerate([{"file":"done.pdf"},{"file":"blank.pdf"},{"file":"missing.pdf"},
                                       {"file":"done.pdf","error":"layout"},{"file":"done.pdf","exit_code":1}]):
            with self.subTest(result=result):
                self.ws.send_json.reset_mock()
                cid="limit"+str(index)
                call=NS(index=0,id="pdf2",function=NS(name="generate_pdf",arguments='{}'))
                self.create.side_effect=[stream(call=call)]
                with patch.object(config,"OUTPUT_DIR",root),patch.dict(agent.TOOL_EXECUTORS,
                        generate_pdf=AsyncMock(return_value=result)),patch.object(agent.usage,"model_room",
                        side_effect=[(40000,2),(0,0)]):
                    await agent.process_message("/pdf Create a workshop PDF",cid,self.ws)
                sent=[c.args[0] for c in self.ws.send_json.await_args_list]
                self.assertEqual([c["name"] for c in sent if c["type"]=="file_generated"],
                                 [] if index else ["done.pdf"])
                self.assertEqual(sent[-1]["type"],"error" if index else "done")
                if not index:
                    self.assertTrue(history.load(cid)[-1]["workflow"]["local_summary"])

    async def test_filtered_image_is_not_retried_or_published(self):
        call=NS(index=0,id="photo",function=NS(name="generate_image",arguments='{"prompt":"studio"}'))
        self.create.side_effect=[stream(call=call),stream("The provider filtered the image.")]
        image=AsyncMock(return_value={"error":"Filtered","filtered":True})
        with patch.dict(agent.TOOL_EXECUTORS,generate_image=image):
            await agent.process_message("/image studio","filtered",self.ws)
        image.assert_awaited_once()
        self.assertNotIn("tools",self.create.await_args.kwargs)
        self.assertFalse(any(c.args[0]["type"]=="file_generated" for c in self.ws.send_json.await_args_list))

    async def test_repair_and_multi_output(self):
        root=config.CONVERSATIONS_DIR.parent
        (root/"workshop.docx").write_bytes(b"checked")
        (root/"workshop.xlsx").write_bytes(b"checked")
        calls=["generate_doc","generate_doc","generate_excel"]
        self.create.side_effect=[stream(call=NS(index=0,id=str(i),function=NS(name=n,arguments='{}'))) for i,n in enumerate(calls)]+[stream("Created both.")]
        doc=AsyncMock(side_effect=[{"error":"layout"},{"file":"workshop.docx"}])
        with patch.object(config,"OUTPUT_DIR",root),patch.dict(agent.TOOL_EXECUTORS,generate_doc=doc,generate_excel=AsyncMock(return_value={"file":"workshop.xlsx"})):
            await agent.process_message("Create a Word document and an Excel spreadsheet for workshops","wf",self.ws)
        self.assertEqual(history.load("wf")[-1]["workflow"]["completed"],["generate_doc","generate_excel"])
        self.assertEqual([c.kwargs["tool_choice"]["function"]["name"] for c in self.create.await_args_list[:-1]],calls)
        self.assertNotIn("tools",self.create.await_args.kwargs)

    async def test_empty_provider_summary_cannot_hide_checked_files(self):
        root=config.CONVERSATIONS_DIR.parent
        for ext in ("docx","xlsx"):
            (root/("test."+ext)).write_bytes(b"checked")
        self.create.side_effect=[stream(call=NS(index=0,id=n,function=NS(name=n,arguments='{}')))
            for n in ["generate_doc","generate_excel"]]+[stream("")]
        with patch.object(config,"OUTPUT_DIR",root),patch.dict(agent.TOOL_EXECUTORS,
                generate_doc=AsyncMock(return_value={"file":"test.docx"}),
                generate_excel=AsyncMock(return_value={"file":"test.xlsx"})):
            await agent.process_message("Create a Word document and an Excel spreadsheet","summary",self.ws)
        saved=history.load("summary")
        self.assertTrue(saved[-1]["workflow"]["local_summary"])
        self.assertEqual(self.ws.send_json.await_args.args[0]["type"],"done")
        self.assertEqual([c.args[0]["name"] for c in self.ws.send_json.await_args_list
                          if c.args[0]["type"]=="file_generated"],["test.docx","test.xlsx"])

    def test_retry_missing_export_after_later_file_finished(self):
        root=config.CONVERSATIONS_DIR.parent
        (root/"poster.pdf").write_bytes(b"poster")
        brief="Create a PowerPoint presentation and a PDF"
        wf=turn_plan.Workflow(brief,turn_plan.plan(brief,"Balanced",agent.TOOL_EXECUTORS))
        with patch.object(config,"OUTPUT_DIR",root):
            wf.restore("generate_ppt",{"error":"year"})
            wf.restore("generate_ppt",{"error":"count"})
            wf.restore("generate_pdf",{"file":"poster.pdf"})
            wf.restore("generate_ppt",{"file":"absent.pptx"})
            self.assertEqual(wf.queue,["generate_ppt"])
            self.assertEqual(wf.done,["generate_pdf"])
            self.assertEqual(wf.attempts,0)
            (root/"studio.pptx").write_bytes(b"checked")
            wf.restore("generate_ppt",{"file":"studio.pptx"})
            self.assertFalse(wf.queue)

    def test_scripts_exclusion_does_not_negate_explicit_exports(self):
        text="Create a PowerPoint presentation and a PDF. Do not run scripts."
        wf=turn_plan.Workflow(text,turn_plan.plan(text,"Balanced",agent.TOOL_EXECUTORS))
        self.assertEqual(wf.queue,["generate_ppt","generate_pdf"])

    def test_no_unrequested_work(self):
        for text in ("Explain a Word document and a spreadsheet","Create a PDF or a spreadsheet", "Do not create a PDF and a Word document"):
            self.assertFalse(turn_plan.Workflow(text,turn_plan.plan(text,"Balanced",agent.TOOL_EXECUTORS)).queue)
        text="Deep search rail hours then create a PDF"
        wf=turn_plan.Workflow(text,turn_plan.plan(text,"Balanced",agent.TOOL_EXECUTORS))
        wf.observe("deep_search", {"error":"blocked"})
        self.assertFalse(wf.queue)
        self.assertIn("generate_pdf",wf.failed)

del _Fixture
