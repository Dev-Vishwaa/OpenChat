import json
import unittest
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, patch

import test_chat_runs
from test_file_boundaries import config
from test_turn_plan import stream
import agent
import clarification
import history
import long_document
import pdf_styles
import research
import usage
from chat_runs import ChatRun


BRIEF = ("/pdf Write an original 3,000–4,000 word story in eight chapters. "
         "Verify character and timeline consistency. Deliver one finished PDF. No images.")


def batch(first):
    title = "<h1>Story of a test</h1>" if first == 1 else ""
    body = "".join(f"<section><h2>Part {i}</h2><p>"+("Watch the water on Tuesday. "*85)+
                   "</p></section>" for i in (first,first+1))
    return stream(title+body+"<continuity>The boat is green.</continuity>")


class LongContext(unittest.TestCase):
    def test_continuation_separates_used_headings_from_the_new_assignment(self):
        old = [{"heading":h,"tail":"The boat reached shore.","words":480}
               for h in ("The Hour of the Drift","The Weight of Water")]
        state = {"parts":old,"notes":["The clock stopped."],"title":"The Salt Clock"}
        msgs = long_document.context(long_document.plan(BRIEF),BRIEF,state,2,800,"")
        self.assertEqual([m["role"] for m in msgs],["system","user","assistant","user"])
        self.assertIn("The Hour of the Drift",msgs[-2]["content"])
        self.assertNotIn("The Hour of the Drift",msgs[-1]["content"])
        self.assertIn('data-part="3", data-part="4"',msgs[-1]["content"])
        self.assertNotIn("Use one h1",msgs[0]["content"])
        body = "<p>" + "The lantern rocked. "*50 + "</p></section>"
        with self.assertRaisesRegex(long_document.PartError,"repeats"):
            long_document.parse("<section><h2>The Hour of the Drift</h2>"+body,1,old)
        with self.assertRaisesRegex(long_document.PartError,"order"):
            long_document.parse('<section data-part="1"><h2>New heading</h2>'+body,1,old)
        _,parsed,_,_ = long_document.parse('<section data-part="3"><h2>The western quay</h2>'+body,1,old)
        self.assertEqual(parsed[0]["heading"],"The western quay")

    def test_long_export_uses_the_brief_and_semantic_layout(self):
        self.assertEqual(pdf_styles.long_style("A Victorian novel with a map and ledger",True),"atelier")
        self.assertEqual(pdf_styles.long_style("A Victorian novel in minimal style",True),"minimal")
        self.assertEqual(pdf_styles.long_style("Prepare a financial statement",False),"finance")
        self.assertEqual(pdf_styles.long_style("Write a software manual",False),"technical")
        brief=BRIEF+"\nStory artifacts\nInclude these\n• A short letter\n• A journal entry\n"
        self.assertEqual(long_document.assigned_inserts(brief,8),{1:["A short letter"],8:["A journal entry"]})
        context=long_document.context(long_document.plan(brief),brief,{"parts":[]},2,875,"")
        self.assertIn("Required inserts for part 1",str(context))
        self.assertIn("theme editorial",str(context))
        _,parts,_,_=long_document.parse("<h1>New</h1><subtitle>The Voyage</subtitle><section>"
            '<h2>One</h2><scene>Birds in flight</scene><aside data-kind="letter" style="height:1px">'
            +"A new discovery. "*35+"</aside></section>",1,[])
        self.assertEqual(parts[0]["subtitle"],"The Voyage")
        self.assertEqual(parts[0]["scene"],"Birds in flight")
        self.assertIn("insert-letter",parts[0]["html"])
        self.assertNotIn("height",parts[0]["html"])
        self.assertNotIn("Birds in flight",parts[0]["html"])
        self.assertIn("document-section",long_document.assemble(parts,False)[1])
    def test_large_paste_and_attachments(self):
        query = "Which alloy and pressure were recorded in trial QZ815?"
        note = "Trial QZ815 recorded tungsten and 71 kPa during the final measurement."
        source = "instrument calibration run.\n"*18500 + note + "\nnormal weather reading.\n"*20500
        self.assertGreater(len(source),1000000)
        self.assertLessEqual(len(source),config.CHAT_MAX_CHARS)
        for message in [
            {"role":"user","content":query+"\n"+source+"End instruction: metric units."},
            {"role":"user","content":query,"attachments":[
                {"name":"log.txt","stored_filename":"one.txt","content":source},
                {"name":"units.txt","stored_filename":"two.txt","content":"metric units."}]}
        ]:
            original=history.for_model([message])
            stats={}
            fitted=usage.fit_context(original,[],18000,stats=stats)
            self.assertTrue(stats["excerpts"])
            self.assertLessEqual(usage.estimate(fitted),18000)
            self.assertIn(note,fitted[-1]["content"])
            self.assertIn("metric units.",fitted[-1]["content"])
            self.assertIn("Gaps omitted",fitted[-1]["content"])
            self.assertNotIn("_sources",fitted[-1])
            self.assertIn(source,original[-1]["content"])

    def test_relevant_passage_from_hundreds_of_turns_back(self):
        messages = [{"role":"user","content":"Prior decision"},
                    {"role":"assistant","content":"Monday.\n"*5000+"The crane A361 needs iron pins."}]
        for i in range(300):
            messages.extend([{"role":"user","content":"Different topic"},
                             {"role":"assistant","content":"Other words. "*120}])
        messages.append({"role":"user","content":"Which parts are needed for crane A361?"})
        stats={}
        result=usage.fit_context(messages,[],18000,stats=stats)
        self.assertLessEqual(usage.estimate(result),18000)
        self.assertTrue(stats["recalled"])
        self.assertIn("iron pins",str(result))
        self.assertEqual(result[-1],messages[-1])

    def test_past_upload_requires_a_reference(self):
        source = "routine reading\n"*8000+"Alloy QZ815 was tungsten.\n"+"normal readings\n"*8000
        items = [{"role":"user","content":"Read this","attachments":[
                    {"name":"trial.txt","stored_filename":"log.txt","content":source}]},
                 {"role":"assistant","content":"Ready."}]
        for query,expected in [("What was alloy QZ815 in trial.txt?",True),
                               ("What was alloy QZ815 in the uploaded file?",True),
                               ("Write a song about QZ815.",False)]:
            messages = history.for_model(items+[{"role":"user","content":query}])
            fitted = usage.fit_context(messages,[],14000)
            self.assertEqual("tungsten" in str(fitted),expected)
            self.assertLessEqual(usage.estimate(fitted),14000)

    def test_long_brief_fits_with_chapter_titles_and_prior_decisions(self):
        previous = [{"role":"assistant","content":"The ship is called Celeste."},
                    {"role":"tool","content":"Unrelated site"},
                    {"role":"user","content":"Keep 1910","_decision":"Keep 1910"}]
        ref = long_document.reference("Use the above outline",previous,"")
        self.assertIn("Celeste",ref)
        self.assertIn("1910",ref)
        self.assertNotIn("Unrelated site",ref)
        self.assertNotIn("Celeste",long_document.reference("New project",previous,""))
        self.assertNotIn("Celeste",long_document.reference("Twenty years earlier, the sky above was blue.",previous,""))
        brief = BRIEF+"\n"+"notes\n"*5000+"\n"+"\n".join(f"{n}. Heading {n}" for n in range(1,9))+"\n"+"notes\n"*5000
        result = long_document.context(long_document.plan(BRIEF),brief,
                    {"parts":[],"reference":ref},2,850,"")
        self.assertIn("Heading 1 | Heading 2",str(result))
        self.assertIn("Celeste",str(result))
        self.assertLess(usage.estimate(result),24000)

    def test_numbering_emphasis_and_literal_text(self):
        parts = [{"heading":"I. Midnight","html":"<section><h2>I. Midnight</h2><p>*Ship* and **bell**. &lt;script&gt;</p></section>"},
                 {"heading":"Dawn","html":"<section><h2>Dawn</h2><code>*literal*</code></section>"}]
        contents, body = long_document.assemble(parts,True)
        self.assertEqual(contents,"<li>Midnight</li><li>Dawn</li>")
        self.assertIn("<h2>1. Midnight</h2>",body)
        self.assertIn("<h2>2. Dawn</h2>",body)
        self.assertIn("<em>Ship</em> and <strong>bell</strong>",body)
        self.assertIn("&lt;script&gt;",body)
        self.assertIn("<code>*literal*</code>",body)

    def test_abandoned_tool_calls_do_not_leak_into_next_turn(self):
        msgs=[{"role":"user","pending":True,"content":"Old unfinished instruction"},
              {"role":"assistant","tool_calls":[{"id":"a"}]},
              {"role":"tool","tool_call_id":"a","content":"unrelated evidence"},
              {"role":"user","pending":True,"content":"Now write fiction"}]
        self.assertEqual(history.for_model(msgs)[1:],[{"role":"user","content":"Now write fiction"}])
        self.assertIn("unrelated evidence",str(history.for_model(msgs[:-1])))

    def test_proofreading_and_research_are_distinct(self):
        self.assertFalse(research.needs_research(BRIEF))
        for brief in ("Research maritime navigation for a PDF", "Verify against official sources",
                      "Compare the latest prices and deliver a PDF","Search the web for coral types"):
            self.assertTrue(research.needs_research(brief),brief)
        self.assertEqual(long_document.plan(BRIEF).count,8)
        self.assertIsNone(long_document.plan("Write 800 words on trees"))
        with self.assertRaises(long_document.PartError):
            long_document.parse("<h1>Title</h1><section>unfinished",1,[])


class WritingAndChoices(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        test_chat_runs.ReplacementRuns.setUp(self)
        self.root = config.CONVERSATIONS_DIR.parent/"out"
        self.root.mkdir()
        self.enterContext(patch.multiple(config,OUTPUT_DIR=self.root, CLOUDFLARE_IMAGE_TOKEN=""))
        self.export = AsyncMock(side_effect=self.save_pdf)
        self.enterContext(patch.dict(agent.TOOL_EXECUTORS,generate_pdf=self.export))

    async def save_pdf(self,**kwargs):
        (self.root/"book.pdf").write_bytes(b"mock")
        return {"file":"book.pdf","pages":19,"file_type":"pdf"}

    async def chat(self,**request):
        self.ws.send_json.reset_mock()
        run = ChatRun(self.ws,{"type":"message","conversation_id":"longtest",**request},agent.process_message)
        run.start()
        await run.task
        return [call.args[0] for call in self.ws.send_json.await_args_list]

    async def test_interrupted_batch_survives_restart(self):
        self.create.side_effect=[batch(1),TimeoutError(),TimeoutError()]
        with self.assertLogs("agent","ERROR"):
            events=await self.chat(content=BRIEF)
        self.assertTrue(events[-1]["saved_steps"])
        history.conversations.clear()
        prompt=history.load("longtest")[-1]
        self.assertEqual(len(prompt["_writing"]["parts"]),2)
        self.assertEqual(prompt["interruption"]["reason"],"timeout")
        self.export.assert_not_awaited()
        self.create.side_effect=[batch(3),batch(5),batch(7)]
        events=await self.chat(type="resume_work",message_id=prompt["id"])
        self.assertEqual(events[-1]["type"],"done",events[-1])
        self.assertEqual(sum(e["type"]=="file_generated" for e in events),1)
        self.assertIn("The boat is green.",str(self.create.await_args.kwargs))
        self.assertEqual(self.export.await_args.kwargs["html_content"].count("<section "),8)
        self.assertNotIn("_writing",history.load("longtest")[1])
        self.assertIn("Saved 8 of 8",str(history.load("longtest")[1]["activity"]))

    async def test_revision_retains_last_published_prose_only_in_short_and_long_requests(self):
        def export(name,html):
            return [{"role":"assistant","content":None,"tool_calls":[{"id":name,"type":"function",
                "function":{"name":"generate_pdf","arguments":json.dumps({"html_content":html})}}]},
                    {"role":"tool","tool_call_id":name,"content":json.dumps({"file":name+".pdf"})}]
        original=[{"role":"user","content":"Write a PDF about a harbor"},
                  *export("draft","<h1>Unpublished ending</h1>"),
                  *export("final","<h1>Low tide</h1><p>The lantern is brass.</p><svg>Raw drawing</svg>"
                          "<script>Hidden material</script><p>" + "Harbor. "*8000 + "</p><p>Return at dawn.</p>"),
                  {"role":"assistant","content":"Attached."}]
        for brief in ("Add proper images use different PDF style generate proper storyline",
                      "Expand this PDF into a 3,000–4,000 word story in eight chapters. No images."):
            history.conversations.clear()
            history.save("longtest",original.copy())
            self.create.reset_mock()
            self.create.side_effect=([batch(1),batch(3),batch(5),batch(7)] if brief.startswith("Expand") else
                [stream(call=NS(index=0,id="rev",function=NS(name="generate_pdf",arguments="{}"))),stream("Attached.")])
            events = await self.chat(content=brief)
            self.assertEqual(events[-1]["type"],"done")
            context = str(self.create.await_args_list[0].kwargs["messages"])
            self.assertIn("The lantern is brass.",context)
            self.assertIn("Return at dawn.",context)
            for absent in ("Unpublished ending","Raw drawing","Hidden material"):
                self.assertNotIn(absent,context)
            self.assertLess(len(context),25000)
            self.assertEqual([m for m in history.load("longtest") if m["role"]=="user"][-1]["content"],brief)
        self.assertEqual(self.create.await_count,4)
        import pdf_delivery
        self.assertFalse(pdf_delivery.revision_text(original,"Write a new PDF about climate change"))
        self.assertFalse(pdf_delivery.revision_text(original+[{"role":"user","content":"New topic"}],"Redo this PDF"))

    async def test_short_ending_within_overall_range(self):
        # The total matters even if two final chapters exceed a per-batch target.
        parts = [{"heading":f"Part {i}","words":size,"tail":"A boat.",
                  "html":f"<section><h2>Part {i}</h2></section>"}
                 for i,size in enumerate([347,421,544,724,620,609],1)]
        history.save("longtest",[{"role":"user","content":BRIEF,"pending":True,"id":"start",
                     "_writing":{"parts":parts,"notes":[],"title":"Harbor"}}])
        self.create.return_value=stream("".join(
            f"<section><h2>Part {i}</h2><p>"+"Tide "*251+"</p></section>" for i in (7,8)))
        events=await self.chat(type="resume_work",message_id="start")
        self.assertEqual(events[-1]["type"],"done")
        self.create.assert_awaited_once()
        self.export.assert_awaited_once()
        self.assertIn("735 words",str(self.create.await_args.kwargs["messages"]))

    async def test_repair_inserts_without_rewriting_chapters(self):
        reply = ("<insert id='1'><h3>Log</h3><p>Tuesday morning. There was no wind in the valley.</p>"
                 "<script>untrusted()</script></insert><insert id='2'><h3>Eastward</h3>"
                 "<ol><li>Apple orchard</li><li>East gate of the valley</li></ol></insert>")
        self.create.side_effect=[batch(i) for i in (1,3,5,7)]+[stream(reply)]
        events=await self.chat(content=BRIEF+"\nStory artifacts\n- A journal\n- A route map")
        self.assertEqual(events[-1]["type"],"done")
        self.assertEqual(self.create.await_count,5)
        self.assertIn("missing document inserts",str(self.create.await_args))
        markup = self.export.await_args.kwargs["html_content"]
        self.assertIn("insert-journal",markup)
        self.assertIn("insert-map",markup)
        self.assertNotIn("untrusted",markup)
        self.assertEqual(markup.count("<section "),8)
        self.export.assert_awaited_once()

    async def test_unavailable_insert_repair_keeps_book_and_reports_omission(self):
        self.create.side_effect=[batch(i) for i in (1,3,5,7)]+[TimeoutError()]
        events=await self.chat(content=BRIEF+"\nStory artifacts\n- A letter")
        self.assertEqual(events[-1]["type"],"done")
        self.assertIn("inserts missing",history.load("longtest")[-1]["content"])
        self.export.assert_awaited_once()

    async def test_uneven_chapters_within_requested_total(self):
        brief="/pdf Write a Victorian novel of 2000–2400 words in four chapters. No images."
        def chapter(title, count):
            return f"<section><h2>{title}</h2><p>"+"Wind "*count+"</p></section>"
        self.create.side_effect=[stream("<h1>November</h1>"+chapter("Hill",617)+chapter("Lake",922)),
                                 stream(chapter("Road",400)+chapter("Gate",400))]
        events=await self.chat(content=brief)
        self.assertEqual(events[-1]["type"],"done")
        self.export.assert_awaited_once()
        self.assertEqual(self.export.await_args.kwargs["theme"],"atelier")
        self.assertEqual(self.create.await_count,2)

    async def test_length_repair_edits_existing_last_chapter_only(self):
        parts = [{"heading":f"Part {i}","words":470,"tail":"A boat.",
                  "html":f"<section><h2>Part {i}</h2></section>"}
                 for i in range(1,8)]
        history.save("longtest",[{"role":"user","content":BRIEF,"pending":True,"id":"start",
                     "_writing":{"parts":parts,"notes":[],"title":"Harbor"}}])
        self.create.side_effect=[stream("<section><h2>Finale</h2><p>"+"Wind "*850+"</p></section>"),
                                 stream("<section><h2>Finale</h2><p>"+"Wind "*300+"</p></section>")]
        events=await self.chat(type="resume_work",message_id="start")
        self.assertEqual(events[-1]["type"],"done")
        self.assertIn("Edit the supplied HTML",str(self.create.await_args))
        self.assertIn("Finale",str(self.create.await_args))
        self.export.assert_awaited_once()

    async def test_why_and_natural_resume(self):
        history.save("longtest",[{"role":"user","content":BRIEF,"pending":True},
                                 {"role":"assistant","tool_calls":[{"id":"old","function":{"name":"deep_search","arguments":"{}"}}]},
                                 {"role":"tool","tool_call_id":"old","content":'{"results":["irrelevant page"]}'}])
        await self.chat(content="why interruped?")
        self.create.assert_not_awaited()
        self.assertIn("wasn't recorded",history.load("longtest")[-1]["content"])
        self.create.side_effect=[batch(i) for i in (1,3,5,7)]
        events=await self.chat(content="Resume the PDF")
        self.assertEqual(events[-1]["type"],"done")
        self.export.assert_awaited_once()
        self.assertNotIn("irrelevant page",str(self.create.await_args_list))

    async def test_repeated_resume_preserves_newest_checkpoint(self):
        self.create.side_effect=[batch(1),TimeoutError(),TimeoutError()]
        with self.assertLogs("agent","ERROR"):
            await self.chat(content="Write a 3,000–4,000 word story in eight chapters as a PDF. No images.")
        self.assertEqual(len(history.load("longtest")[-1]["_writing"]["parts"]),2)
        self.create.side_effect=[batch(3),TimeoutError(),TimeoutError()]
        with self.assertLogs("agent","ERROR"):
            await self.chat(content="Resume the PDF")
        history.conversations.clear()
        prompt = history.load("longtest")[-1]
        self.assertEqual(len(prompt["_writing"]["parts"]),4)
        self.create.side_effect=[batch(5),batch(7)]
        events=await self.chat(type="resume_work",message_id=prompt["id"])
        self.assertEqual(events[-1]["type"],"done")
        self.export.assert_awaited_once()

    async def test_clarification_pauses_and_preserves_selection(self):
        events=await self.chat(content="Make a PDF")
        self.assertEqual(events[-1]["type"],"done")
        self.create.assert_not_awaited()
        question=history.load("longtest")[-1]
        self.assertIn("A business proposal",question["clarification"]["options"])
        self.create.return_value=stream("Ready")
        await self.chat(content="A guide to baking",clarification_id=question["id"])
        options=self.create.await_args.kwargs
        self.assertEqual(options["tool_choice"]["function"]["name"],"generate_pdf")
        self.assertIn("A guide to baking",str(options["messages"]))
        with self.assertRaises(ValueError):
            await self.chat(content="Stale answer",clarification_id=question["id"])

    async def test_model_question_has_no_side_effects(self):
        args={"question":"Who should this reach?","options":["Engineers","Executives","Students"]}
        self.create.return_value=stream(call=NS(index=0,id="ask",function=NS(
            name=clarification.NAME,arguments=json.dumps(args))))
        events=await self.chat(content="Help me plan a launch.")
        self.assertEqual(events[-1]["type"],"done",events[-1])
        self.assertEqual(history.load("longtest")[-1]["clarification"]["options"],args["options"])
        self.export.assert_not_awaited()
        self.assertFalse(clarification.enabled("Use your judgment. Do not ask."))

    async def test_prose_question_and_cancel(self):
        self.assertIsNone(clarification.from_list("Packing list\n1. Shoes\n2. Tent"))
        self.create.return_value=stream("Please choose one audience:\n**1. Commuters** – Everyday travel\n"
                                        "**2. Students** – Campus trips")
        await self.chat(content="Help me plan a launch.")
        question = history.load("longtest")[-1]
        self.assertEqual(question["clarification"]["options"],["Commuters","Students"])
        await self.chat(content="Cancel",clarification_id=question["id"])
        self.assertEqual(history.load("longtest")[-1]["content"],"Cancelled.")
        self.create.assert_awaited_once()
        self.export.assert_not_awaited()
