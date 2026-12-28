"""Illustration intent, provider boundaries, native rendering and chat delivery."""
import asyncio
from contextlib import closing
import json
import unittest
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, patch

from docx import Document
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE

import test_chat_runs
from test_file_boundaries import config
from test_hosted_images import photo
from test_turn_plan import stream
import agent
import history
import usage
from chat_runs import ChatRun
from tools import document_art, image_generator, office, office_render, pdf_generator
from tools.print_quality import Review


PROPOSAL = {"subject": "A red boat on a calm alpine lake at dawn",
            "purpose": "Show how the reflection connects the boat and the distant peaks."}
TITLE = "First light on the lake"
BODY = "Choose a sheltered spot to see the reflection before the wind rises."
SECTIONS = [{"heading": "Find still water", "body": BODY}]
HTML = "<h1>" + TITLE + "</h1><p>" + BODY + "</p>"


class DocumentIllustrations(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        test_chat_runs.ReplacementRuns.setUp(self)
        self.root = config.CONVERSATIONS_DIR.parent / "output"
        self.root.mkdir()
        self.enterContext(patch.multiple(config, OUTPUT_DIR=self.root,
            IMAGE_MODEL=config.CLOUDFLARE_AUTO, CLOUDFLARE_IMAGE_TOKEN="mock-art-token",
            CLOUDFLARE_ACCOUNT_ID="b"*32))
        self.cloud = self.enterContext(patch.object(image_generator, "_cloudflare",
            new=AsyncMock(return_value={"png":image_generator.decode_image(photo((512,512)))})))
        self.render = self.enterContext(patch.object(office_render, "inspect_generated", return_value=None))
        self.pdf = self.enterContext(patch.object(pdf_generator, "_render", new=AsyncMock(return_value=(b"%PDF-test",1))))

    def test_judgment_and_privacy(self):
        for request in ("Make an invoice", "Make a financial lesson on tax", "Prepare a travel budget",
                        "Write a résumé", "Create a PDF about image processing", "Make it professional",
                        "Create a travel guide using only the attached photos", "Make an offline travel guide",
                        "Write a patent application", "Make a field guide using my password:some-secret"):
            with self.subTest(request=request):
                slot = document_art.Illustrations(request,"id").slot(PROPOSAL)
                self.assertFalse(slot and slot.eligible)
        for request in ("A travel guide", "A wildlife lesson", "A product pitch", "A cookbook"):
            session = document_art.Illustrations(request,"id")
            self.assertTrue(session.slot(PROPOSAL).eligible)
            self.assertIsNone(session.slot(None))
            self.assertIsNone(session.slot(dict(PROPOSAL, purpose="For visual appeal only")))
            for bad in ("http://host/path", "name@mail.com", "mock-art-token", "A revenue chart", "A"*241):
                self.assertIsNone(session.slot(dict(PROPOSAL,subject=bad)))
        self.assertIsNone(document_art.Illustrations("Invoice with images only if needed","id").slot(PROPOSAL))
        self.assertTrue(document_art.Illustrations("Invoice with an illustration","id").slot(None).eligible)
        self.assertFalse(document_art.Illustrations("Add pictures", "id", source_bound=True).slot(PROPOSAL).eligible)
        self.assertTrue(document_art.Illustrations("Include a picture with no text in the image","id").explicit)
        session = document_art.Illustrations("Make a PPT on alpine lakes","id")
        self.assertTrue(session.slot(dict(PROPOSAL,purpose="Help readers identify a sheltered shore.")).eligible)

    async def test_one_request_all_formats_editable_content_and_alt_text(self):
        session = document_art.Illustrations("Make a travel guide", "art")
        pdf = await pdf_generator.execute(HTML, theme="grove", _art=session.slot(PROPOSAL))
        markup = self.pdf.await_args.kwargs["prepared"][0]
        self.assertEqual(markup.count("data:image/png;base64,"), 1)
        self.assertIn(PROPOSAL["subject"], markup)
        doc = await office.generate("docx","Guide",title=TITLE,sections=SECTIONS,_art=session.slot(PROPOSAL))
        deck = await office.generate("pptx","Tour",title=TITLE,sections=SECTIONS,_art=session.slot(None))
        self.assertEqual(self.cloud.await_count,1)
        self.assertNotIn(BODY, self.cloud.await_args.args[1])
        self.assertNotIn(PROPOSAL["purpose"], self.cloud.await_args.args[1])
        self.assertIn(PROPOSAL["subject"], self.cloud.await_args.args[1])
        self.assertEqual({p.suffix for p in self.root.iterdir()}, {".docx",".pptx",".pdf"})
        for result in (pdf,doc,deck):
            self.assertIn("illustration",result)
            self.assertNotIn("png",json.dumps(result))
        word = Document(self.root/doc["file"])
        self.assertEqual(len(word.inline_shapes), 1)
        self.assertIn(BODY, [p.text for p in word.paragraphs])
        self.assertIn(PROPOSAL["subject"],word.inline_shapes[0]._inline.docPr.get("descr"))
        slides = Presentation(self.root/deck["file"]).slides
        self.assertEqual(len(slides), 2)
        pics = [p for s in slides for p in s.shapes if p.shape_type == MSO_SHAPE_TYPE.PICTURE]
        self.assertEqual(len(pics),1)
        self.assertEqual(pics[0].width,pics[0].height)
        self.assertIn(PROPOSAL["subject"],pics[0]._element.nvPicPr.cNvPr.get("descr"))

    async def test_no_art_overrides_styles_and_tool_suggestions(self):
        for request in ("Text only", "No images", "Don't add any pictures", "Without illustrations"):
            session = document_art.Illustrations("Create a travel guide. "+request, "id")
            slot = session.slot(PROPOSAL)
            self.assertTrue(slot.plain)
            markup, _ = pdf_generator.prepare(HTML, "travel", art=slot)
            self.assertNotIn("<svg",markup)
            self.assertNotIn("<img",markup)
            word = await office.generate("docx","Guide",title=TITLE,theme="prism",
                                         sections=SECTIONS,_art=session.slot(PROPOSAL))
            self.assertFalse(Document(self.root/word["file"]).inline_shapes)
            self.assertNotIn("illustration_warning",word)
        self.cloud.assert_not_awaited()

    async def test_no_cover_uses_content_and_preserves_native_chart(self):
        s = document_art.Illustrations("Add an image of a red boat", "art")
        chart = {"heading":"Boats", "layout":"bar","table":[["Year","Boats"],["2020",2],["2021",3]]}
        result = await office.generate("pptx","Guide",title=TITLE,sections=[chart,*SECTIONS],
                                      _brief="2 slides without a cover", _art=s.slot(None))
        self.assertEqual(result.get("count"),2,result)
        slides = Presentation(self.root/result["file"]).slides
        self.assertTrue(any(p.has_chart for p in slides[0].shapes))
        self.assertTrue(any(p.shape_type==MSO_SHAPE_TYPE.PICTURE for p in slides[1].shapes))
        self.assertIn("red boat",self.cloud.await_args.args[1])

    async def test_validation_before_spend_and_no_slot(self):
        s = document_art.Illustrations("Add an illustration", "art")
        result = await office.generate("docx","Test",title=TITLE,sections=[],_art=s.slot(PROPOSAL))
        self.assertIn("error",result)
        for html, theme in ((HTML+"<svg></svg>","travel"), (HTML,"custom"), ("<p>No title</p>","auto")):
            await pdf_generator.execute(html, theme=theme, _art=s.slot(PROPOSAL))
        self.cloud.assert_not_awaited()

    async def test_requested_art_with_model_placeholder_or_body_diagram(self):
        for index,markup in enumerate(('<figure><img src="boat.jpg"><figcaption>Boat</figcaption></figure>',
                                       '<svg width="50" height="50"><circle r="10"/></svg>')):
            with self.subTest(markup=markup):
                art = document_art.Illustrations("Add proper images use different PDF style", f"art{index}")
                result = await pdf_generator.execute(HTML+markup, theme="poster", _art=art.slot(PROPOSAL))
                self.assertEqual(result.get("illustration_count"),1,result)
                prepared = self.pdf.await_args.kwargs["prepared"][0]
                self.assertIn("data:image/png;base64,",prepared)
                self.assertNotIn('src="boat.jpg"',prepared)
                if index:
                    self.assertIn("<circle", prepared)
        self.assertEqual(self.cloud.await_count,2)
        art = document_art.Illustrations("Add proper images", "invalid")
        bad = await pdf_generator.execute(HTML+'<img src="https://example.org/boat.jpg">', _art=art.slot(PROPOSAL))
        self.assertIn("error",bad)
        self.assertEqual(self.cloud.await_count,2)

    async def test_quota_and_cancellation(self):
        s = document_art.Illustrations("Include a photo", "quota")
        with patch.object(usage,"model_room",return_value=(99999,2)):
            result = await office.generate("docx","Guide",title=TITLE,sections=SECTIONS,
                                           _art=s.slot(PROPOSAL),_pending=2)
            self.assertIn("illustration_warning",result)
            self.cloud.assert_not_awaited()
        s = document_art.Illustrations("Add an illustration","cancel")
        self.cloud.side_effect = asyncio.CancelledError
        with self.assertRaises(asyncio.CancelledError):
            await pdf_generator.execute(HTML,_art=s.slot(PROPOSAL))
        with closing(usage.connection()) as db:
            self.assertEqual(db.execute("SELECT status FROM calls WHERE task='cancel'").fetchone()[0],"cancelled")

    async def test_failed_provider_does_not_retry_or_leak(self):
        s = document_art.Illustrations("Add an image", "art")
        self.cloud.side_effect = TimeoutError("private provider details")
        for i in range(2):
            result = await office.generate("docx","Guide",title=TITLE,sections=SECTIONS,_art=s.slot(PROPOSAL))
            self.assertTrue((self.root/result["file"]).is_file())
            self.assertIn("illustration_warning",result)
            self.assertNotIn("private provider",str(result))
        self.assertEqual(self.cloud.await_count,1)

    async def test_bad_layout_falls_back_without_another_image(self):
        s = document_art.Illustrations("Illustrated travel guide", "art")
        self.pdf.side_effect = [ValueError("clipped"), (b"%PDF-test",1)]
        pdf = await pdf_generator.execute(HTML,_art=s.slot(PROPOSAL))
        self.assertIn("illustration_warning",pdf)
        self.assertNotIn("<img",self.pdf.await_args.kwargs["prepared"][0])
        self.render.side_effect = [NS(),NS(),None]
        with patch.object(office.print_quality, "inspect_office",return_value=Review(1,("clip",))):
            word = await office.generate("docx","Guide",title=TITLE,sections=SECTIONS,_art=s.slot(PROPOSAL))
        self.assertIn("illustration_warning",word)
        self.assertFalse(Document(self.root/word["file"]).inline_shapes)
        self.assertEqual(self.cloud.await_count,1)

    async def chat(self, request):
        call = NS(index=0,id="export",function=NS(name="generate_pdf",
            arguments=json.dumps({"html_content":HTML,"filename":"lake","illustration":PROPOSAL,
                                  "_art":{"eligible":True},"_pending":0})))
        self.create.side_effect=[stream(call=call),stream("Your guide is attached.")]
        run = ChatRun(self.ws,{"type":"message","conversation_id":"illustrated","content":request},agent.process_message)
        run.start()
        await run.task
        events = [c.args[0] for c in self.ws.send_json.await_args_list]
        self.assertEqual(events[-1]["type"],"done",events[-1])
        self.assertEqual(len([e for e in events if e["type"]=="file_generated"]),1)
        self.assertNotIn("image_generated",[e["type"] for e in events])
        for c in self.create.await_args_list:
            self.assertNotIn("generate_image",[t["function"]["name"] for t in c.kwargs.get("tools",[])])
        self.assertNotIn("base64",str(events)+str(history.load("illustrated")))
        return events

    async def test_chat_attaches_only_the_document(self):
        events = await self.chat("Create a PDF with an illustration of a boat")
        self.assertIn("Creating document illustration",str(events))
        self.assertIn("Embedded illustration",str(events))
        self.assertEqual(self.cloud.await_count,1)

    async def test_chat_reports_explicit_failure(self):
        self.cloud.return_value = {"error":"quota exhausted", "limited":True}
        await self.chat("Create a PDF with an illustration of a boat")
        self.assertIn("without the requested illustration",history.load("illustrated")[-1]["content"])
        self.assertIn("Cloudflare reached its image usage limit",history.load("illustrated")[-1]["content"])

    async def test_automatic_provider_failure_is_quiet(self):
        self.cloud.return_value = {"error":"quota exhausted", "limited":True}
        await self.chat("Create a PDF travel guide to a mountain lake")
        self.assertEqual(self.cloud.await_count,1)
        self.assertEqual(history.load("illustrated")[-1]["content"],"Your guide is attached.")

    async def test_book_retries_transient_pollinations_failures_within_task_budget(self):
        brief = ("Use Pollinations for an illustrated novel.\nIllustrations:\n"
                 "1. Cover art of a golden telescope\n2. A wagon beneath the stars\n3. A glass observatory")
        markup = ("<h1>First Light</h1><nav class='book-contents'><ol></ol></nav>"+
                  "".join(f"<section class='book-chapter'><h2>{name}</h2><p>Morning.</p></section>"
                          for name in ("The wagon","Observatory beneath a hill")))
        ok = self.cloud.return_value
        down = {"retryable": True}
        for task, budget, responses, count in (
                ("recovered", 5, [down, ok, TimeoutError(), ok, ok], 3),
                ("all-three-recover", 6, [down, ok, down, ok, down, ok], 3),
                ("interiors", 5, [down, down, ok, ok], 2),
                ("under-budget", 3, [down, ok, ok], 2),
                ("cooldown", 4, [ok, {"limited": True, "retry_after": 38}, ok, ok], 3),
                ("too-long", 5, [{"limited": True, "retry_after": 3600}], 0),
                ("quota", 5, [{"limited": True}], 0),
                ("filtered", 5, [{"filtered": True}], 0)):
            with self.subTest(task=task), patch.object(config,"TASK_CALL_LIMIT",budget), \
                    patch.object(asyncio, "sleep", new=AsyncMock()) as pause, \
                    patch.object(image_generator, "_pollinations", new=AsyncMock(side_effect=responses)) as api:
                slot = document_art.Illustrations(brief,task).slot(None)
                slot.final_export = True
                ws = AsyncMock()
                result = await pdf_generator.execute(markup,theme="atelier",_art=slot,websocket=ws)
                self.assertEqual(api.await_count,len(responses))
                self.assertEqual(usage.task_report(task)["requests"],len(responses))
                self.assertEqual(result.get("illustration_count",0),count,result)
                self.assertEqual("illustration_warning" in result,count<3)
                self.assertEqual(self.pdf.await_args.kwargs["prepared"][0].count("data:image/png;base64,"),count)
                if task=="recovered":
                    stages = [call.args[0]["stage"] for call in ws.send_json.await_args_list]
                    self.assertIn("Retrying illustration 1 of 3",stages)
                    self.assertIn("Retrying illustration 2 of 3",stages)
                if task=="cooldown":
                    self.assertEqual([c.args[0] for c in pause.await_args_list],[46,39,46])
                    stages = [call.args[0]["stage"] for call in ws.send_json.await_args_list]
                    self.assertIn("Waiting 39s for Pollinations before illustration 2 of 3",stages)
                    self.assertIn("Embedding 3 of 3 illustrations",stages)
                with closing(usage.connection()) as db:
                    self.assertFalse(db.execute("SELECT 1 FROM calls WHERE task=? AND status='reserved'",(task,)).fetchall())
        self.cloud.assert_not_awaited()

    async def test_explicit_book_partial_quota(self):
        request = ("Illustrated novel. Priority list.\nIllustrations:\n"
                   "1. Cover art of a golden telescope\n2. A wagon beneath the stars\n"
                   "3. A glass observatory at dawn\n4. A flower garden")
        markup = ("<h1>First Light</h1><nav class='book-contents'><ol></ol></nav>"+
                  "".join(f"<section class='book-chapter'><h2>{name}</h2><p>Morning.</p></section>"
                          for name in ("The wagon","Observatory beneath a hill","A garden")))
        slot = document_art.Illustrations(request,"test").slot(None)
        self.cloud.side_effect=[self.cloud.return_value,self.cloud.return_value,{"limited":True}]
        result=await pdf_generator.execute(markup,theme="atelier",_art=slot)
        self.assertEqual(self.cloud.await_count,3)
        self.assertEqual(result["illustration_count"],2)
        self.assertEqual(result["illustrations_requested"],4)
        self.assertIn("2 of 4",result["illustration_warning"])
        self.assertIn("telescope",self.cloud.await_args_list[0].args[1])
        self.assertIn("wagon",slot.interior[1].subject)
        html=self.pdf.await_args.kwargs["prepared"][0]
        self.assertEqual(html.count("data:image/png;base64,"),2)
        self.assertIn('href="#part-3"',html)
        self.assertNotIn("base64",str(result))

    async def test_book_provider_outage_keeps_design_and_honors_opt_out(self):
        markup="<h1>Winter</h1><section class='book-chapter'><h2>Cold</h2><p>Snow</p></section>"
        self.cloud.return_value={"limited":True}
        for request in ("Book with three illustrations","Text only"):
            slot=document_art.Illustrations(request,"test").slot({"scenes":["Snow on hills"]})
            result=await pdf_generator.execute(markup,theme="atelier",_art=slot)
            html=self.pdf.await_args.kwargs["prepared"][0]
            self.assertIn('class="binding-frame"',html)
            self.assertNotIn("<img",html)
            self.assertEqual("<svg" in html,request!="Text only")
            self.assertEqual("illustration_warning" in result,request!="Text only")
        self.cloud.assert_awaited_once()

    async def test_provider_selected_explicitly_for_pdf(self):
        session=document_art.Illustrations("Include an image using Pollinations","art")
        with patch.object(image_generator,"_pollinations",new=AsyncMock(return_value=self.cloud.return_value)) as alt:
            result=await pdf_generator.execute(HTML,_art=session.slot(PROPOSAL))
            alt.assert_awaited_once()
            self.assertEqual(result["illustration"],"Pollinations")
            self.cloud.assert_not_awaited()

    async def test_native_route_and_seven_requested_scenes(self):
        names=["Bridge","Station","Mountain","Garden","Museum","Library","Nightfall","Horizon"]
        brief="Illustrated explorer novel.\nPriority illustrations:\n1. Cover with a folded chart\n"+ "\n".join(
            f"{i}. A view of the {title} in autumn" for i,title in enumerate(names[1:7],2))
        slot=document_art.Illustrations(brief,"story").slot(None)
        slot.final_export=True
        for _ in range(5):
            usage.finish(usage.reserve("story","model","writing",1000),"completed")
        markup="<h1>Amber Route</h1>"+"".join("<section class='book-chapter'><h2>"+title+"</h2>"
           +('<aside class="insert-map"><ol><li>Valley</li><li>Bridge</li></ol></aside>' if title=="Bridge" else "")
           +"<p>New sights.</p></section>" for title in names)
        with patch.multiple(config,TASK_CALL_LIMIT=10,BOOK_IMAGE_LIMIT=8):
            result=await pdf_generator.execute(markup,theme="atelier",_art=slot)
            with self.assertRaises(usage.BudgetError):
                usage.reserve("story","image","extra",requested_images=7)
        self.assertEqual(usage.task_report("story")["requests"],12)
        self.assertEqual(self.cloud.await_count,7)
        self.assertEqual(result["illustration_count"],7)
        self.assertNotIn("illustration_warning",result)
        html=self.pdf.await_args.kwargs["prepared"][0]
        self.assertIn("Route schematic, not to scale",html)
        self.assertEqual(html.count("data:image/png;base64,"),7)
        self.assertIn("Library",slot.interior[6].subject)

    async def test_chat_cannot_force_unwanted_art(self):
        await self.chat("Create a PDF travel guide with no pictures")
        self.cloud.assert_not_awaited()
