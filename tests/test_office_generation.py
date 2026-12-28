"""Offline checks for native Office styles, prompts, previews and final publication."""
import asyncio
from io import BytesIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from test_file_boundaries import config
from docx import Document
from pptx import Presentation
from openpyxl import load_workbook
from tools import office, code_executor, preview_generator, app_generator
import generation_styles as styles
import pdf_delivery


class FileGeneration(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.multiple(config, OUTPUT_DIR=self.root, GENERATED_APPS_DIR=self.root/"apps"))

    def create(self, kind, **options):
        result = asyncio.run(office.generate(kind, "summer."+kind, **options))
        self.assertNotIn("error", result, result)
        self.assertFalse(result["file"].endswith("."+kind+"."+kind))
        preview = preview_generator.generate_preview(result["file"])
        self.assertTrue(preview["success"], preview)
        return result, self.root/result["file"], preview["content"]

    def test_automatic_picks_override_and_followup(self):
        for request, tool, theme in [
            ("Make a PowerPoint for a board memo", "generate_ppt", "executive"),
            ("Create a technical Word document", "generate_doc", "technical"),
            ("Make an Excel inventory tracker", "generate_excel", "tracker"),
            ("Build an Excel budget", "generate_excel", "finance"),
            ("Design a portfolio website", "generate_app", "portfolio"),
            ("Create a watercolor image", "generate_image", "watercolor"),
            ("Make a technical presentation in minimal style", "generate_ppt", "minimal"),
        ]:
            with self.subTest(request=request):
                prompt = {"role":"user","content":request}
                self.assertEqual(styles.request([prompt]).get(tool), theme)
                prompt["activity"] = {"steps":[{"tool":tool, "style":theme, "status":"done"}]}
                self.assertEqual(styles.request([prompt, {"role":"user","content":"redo it"}]), {tool:theme})
        self.assertEqual(styles.request([{"role":"user","content":"Read my spreadsheet"}]), {})

    def test_word_content_order_styles_and_tables(self):
        result, path, html = self.create("docx", title="Research report", subtitle="Pilot with five readers",
            sections=[{"heading":"Method","body":"Each reader tried **two** covers.",
                       "bullets":["Look for the author name.", "Find the edition."],
                       "table":[["Label","Seconds"],["Blue",10],["Red",14]],
                       "takeaway":"Readers found blue faster."},
                      {"heading":"Limitations","body":"Five readers cannot represent all users."}])
        self.assertEqual(result["style"], "research")
        doc = Document(path)
        self.assertEqual(len(doc.tables), 1)
        self.assertEqual(doc.tables[0].cell(2,1).text, "14")
        self.assertIn("w:tblHeader", doc.tables[0]._tbl.xml)
        self.assertIn("PAGE", doc.sections[0].footer._element.xml)
        self.assertEqual(doc.styles["Title"].font.name, "Cambria")
        self.assertIn("List Bullet", [p.style.name for p in doc.paragraphs])
        self.assertLess(html.index("Seconds"), html.index("Limitations"))
        self.assertLess(html.index("Red"), html.index("Readers found"))

    def test_powerpoint_charts_tables_notes_and_bounds(self):
        result, path, html = self.create("pptx", title="Studio project plan", subtitle="Saturday workshops",
            sections=[{"heading":"Weekend sessions filled first", "layout":"bar", "notes":"Ask about staff availability.",
                       "table":[["Time","Bookings"],["Saturday",25],["Monday",12]]},
                      {"heading":"Room options", "table":[["Room","Capacity"],["Loft",20],["Hall",60]]},
                      {"heading":"Open the hall on Saturdays", "bullets":["Book two sessions.","Check attendance."]}])
        deck = Presentation(path)
        self.assertEqual(len(deck.slides), 4)
        self.assertEqual(result["count"], 4)
        self.assertAlmostEqual(deck.slide_width / deck.slide_height, 16/9, places=4)
        chart = next(s.chart for s in deck.slides[1].shapes if s.has_chart)
        self.assertEqual(list(chart.series[0].values), [25,12])
        self.assertIn("staff availability", deck.slides[1].notes_slide.notes_text_frame.text)
        self.assertIn("Bookings",html)
        self.assertIn("Saturday",html)
        self.assertIn("Loft",html)
        for slide in deck.slides:
            for shape in slide.shapes:
                self.assertLessEqual(shape.left+shape.width, deck.slide_width)
                self.assertLessEqual(shape.top+shape.height, deck.slide_height)

    def test_stringified_ppt_sections_and_separately_wrapped_rows(self):
        from tools import office_input
        table = [["Group","Description"],["First",'Keep ]], [[ and "quotes"'],["Second","Last cell"]]
        rows = ", ".join(json.dumps([row]) for row in table)
        malformed = '[{"heading":"Options","table":' + rows + '],"notes":"Explain both choices."}]'
        self.assertEqual(office_input.decode(malformed)[0]["table"], table)
        result, path, html = self.create("pptx", title="Available options", sections=malformed)
        self.assertEqual(result["count"],2)
        deck = Presentation(path)
        grid = next(s.table for s in deck.slides[1].shapes if s.has_table)
        self.assertEqual([[c.text for c in r.cells] for r in grid.rows],table)
        self.assertEqual(deck.slides[1].notes_slide.notes_text_frame.text,"Explain both choices.")
        self.assertIn("Last cell",html)

    def test_alternate_chart_data_keys_preserve_text_and_numbers(self):
        items = [{"heading":"Travel options","chart":"bar","chartData":[["Route","Change"],["North","At the park"]]},
                 {"heading":"Travel times","chart":"bar","chartData":[["Route","Hours"],["North",2]]}]
        result, path, html = self.create("pptx",title="Routes",sections=json.dumps(items))
        deck = Presentation(path)
        self.assertEqual(result["count"],3)
        self.assertTrue(any(s.has_table for s in deck.slides[1].shapes))
        self.assertTrue(any(s.has_chart for s in deck.slides[2].shapes))
        self.assertIn("At the park",html)

    def test_truncated_or_mixed_rows_never_create_a_partial_file(self):
        for malformed in ['[{"heading":"Short","table":[["A","B"]], [["C","D"',
                          '[{"heading":"Uneven","table":[["A","B"]], [["C"]]]}]',
                          '[{"heading":"Broken","table":[["A"]], [["B"]], [["C"],["D"]]]}]']:
            result = asyncio.run(office.generate("pptx","reject",sections=malformed))
            self.assertIn("error",result)
        self.assertFalse(list(self.root.iterdir()))

    def test_long_slides_keep_last_line_and_repeat_headers(self):
        data = office.template("pptx","Review",[
            {"heading":"Outcomes","body":"A measured change. " * 130 + "Final sentence."},
            {"heading":"Breakdown","table":[["Name","Hours"], *[[str(i), i] for i in range(23)]]}
        ], [])
        slides = Presentation(BytesIO(data)).slides
        self.assertGreater(len(slides), 5)
        self.assertIn("Final sentence.", " ".join(s.text for slide in slides for s in slide.shapes if s.has_text_frame))
        tables = [s.table for slide in slides for s in slide.shapes if s.has_table]
        self.assertTrue(all(t.cell(0,0).text == "Name" for t in tables))
        self.assertEqual(sum(len(t.rows)-1 for t in tables), 23)

    def test_xlsx_calculations_types_and_protected_text(self):
        result,path,html = self.create("xlsx",title="Operating budget",sheets=[
            {"name":"Costs","rows":[["Item","Planned","Actual"],["Lighting",120,90],["Print",250,280]],
             "calculations":[{"name":"Variance","left":"Actual","right":"Planned","operation":"subtract"}],
             "formats":["text","USD","USD","USD"],"totals":["Actual","Variance"],"chart":"bar"},
            {"name":"Log","rows":[["Date","Note"],["2026-05-01","=1+2"]]}])
        self.assertEqual(result["style"],"finance")
        book = load_workbook(path)
        self.assertEqual(book.sheetnames, ["Costs","Log"])
        ws = book.active
        self.assertEqual(ws.auto_filter.ref,"A1:D3")
        self.assertIn("C2-B2",ws["D2"].value)
        self.assertEqual(ws["D4"].value,"=SUBTOTAL(109,D2:D3)")
        self.assertEqual(ws["D2"].data_type,"f")
        self.assertIn("$",ws["C3"].number_format)
        self.assertEqual(len(ws._charts),1)
        self.assertTrue(book["Log"]["A2"].is_date)
        self.assertEqual(book["Log"]["B2"].data_type,"s")
        self.assertIn("C2-B2",html)
        self.assertIn("=1+2",html)
        book.close()

    def test_generated_static_formula_and_totals_are_not_duplicated(self):
        rows = [["Class","Seats","Booked","Available"],["Pottery",24,19,5],
                ["Printing",20,16,4],["Collage",18,14,4],["Total",62,49,13]]
        spec = dict(rows=rows, calculations=[{"name":"Available","left":"Seats","right":"Booked",
                     "operation":"subtract"}],totals=["","",""],formats=["text","integer","integer","integer"])
        _, path, _ = self.create("xlsx",title="Workshop registrations",**spec)
        book=load_workbook(path)
        ws=book.active
        self.assertEqual((ws.max_row,ws.max_column),(5,4))
        self.assertIn("B2-C2",ws["D2"].value)
        self.assertEqual(ws["D5"].value,"=SUBTOTAL(109,D2:D4)")
        self.assertEqual(ws.auto_filter.ref,"A1:D4")
        book.close()
        rows[1][3]=6
        result=asyncio.run(office.generate("xlsx","conflict",**spec))
        self.assertIn("conflicts",result["error"])

    def test_worded_slide_target_and_event_specifics(self):
        import generation_styles as styles
        brief = "Make four slides for an open day on 14 June"
        self.assertEqual(styles.slide_count(brief),4)
        self.assertIsNone(styles.slide_count("Make about four slides"))
        self.assertIsNone(styles.slide_count("Make 3-5 slides"))
        self.assertFalse(styles.include_cover("One slide for an event"))
        with self.assertRaisesRegex(ValueError,"year and street address"):
            styles.check_event(brief,dict(subtitle="14 June 2025",sections=[{"body":"123 Arts Street"}]))
        styles.check_event(brief,dict(subtitle="14 June",sections=[{"body":"10 am welcome"}]))
        with self.assertRaisesRegex(ValueError,"registration policy"):
            styles.check_event(brief+". Entry is free.",dict(html_content="<p>No registration required</p>"))
        with self.assertRaisesRegex(ValueError,"refreshments"):
            styles.check_event(brief,dict(sections=[{"body":"Welcome and refreshments"}]))
        styles.check_event(brief+". No registration needed.",dict(html_content="<p>No registration required</p>"))
        styles.check_event(brief+" 2025, 123 Arts Street",dict(html_content="<h1>14 June 2025</h1><p>123 Arts Street</p>"))
        result = asyncio.run(office.generate("pptx","short",title="Studio day",sections=[
            {"heading":"Programme","body":"Join us for pottery."}],_brief=brief))
        self.assertIn("Requested 4 slides",result["error"])

    def test_numbered_cover_and_dark_deck(self):
        brief="Make four slides including the cover. Dark navy and amber theme. Supplied figures only."
        spec=styles.office_spec("generate_ppt",brief)["function"]["parameters"]["properties"]["sections"]
        self.assertEqual((spec["minItems"],spec["maxItems"]),(3,3))
        self.assertNotIn("maxItems",styles.office_spec("generate_ppt")["function"]["parameters"]["properties"]["sections"])
        sections=[{"heading":"Pilot purpose","body":"Open in the evening.","notes":"Keep access in mind."},
                  {"heading":"Visits","table":[["Period","Visits"],["Before",400],["After",500]]},
                  {"heading":"Attendance","bullets":["80 before","120 after"]},
                  {"heading":"Next steps","body":"Measure progress weekly."}]
        result,path,_=self.create("pptx",title="Library",_brief=brief,sections=sections)
        slides=Presentation(path).slides
        self.assertEqual(len(slides),4)
        self.assertIn("Open in the evening."," ".join(s.text for s in slides[0].shapes if s.has_text_frame))
        self.assertIn("Keep access",slides[0].notes_slide.notes_text_frame.text)
        for slide in slides:
            self.assertEqual(str(slide.background.fill.fore_color.rgb),"0B1C33")
            self.assertIn(b"FFBD51",slide._element.xml.encode())
        sections[0]["body"]="Open until 9 pm."
        with self.assertRaisesRegex(ValueError,"clock times"):
            office.template("pptx","Library",sections,None,_brief=brief)
        sections[0]={"heading":"A different exhibit","body":"Earlier published results"}
        with self.assertRaisesRegex(ValueError,"Requested 4 slides"):
            office.template("pptx","Library",sections,None,_brief=brief)

    def test_supplied_figures_avoid_hallucinated_schedule_and_denominators(self):
        brief="Given figures only. Sales before and after were 600 and 700."
        data=[{"heading":"Evening","body":"Total daily sales","notes":"","table":[],
               "bullets":["2-hour slot, 8\u202fpm–10\u202fpm","Before: 600 sales per day","After: 700 sales per day"]}]
        office.office_input.check_supplied_slides(brief,"Report","",data)
        self.assertEqual(data[0]["bullets"],["Before: 600 sales","After: 700 sales"])
        self.assertEqual(data[0]["body"],"Total sales")
        data[0]["bullets"]=["Hours at 7\u202fpm, 600 sales per day"]
        with self.assertRaisesRegex(ValueError,"clock times"):
            office.office_input.check_supplied_slides(brief,"Report","",data)
        office.office_input.check_supplied_slides(brief+" Per day at 7 pm.","Report","",data)
        self.assertIn("per day",data[0]["bullets"][0])

    def test_repeated_comparison_and_missing_table_layout_hint(self):
        brief="Four slides including the cover. Given figures only. Before and after results."
        sections=[{"heading":"East side pilot","body":"Extended hours.",
                   "bullets":["Launch: 1\u202fOct\u202f2026","Hours: 6\u202fpm–10\u202fpm"]},
                  {"heading":"Visits","body":"Daily library visits","layout":"table",
                   "bullets":["Before: 400 visits/day","After: 500 visits/day","Increase: 25%"]},
                  {"heading":"Attendance","body":"Event attendance","bullets":["Before: 80 attendees/event",
                   "After: 120 attendees/event","Increase: 50\u202f%"],
                   "table":[["Metric","Before","After","Change"],["Attendance",80,120,"+50%"]]},
                  {"heading":"Next steps","body":"Track progress."}]
        data=office.template("pptx","East side library pilot",sections,None,_brief=brief)
        slides=Presentation(BytesIO(data)).slides
        self.assertEqual(len(slides),4)
        texts=" ".join(s.text for slide in slides for s in slide.shapes if s.has_text_frame)
        for value in ("2026","pm","/day","Daily","/event"):
            self.assertNotIn(value,texts)
        self.assertIn("400 visits",texts)
        self.assertTrue(any(s.has_table for s in slides[2].shapes))
        self.assertIn("80 attendees",slides[2].notes_slide.notes_text_frame.text)
        with self.assertRaisesRegex(ValueError,"Supply the slide's table"):
            office.template("pptx","East side library pilot",sections,None,_brief=brief+" Use tables.")

    def test_short_lead_and_five_points_fit_one_content_slide(self):
        result,_,_=self.create("pptx",title="Studio day",_brief="Create four slides",sections=[
            {"heading":"Schedule","body":"14 June","bullets":["Welcome at ten","Pottery at eleven",
             "Prints at one","Collage at three","Free entry"]},
            {"heading":"Morning","body":"Visit the pottery studio."},
            {"heading":"Afternoon","body":"Make a print."}])
        self.assertEqual(result["count"],4)

    def test_request_depth_and_slide_count(self):
        sections = [{"heading":"Fewer returns", "body":"Change the sizing guide."}]
        for kind, brief in [("docx","A comprehensive report"),("pptx","Make 7 slides")]:
            result = asyncio.run(office.generate(kind, "brief", sections=sections, _brief=brief))
            self.assertIn("error",result)
        result, _, _ = self.create("pptx", sections=sections, _brief="Make a 1-slide summary")
        self.assertEqual(result["count"], 1)

    def test_bad_content_is_rejected_without_artifacts(self):
        for kind,opts in [
            ("docx",{"sections":[{"heading":"Outcome"}]}),
            ("docx",{"sections":[{"body":"[Insert text here]"}]}),
            ("pptx",{"sections":[{"body":"Repeated advice."}]*2}),
            ("pptx",{"sections":[{"layout":"line","table":[["Label","Value"],["A","not numeric"]]}]}),
            ("xlsx",{"rows":[["One","Two"],[1]]}),
            ("xlsx",{"rows":[["One"],[1]],"totals":["Unknown"]}),
        ]:
            self.assertIn("error",asyncio.run(office.generate(kind,"reject",**opts)))
        with self.assertRaises(ValueError):
            buf = BytesIO()
            Document().save(buf)
            code_executor.store_artifact("empty.docx",buf.getvalue())
        self.assertFalse(list(self.root.iterdir()))

    def test_final_versions_per_type_and_stopped_turn(self):
        def file(name):
            return {"role":"tool","content":json.dumps({"file":name})}
        turn = [{"role":"user","content":"Create a Word report, Excel workbook and slides"},
                file("draft.docx"),file("draft.pptx"),file("costs.xlsx"),file("final.docx"),
                file("final.pptx"),{"role":"assistant","content":"Attached"}]
        self.assertEqual(set(pdf_delivery.final_outputs(turn)),{"final.docx","costs.xlsx","final.pptx"})
        self.assertEqual(pdf_delivery.final_outputs(turn[:-1]),[])
        self.assertEqual(pdf_delivery.for_display(turn)[0]["published_files"],pdf_delivery.final_outputs(turn))
        turn[0]["content"] = "Create two separate Word documents"
        self.assertIn("draft.docx",pdf_delivery.final_outputs(turn))

    def test_canvas_color_is_resolved_in_bundle_and_preview(self):
        import zipfile
        html="<style>:root {--night-sky:#123;}</style><canvas></canvas><script>\nctx.fillStyle = var_night_sky;\n</script>"
        result=asyncio.run(app_generator.execute(name="Night Sky",files=[{"path":"index.html","content":html}]))
        self.assertNotIn("error",result)
        with zipfile.ZipFile(self.root/result["file"]) as z:
            fixed=z.read("index.html").decode().replace("\r\n","\n")
        self.assertIn('getPropertyValue("--night-sky")',fixed)
        self.assertEqual(fixed,(self.root/result["preview_file"]).read_text("utf8"))
        explicit=html.replace("<script>","<script>const var_night_sky = 'red';")
        self.assertEqual(app_generator.check_inline_app(explicit),explicit)
        with self.assertRaisesRegex(ValueError,"Declare"):
            app_generator.check_inline_app(html.replace("--night-sky","--other"))

    @unittest.skipUnless(app_generator.shutil.which("node"), "Node not installed")
    def test_javascript_parse_error_never_published(self):
        bad=[{"path":"index.html","content":"<script>const = 2</script>"}]
        result=asyncio.run(app_generator.execute(name="test",files=bad))
        self.assertIn("Invalid inline JavaScript",result["error"])
        self.assertFalse(list(self.root.iterdir()))
        safe="<script type='module'>export const x = 1; throw new Error('never run')</script>"
        self.assertEqual(app_generator.check_inline_app(safe),safe)

    @unittest.skipUnless(app_generator.shutil.which("node"), "Node not installed")
    def test_inline_css_repair_only_at_parser_errors(self):
        doc = ('<style>:root{--ink:#ccc}</style><script type="application/json">"var(--ink)"</script>'
               '<script>const label="el.style.color=var(--ink)";</script>\r\n'
               '<script>/* 🐚 */\n el.style.color = active ? var(--ink) : var(--muted);\n</script>')
        fixed = doc.replace(" ? var(--ink) : var(--muted)", " ? 'var(--ink)' : 'var(--muted)'")
        self.assertEqual(app_generator.check_inline_app(doc),fixed)
        self.assertEqual(app_generator.check_inline_app(fixed),fixed)
        with self.assertRaisesRegex(ValueError, "HTML line 3"):
            app_generator.check_inline_app(doc.replace("el.style.color = active", "ctx.fillStyle = active"))
        with self.assertRaisesRegex(ValueError, "HTML line 4"):
            app_generator.check_inline_app(doc.replace("\n</script>", "\nconst = 1;</script>"))

    def test_static_app_missing_source_fails_before_writing(self):
        files = [{"path":"index.html","content":'<script src="main.js"></script>'}]
        result = asyncio.run(app_generator.execute(name="counter", files=files))
        self.assertIn("main.js",result["error"])
        self.assertFalse(list(self.root.iterdir()))
