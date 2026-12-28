"""Local print checks, retry limits and publication of just the chosen version."""
import asyncio
from io import BytesIO
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from test_file_boundaries import config
from docx import Document
from openpyxl import load_workbook
from pptx import Presentation
from tools import office, office_render, pdf_generator, print_quality as quality


class PrintQualityTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(config, "OUTPUT_DIR", self.root))
        self.enterContext(patch.dict(office_render._cache, clear=True))

    def test_geometry_rejects_collisions_but_keeps_kerning(self):
        normal = [(2,5,40,16,"Budget"),(39,5,80,16,"update")]
        self.assertFalse(quality.collisions(normal))
        self.assertTrue(quality.collisions(normal+[(7,6,45,17,"Revenue")]))
        with patch.object(quality,"_geometry",return_value=[(100,100,[(1,10,45,25,"#######")])]):
            self.assertIn("too wide",quality.inspect_print(b"","xlsx").issues[0])
            self.assertIn("differs", quality.inspect_print(b"","pptx",2).issues[0])

    def test_second_pass_keeps_text_and_seeds_preview(self):
        prints = [office_render.Render((), [("Word", b"first", [.7,.7], None)], False),
                  office_render.Render((), [("Word", b"second", [.7], None)], False)]
        with patch.object(office_render,"inspect_generated",side_effect=prints), \
             patch.object(quality,"inspect_office",side_effect=[quality.Review(2,(),True),quality.Review(1)]):
            result = asyncio.run(office.generate("docx","Report",sections=[{"body":"Keep every detail."}]))
        self.assertTrue(result["quality"]["repaired"])
        self.assertEqual(len(list(self.root.iterdir())),1)
        doc = Document(self.root/result["file"])
        self.assertEqual(doc.paragraphs[-1].text,"Keep every detail.")
        self.assertEqual(next(iter(office_render._cache.values())).parts[0][1], b"second")

    def test_unresolved_problem_does_not_publish_a_partial_file(self):
        with patch.object(office_render,"inspect_generated",return_value=object()) as render, \
             patch.object(quality,"inspect_office",return_value=quality.Review(1,("overlapping text",))):
            r = asyncio.run(office.generate("pptx","Review",sections=[{"body":"Use the Saturday schedule."}]))
        self.assertIn("overlapping",r["error"])
        self.assertEqual(render.call_count,2)
        self.assertEqual(list(self.root.iterdir()),[])

    def test_fallback_is_explicit(self):
        with patch.object(office_render,"inspect_generated",return_value=None):
            result = asyncio.run(office.generate("docx","Brief",sections=[{"body":"Open the north entrance."}]))
        self.assertEqual(result["quality"]["scope"], "structure")

    def test_wide_sheet_and_long_exhibit_remain_editable(self):
        book = load_workbook(BytesIO(office.template("xlsx","Totals",[],[
            [f"Column label {i}" for i in range(20)], list(range(20))])))
        self.assertGreater(book.active.page_setup.fitToWidth,1)
        self.assertEqual(book.active.cell(2,20).value,19)
        book.close()
        body = "Visits to the studio increased by 25 percent. " * 7
        deck = Presentation(BytesIO(office.template("pptx","Visits",[{
            "body":body,"table":[["Period","Visits"],["April",20],["May",25]],"layout":"bar"}],[])))
        shapes = [shape for slide in deck.slides for shape in slide.shapes]
        self.assertEqual(sum(getattr(s,"text","").count("Visits to") for s in shapes),7)
        self.assertEqual(sum(s.has_chart for s in shapes),1)

    def test_four_point_grid_and_continuations(self):
        items = ["Reserve the room","Confirm the time","Send the map","Check the supplies"]
        data = office.template("pptx","Workshop",[{"heading":"Preparation","bullets":items}],[])
        slide = Presentation(BytesIO(data)).slides[-1]
        boxes = [s for s in slide.shapes if getattr(s,"text","") in items]
        self.assertEqual([s.text for s in boxes],items)
        self.assertEqual(len({s.top for s in boxes}),2)
        self.assertEqual(len({s.left for s in boxes}),2)
        from tools.slide_layout import balance_lists
        groups = [[(i,"a",.6) for i in range(5)],[(5,"a",.6)]]
        balance_lists(groups)
        self.assertEqual([len(g) for g in groups],[3,3])
        self.assertEqual([i for g in groups for i,_,_ in g],list(range(6)))
        self.assertGreater(quality.balance([800,500]),quality.balance([1000,300]))

    def test_pdf_retry_and_final_gate(self):
        bad = quality.Review(1,("overlapping text",))
        with patch.object(pdf_generator,"inspect_print",side_effect=[bad, quality.Review(1)]) as check:
            result = asyncio.run(pdf_generator.execute("<h1>Attendance</h1><p>Thirty places available.</p>"))
        self.assertIn("file", result)
        self.assertEqual(check.call_count,2)
        with patch.object(pdf_generator,"inspect_print",return_value=bad):
            failed = asyncio.run(pdf_generator.execute("<h1>Refunds</h1><p>Close bookings.</p>"))
        self.assertIn("overlapping",failed["error"])
        self.assertEqual(len(list(self.root.iterdir())),1)
