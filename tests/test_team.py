"""Local specialist tests. Use synthetic profiles and a fake provider stream."""
import json
import asyncio
import unittest
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock,patch

import test_chat_runs
from test_turn_plan import stream
import agent
import config
import history
import team
import bot_behavior


class Team(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        test_chat_runs.ReplacementRuns.setUp(self)
        self.rows = [{"id":str(i),"name":name,"model":config.NEMOTRON_LIGHTNING,"provider":"nvidia"}
                     for i,name in enumerate(["Head of all","Creative Head","Patent Searcher","Vibe Coder","Opportunist"])]
        async def fake_fetch(cookie,bot_id=None):
            if not bot_id:
                return self.rows
            return [{**r,"instructions":"Private example instructions"} for r in self.rows if r["id"]==bot_id]
        self.fetch=self.enterContext(patch.object(team,"fetch",side_effect=fake_fetch))
        self.enterContext(patch.object(team.bots,"linked_session",AsyncMock(return_value=("session",123))))
        self.ws.ws = NS(cookies={},state=NS())
        self.ws.request={}
        self.mock=NS(chat=NS(completions=NS(create=AsyncMock())),close=AsyncMock())
        self.ask=self.mock.chat.completions.create
        self.enterContext(patch.object(team.Specialist,"client",return_value=self.mock))

    async def test_direct(self):
        self.ask.return_value=stream("Hello")
        await agent.process_message("@head OF all Hi", "saved", self.ws)
        call=self.ask.await_args.kwargs
        self.assertIn("Private example instructions",call["messages"][0]["content"])
        self.assertEqual(call["messages"][-1]["content"],"Hi")
        self.assertIn("follow-up",str(call["messages"]))
        self.assertEqual(call["model"],config.NEMOTRON_LIGHTNING)
        self.create.assert_not_called()
        self.assertEqual(history.load("saved")[-2]["specialist"],"Head of all")
        self.assertNotIn("Private example instructions",self.path.read_text())
        self.mock.close.assert_awaited_once()

    async def test_plain(self):
        self.create.return_value=stream("OK")
        await agent.process_message("Log in as test@example.org", "plain", self.ws)
        self.fetch.assert_not_called()
        self.ask.assert_not_called()

    async def test_new_and_existing_bots_share_contextual_prompt_behavior(self):
        self.rows.append({**self.rows[0], "id":"custom", "name":"Studio 47"})
        self.rows.append({**self.rows[-1], "id":"custom-two", "name":"Studio 47 Editor"})
        for row in self.rows:
            with self.subTest(name=row["name"]):
                chat = "draft-" + row["id"]
                history.save(chat, [
                    {"role":"user", "content":"Design a faceless video workflow for the school."},
                    {"role":"assistant", "content":"Use the school's own photos, voiceover and captions."},
                    {"role":"user", "content":"Keep it offline and cap it at 27 seconds."},
                    {"role":"assistant", "content":"Use FFmpeg and local audio."},
                ])
                self.ask.return_value = stream("Build a 27 second video using FFmpeg.")
                await agent.process_message("@"+row["name"]+" give me prompt for buiding it properly",chat,self.ws)
                call = self.ask.await_args.kwargs
                system = call["messages"][0]["content"]
                self.assertIn(row["name"],system)
                self.assertIn("Private example instructions",system)
                self.assertIn("prompt itself",system)
                self.assertIn("required acceptance test",call["messages"][-1]["content"])
                self.assertIn("27 seconds",str(call["messages"]))
                self.assertIn("FFmpeg",str(call["messages"]))
                self.assertNotIn("tools", call)
                self.assertEqual(history.load(chat)[-2]["specialist"],row["name"])
                self.assertNotIn("prompt itself",str(history.load(chat)))
                self.assertNotIn("required acceptance test",str(history.load(chat)))

    async def test_draft_does_not_trigger_research_exports_or_game(self):
        for text in ("Give me a detailed prompt to build an offline HTML game",
                     "Write a prompt to build a game and test it",
                     "Write a prompt for deep research on jobs and generate a PDF and a PPT",
                     "Plan only. Create a website, a PDF and a Word document."):
            self.ask.return_value = stream("Here is the requested text")
            await agent.process_message("@Vibe Coder "+text,"text",self.ws)
            call = self.ask.await_args.kwargs
            self.assertNotIn("tools",call)
            self.assertNotIn("openchat-checks",call["messages"][0]["content"])
            self.assertFalse(any(event.args[0]["type"] in ("generation_request","pdf_request","tool_start")
                                 for event in self.ws.send_json.await_args_list))

    def test_drafts_do_not_override_other_actions(self):
        for text in ("Build a prompt editor", "Create a prompt library for the app",
                     "Review my system prompt and fix the app", "Write a prompt and then run it",
                     "Give me a prompt as a PDF", "Use this prompt to make a game",
                     "Explain prompt engineering", "Write a prompt for Gemini /deep_search"):
            self.assertFalse(bot_behavior.draft_instruction(text),text)

    async def test_custom_bot_checks_actual_builds(self):
        self.rows.append({**self.rows[0],"id":"studio","name":"Studio 47"})
        root=config.CONVERSATIONS_DIR.parent
        data={"name":"Demo","html":"<button>Tap</button>"}
        call=NS(index=0,id="app",function=NS(name="generate_app",arguments=json.dumps(data)))
        self.ask.side_effect=[stream(call=call)]
        with patch.multiple(config,OUTPUT_DIR=root,GENERATED_APPS_DIR=root/"apps"), \
                patch("brave_review.review",return_value={"passed":True}) as review:
            await agent.process_message("@Studio 47 /app Build a single HTML page with a button. File only.","studio",self.ws)
        review.assert_called_once()
        self.assertIn("openchat-checks",self.ask.await_args.kwargs["messages"][0]["content"])
        self.assertEqual(self.ask.await_count,1)

    async def test_app_only_delivers_checked_bundle_without_narration(self):
        root=config.CONVERSATIONS_DIR.parent
        data={"name":"New Test","files":[{"path":"index.html","content":"<h1>Hello</h1>"}]}
        call=NS(index=0,id="app1",function=NS(name="generate_app",arguments=json.dumps(data)))
        self.ask.side_effect=[stream(call=call)]
        with patch.multiple(config,OUTPUT_DIR=root,GENERATED_APPS_DIR=root/"apps"), \
                patch("brave_review.review",return_value={"passed":True}) as review:
            await agent.process_message("@Vibe Coder /app Build a page with Hello. File only.","page",self.ws)
        review.assert_called_once_with({"index.html":"<h1>Hello</h1>"},"index.html")
        self.assertEqual(self.ask.await_count,1)
        sent=[c.args[0] for c in self.ws.send_json.await_args_list]
        files=[m["name"] for m in sent if m["type"]=="file_generated"]
        self.assertEqual(len(files),2)
        self.assertTrue(files[0].endswith("_New-Test_preview.html"))
        self.assertTrue(files[1].endswith("_New-Test.zip"))
        self.assertTrue(history.load("page")[-1]["workflow"]["local_summary"])

    async def test_vibe_uses_available_app_budget(self):
        import usage
        for cap in (16384, 4096):
            with patch.object(config,"MAX_TOKENS",cap), patch.object(usage,"model_room",return_value=(65000,3)):
                self.ask.return_value=stream("Done")
                await agent.process_message("@Vibe Coder /app Build a game",str(cap),self.ws)
                opts=self.ask.await_args.kwargs
                self.assertEqual(opts["tool_choice"]["function"]["name"],"generate_app")
                self.assertEqual(opts["max_tokens"],cap)

    async def test_single_game_requires_interaction_before_release(self):
        root=config.CONVERSATIONS_DIR.parent
        def attempt(i):
            data={"name":"Play","html":"<button>"+str(i)+"</button>","_require_interaction":False}
            return stream(call=NS(index=0,id=str(i),function=NS(name="generate_app",arguments=json.dumps(data))))
        self.ask.side_effect=[attempt(1),attempt(2)]
        reports=[{"passed":True, "views":[{"test":t}]} for t in ("smoke","interaction plan")]
        with patch.multiple(config,OUTPUT_DIR=root,GENERATED_APPS_DIR=root/"apps"), \
                patch("brave_review.review",side_effect=reports) as review:
            await agent.process_message("@Vibe Coder /app Build a game in a single offline index.html. File only.","play",self.ws)
        self.assertEqual(review.call_count,2)
        self.assertEqual(self.ask.await_args.kwargs["tools"][0]["function"]["parameters"]["required"],["name","html"])
        self.assertIn("openchat-checks",str(self.ask.await_args.kwargs["messages"]))
        self.assertEqual(len(list((root/"apps").glob("*"))),1)
        self.assertEqual(next((root/"apps").glob("*/index.html")).read_text(),"<button>2</button>")
        self.assertFalse(agent.app_generator.single_page_request("Use separate files for index.html and app.js"))
        self.assertFalse(agent.app_generator.single_page_request("Build an Android game"))

    async def test_single_game_repairs_one_fragment_and_retests_final_html(self):
        root=config.CONVERSATIONS_DIR.parent
        def attempt(i, html, **kw):
            data={"name":"Demo","html":html,**kw}
            return stream(call=NS(index=0,id=str(i),function=NS(name="generate_app",arguments=json.dumps(data))))
        self.ask.side_effect=[attempt(1,"<button>Broken</button>"),
                              attempt(2,"",edits=[{"find":"Broken","replace":"Fixed"}])]
        with patch.multiple(config,OUTPUT_DIR=root,GENERATED_APPS_DIR=root/"apps"), \
                patch("brave_review.review",side_effect=[ValueError("Wrong label"),
                {"passed":True,"views":[{"test":"interaction plan"}]}]) as review:
            await agent.process_message("@Vibe Coder /app Build a game in a single offline index.html. File only.","edit",self.ws)
        self.assertEqual(review.call_count,2)
        self.assertEqual(next((root/"apps").glob("*/index.html")).read_text(),"<button>Fixed</button>")
        with self.assertRaises(ValueError):
            agent.app_generator.edit_page("aa",[{"find":"a","replace":"b"}])

    async def test_app_repair_only_releases_corrected_build(self):
        root=config.CONVERSATIONS_DIR.parent
        def attempt(i):
            data={"name":"Counter","files":[{"path":"index.html","content":"<button>"+str(i)+"</button>"}],
                  "_brave_review":False}
            return stream(call=NS(index=0,id=str(i),function=NS(name="generate_app",arguments=json.dumps(data))))
        self.ask.side_effect=[attempt(1),attempt(2)]
        with patch.multiple(config,OUTPUT_DIR=root,GENERATED_APPS_DIR=root/"apps"), \
                patch("brave_review.review",side_effect=[ValueError("button failed"), {"passed":True}]) as review:
            await agent.process_message("@Vibe Coder /app Build a counter. File only.","repair",self.ws)
        self.assertEqual(review.call_count,2)
        self.assertEqual(self.ask.await_args_list[1].kwargs["tool_choice"]["function"]["name"],"generate_app")
        self.assertIn("button failed", str(self.ask.await_args_list[1].kwargs["messages"]))
        self.assertEqual(len(list((root/"apps").glob("*"))),1)
        self.assertEqual(next((root/"apps").glob("*/index.html")).read_text(),"<button>2</button>")
        self.assertEqual(len(list(root.glob("*Counter.zip"))),1)

    async def test_identical_invalid_export_stops_after_one_correction_attempt(self):
        def attempt(i):
            return stream(call=NS(index=0,id=str(i),function=NS(name="generate_ppt",arguments='{"sections":[]}')))
        self.ask.side_effect=[attempt(1),attempt(2)]
        render=AsyncMock(return_value={"error":"Missing content"})
        with patch.dict(agent.TOOL_EXECUTORS,generate_ppt=render):
            await agent.process_message("@Creative Head /ppt Build four slides","repeated",self.ws)
        self.assertEqual(self.ask.await_count,2)
        self.assertEqual(render.await_count,1)
        self.assertEqual(history.load("repeated")[-1]["workflow"]["missing"],["generate_ppt"])
        self.assertFalse(any(c.args[0]["type"]=="file_generated" for c in self.ws.send_json.await_args_list))

    async def test_lightning_answer_budget(self):
        for mode in ("Balanced","Fast","Precise"):
            self.ask.return_value=stream("Ready.")
            await agent.process_message("@Head of all Prepare a plan",mode,self.ws,mode)
            call=self.ask.await_args.kwargs
            if mode=="Precise":
                self.assertNotIn("extra_body",call)
            else:
                self.assertFalse(call["extra_body"]["chat_template_kwargs"]["enable_thinking"])

    async def test_precise_reasoning_only_retry(self):
        class Exhausted:
            async def close(self): pass
            async def __aiter__(self):
                yield NS(choices=[NS(delta=NS(content=None,reasoning_content="internal",tool_calls=None),
                                     finish_reason="length")])
        self.ask.side_effect=[Exhausted(),stream("The review starts at 14:30.")]
        with patch.object(agent,"RETRY_PAUSE",0):
            await agent.process_message("@Head of all Prepare a schedule","recover",self.ws,"Precise")
        self.assertEqual(self.ask.await_count,2)
        self.assertFalse(self.ask.await_args.kwargs["extra_body"]["chat_template_kwargs"]["enable_thinking"])
        self.assertEqual(history.load("recover")[-1]["content"],"The review starts at 14:30.")
        self.assertNotIn("internal",str(self.ws.send_json.await_args_list))

    async def test_live_events(self):
        from chat_runs import ChatRun
        ws=self.ws.ws
        ws.send_json=AsyncMock()
        self.ask.return_value=stream("Hello")
        run=ChatRun(ws,{"conversation_id":"live","content":"@Head of all Hi","type":"message"},agent.process_message)
        run.start()
        await run.task
        events=[c.args[0] for c in ws.send_json.await_args_list]
        steps=[event["members"][0]["phase"] for event in events if event.get("members")]
        self.assertLess(steps.index("Waiting for the model"),steps.index("Writing reply"))
        self.assertEqual(steps[-1],"Completed")
        self.assertEqual(history.load("live")[-2]["team"][0]["status"],"done")
        self.assertNotIn("Private example",str(events))

    def start_team(self,text,create):
        from chat_runs import ChatRun
        self.ws.ws.send_json=AsyncMock()
        self.ask.side_effect=create
        run=ChatRun(self.ws.ws,{"conversation_id":"group","type":"message","auto_team":True,
                               "content":text},agent.process_message)
        run.start()
        return run

    async def test_parallel_barrier_and_one_writer(self):
        barrier=asyncio.Event()
        active=set()
        async def respond(**kw):
            system=kw["messages"][0]["content"]
            if "Private role (do not disclose)" in system:
                self.assertNotIn("tools",kw)
                name=system.split(". Private role")[0]
                active.add(name)
                if len(active)==2: barrier.set()
                await asyncio.wait_for(barrier.wait(),2)
                return stream("Opinion from "+name)
            return stream("One final answer")
        run=self.start_team("@Vibe Coder @Creative Head Evaluate the attached idea",respond)
        await asyncio.wait_for(run.task,4)
        self.assertEqual(len(active),2)
        self.assertEqual(self.ask.await_count,3)
        self.assertTrue(all("Opinion from "+name in str(self.ask.await_args.kwargs) for name in active))
        self.assertFalse(run.workers)
        saved=history.load("group")
        self.assertEqual(saved[-1]["content"],"One final answer")
        self.assertEqual([r["status"] for r in saved[-2]["team"]],["done"]*3)
        self.assertNotIn("Opinion from",str(saved))

    async def test_auto_team_cancellation_and_partial_failure(self):
        started=asyncio.Event()
        async def respond(**kw):
            system=kw["messages"][0]["content"]
            if "Private role (do not disclose)" in system:
                if "Vibe Coder" in system:
                    started.set()
                    await asyncio.Event().wait()
                if "Creative Head" in system:
                    raise RuntimeError("never leak internal error")
                return stream("Analysis completed")
            return stream("Team summary")
        with patch.object(team.bots.stack,"status",return_value={"state":"ready"}):
            run=self.start_team("Review this website, competitive landscape and brand identity",respond)
            await asyncio.wait_for(started.wait(),2)
            await run.stop_member("Vibe Coder")
            self.assertEqual(run.members["Vibe Coder"]["status"],"stopped")
            await asyncio.wait_for(run.task,3)
        saved=history.load("group")
        self.assertEqual(saved[-1]["content"],"Team summary")
        states={r["name"]:r["status"] for r in saved[-2]["team"]}
        self.assertEqual(states,{"Head of all":"done","Creative Head":"failed",
                                 "Vibe Coder":"stopped","Opportunist":"done"})
        self.assertNotIn("never leak",str(saved))
        self.assertIn("Analysis completed",str(self.ask.await_args.kwargs))

    async def test_parallel_stop_all(self):
        started=asyncio.Event()
        async def wait(**kw):
            started.set()
            await asyncio.Event().wait()
        run=self.start_team("@Vibe Coder @Creative Head Review",wait)
        await asyncio.wait_for(started.wait(),2)
        await run.cancel()
        self.assertFalse(run.workers)
        self.assertEqual(history.load("group")[-1]["role"],"user")
        self.assertTrue(all(m["status"]=="stopped" for m in history.load("group")[-1]["team"]))

    async def test_shared_search_before_reviews(self):
        observed=[]
        search=AsyncMock(return_value={"results":[{"url":"https://example.org", "snippet":"fixture-472"}]})
        async def reply(**kw):
            if not search.await_count:
                return stream(call=NS(index=0,id="search",function=NS(
                    name="web_search",arguments='{"query":"sample"}')))
            if "Private role (do not disclose)" in kw["messages"][0]["content"]:
                observed.append(str(kw["messages"]))
                return stream("Source reviewed.")
            return stream("Combined findings")
        with patch.dict(agent.TOOL_EXECUTORS,web_search=search):
            run=self.start_team("@Patent Searcher @Opportunist /search sample",reply)
            await run.task
        search.assert_awaited_once()
        self.assertEqual(len(observed),2)
        self.assertTrue(all("fixture-472" in observation for observation in observed))
        self.assertEqual(history.load("group")[-1]["content"],"Combined findings")

    async def test_roster_requires_pairing_and_never_returns_profile(self):
        from test_file_boundaries import main,local_test_client,unlock_client
        with local_test_client() as client:
            self.assertEqual(client.post("/api/bots/team").status_code,401)
            unlock_client(client)
            with patch.object(main.team.bots,"linked_session",AsyncMock(return_value=("local",30))), \
                    patch.object(main.team,"fetch",AsyncMock(return_value=[{**self.rows[0],"instructions":"hidden"}])):
                response=client.post("/api/bots/team")
                self.assertEqual(response.json(),[{"name":"Head of all"}])
                spaces=[{"id":"a","name":"Personal",
                         "bots":[{**self.rows[0],"instructions":"hidden","status":"running",
                                  "preview":"First\nmessage", "color":"https://example.org/external"}],
                         "groups":[{"id":"group","name":"Boss's Group","unread":True,
                                    "members":self.rows,"preview":"A team reply","updatedAt":"2026-12-24T12:00:00Z"}]}]
                with patch.object(main.team,"sidebar_spaces",AsyncMock(return_value=spaces)):
                    sidebar=client.post("/api/bots/team?view=sidebar")
                direct,group=sidebar.json()
                self.assertEqual(direct["preview"],"First message")
                self.assertEqual(direct["status"],"running")
                self.assertEqual(group["kind"],"group")
                self.assertEqual(group["memberCount"],5)
                self.assertEqual(len(group["members"]),2)
                self.assertTrue(group["unread"])
                self.assertEqual(group["updatedAt"],"2026-12-24T12:00:00Z")
                for private in ("hidden","provider","model","example.org"):
                    self.assertNotIn(private,sidebar.text)
                self.assertEqual(sidebar.headers["Cache-Control"],"no-store")
                self.assertIn("HttpOnly",response.headers["set-cookie"])
                self.assertEqual(client.post("/api/bots/team",headers={"Origin":"https://example.org"}).status_code,403)

    def test_sidebar_respects_pins_sections_and_spaces(self):
        data=team.sidebar_rows([
            {"id":"personal","name":"Personal","botSections":[{"id":"a","name":"Team"}],
             "bots":[{"id":"b","name":"One"},{"id":"c","name":"Two","sectionId":"a"}],
             "groups":[{"id":"g","name":"Group","pinned":True,"members":[{"name":"One"}]}]},
            {"id":"office","name":"Office","bots":[],"groups":[{"id":"g2","name":"Crew"}]}])
        self.assertEqual([row["id"] for row in data],["g","c","b","g2"])
        self.assertEqual([row["heading"] for row in data],
                         ["Personal · Pinned","Personal · Team","Personal · Unassigned","Office"])
        self.assertEqual(data[0]["preview"],"One")

    async def test_low_budget_prioritizes_answer(self):
        async def reply(**kw):return stream("Only lead")
        with patch.object(config,"TASK_CALL_LIMIT",1):
            run=self.start_team("@Vibe Coder @Opportunist Review",reply)
            await run.task
        self.assertEqual(self.ask.await_count,1)
        self.assertEqual(history.load("group")[-1]["content"],"Only lead")
        self.assertEqual([r["status"] for r in run.board()],["done","skipped","skipped"])

    async def test_file_scope(self):
        files=team.chat_files([
            {"role":"user","attachments":[{"name":"source.csv","stored_filename":"abc.csv"}]},
            {"role":"assistant","tool_calls":[{"id":"s","function":{"name":"web_search"}}]},
            {"role":"tool","tool_call_id":"s","content":'{"file":"private.txt"}'},
            {"role":"assistant","content":"Done"},
            {"role":"user","content":"make a file"},
            {"role":"assistant","delivered_files":["done.html"]}])
        self.assertEqual(team.reference(files,"source.csv"),"uploads/abc.csv")
        self.assertEqual(team.reference(files,"done.html"),"outputs/done.html")
        for f in ("private.txt","../done.html","outputs/abc.csv"):
            with self.assertRaises(ValueError):
                team.reference(files,f)

    async def test_export_and_read(self):
        def call(name,args):
            return stream(call=NS(index=0,id="a",function=NS(name=name,arguments=json.dumps(args))))
        self.ask.side_effect=[call("generate_doc",{"title":"Studio"}),stream("Ready."),
                              call("read_file",{"filepath":"studio.docx"}),stream("Summary")]
        generate=AsyncMock(return_value={"file":"studio.docx"})
        read=AsyncMock(return_value={"content":"Studio report"})
        with patch.dict(agent.TOOL_EXECUTORS,generate_doc=generate,read_file=read):
            await agent.process_message("@Creative Head /docx Studio","files",self.ws)
            await agent.process_message("@Vibe Coder Read studio.docx","files",self.ws)
        generate.assert_awaited_once()
        self.assertEqual(read.await_args.kwargs["filepath"],"outputs/studio.docx")
        self.assertEqual(history.load("files")[-1]["content"],"Summary")
        self.assertEqual(sum(c.args[0]["type"]=="file_generated" for c in self.ws.send_json.await_args_list),1)

    async def test_file_snapshot(self):
        self.ws.draft=[{"role":"system","content":"original"},
            {"role":"user","content":"@Creative Head Summarize this",
             "artifact":{"name":"Example.txt","text":"Snapshot-42","partial":False}}]
        self.ask.return_value=stream("Summary")
        await agent.process_message(None,"saved",self.ws)
        self.assertIn("Snapshot-42",str(self.ask.await_args.kwargs["messages"]))
        self.assertFalse(self.ask.await_args.kwargs.get("tools"))

    async def test_unknown_and_ambiguous(self):
        with self.assertRaisesRegex(ValueError,"Unknown bot"):
            await agent.process_message("@Unknown hi","bad",self.ws)
        with self.assertRaisesRegex(ValueError,"More than one"):
            team.mention("@Head of all hi",self.rows*2)
        self.create.assert_not_called()
        self.ask.assert_not_called()

    async def test_routing_boundaries(self):
        cases = {"Research recent patents":["Patent Searcher"],"Build a website":["Vibe Coder"],
                 "Prepare a presentation":["Creative Head"],"Research market size":["Opportunist"],
                 "Coordinate my team":["Head of all"],"hello":[],"What is a patent?":[],
                 "How do I build a website?":[],"Summarize this\nbuild a website":[],
                 "Review patents without bots":[],"/ppt overview":["Creative Head"]}
        for text,expected in cases.items():
            self.assertEqual(team.route(text),expected,text)
        self.ws.request["auto_team"]=True
        with patch.object(team.bots.stack,"status",return_value={"state":"ready"}):
            selected,_ = await team.resolve(self.ws,"Review this patent")
            self.assertEqual(selected.name,"Patent Searcher")
            self.ws.request["provider"]="gemini"
            self.assertIsNone((await team.resolve(self.ws,"Review this patent"))[0])
            selected,_=await team.resolve(self.ws,"@Vibe Coder Review this patent")
            self.assertEqual(selected.name,"Vibe Coder")
            self.ws.request={"auto_team":False}
            self.assertIsNone((await team.resolve(self.ws,"Review this patent"))[0])
        with patch.object(team.bots.stack,"status",return_value={"state":"off"}):
            self.ws.request={"auto_team":True}
            self.assertIsNone((await team.resolve(self.ws,"Review this patent"))[0])
