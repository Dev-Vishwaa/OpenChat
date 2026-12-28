"""Offline checks for consistent, editable visual layouts."""
import asyncio
from io import BytesIO
import unittest
from unittest.mock import MagicMock, patch

from bs4 import BeautifulSoup
from docx import Document
from openpyxl import load_workbook
from pptx import Presentation
from pptx.enum.text import PP_ALIGN

from test_file_boundaries import config
import generation_styles as styles
from tools import image_generator, office, pdf_design
from visual_themes import DIRECTIONS


class DesignRules(unittest.TestCase):
    def test_native_agendas_and_chart_labels(self):
        items=["9 am – Doors open","10:15 – Tour","1 pm – Workshops"]
        section=[{"heading":"Schedule","bullets":items}]
        doc=Document(BytesIO(office.template("docx","Open day",section,[])))
        self.assertIn("9 am\tDoors open",[p.text for p in doc.paragraphs])
        deck=Presentation(BytesIO(office.template("pptx","Open day",section,[])))
        self.assertIn("10:15",[s.text for s in deck.slides[1].shapes if s.has_text_frame])
        html,_=pdf_design.prepare("<h1>Agenda</h1><ul>"+"".join("<li>"+s+"</li>" for s in items)+"</ul>","grove")
        self.assertEqual(len(BeautifulSoup(html,"html.parser").select(".agenda li strong")),3)
        rows=[["Day","Seats"],["Fri",30],["Sat",48]]
        book=load_workbook(BytesIO(office.template("xlsx","Weekend",[],rows,chart="bar")))
        self.assertTrue(book.active._charts[0].dLbls.showVal)
        book.close()

    def test_art_directions_are_selectable_across_formats(self):
        for name, palette in DIRECTIONS.items():
            with self.subTest(theme=name):
                for tool in styles.LABEL:
                    self.assertEqual(styles.choose(tool, f"Use {name} style for a technical report"), name)
                source = "<h1>Reservations</h1><p>April</p><table><tr><th>Seats</th></tr><tr><td>9</td></tr></table>"
                html, _ = pdf_design.prepare(source, name)
                page = BeautifulSoup(html, "html.parser")
                self.assertTrue(page.select_one(".print-cover img")["src"].startswith("data:image/jpeg;base64,"))
                self.assertIn(palette.ink, page.style.string)
                self.assertEqual(len(page.select(".numeric-column")), 2)
                self.assertEqual(page.h1.text, "Reservations")

    def test_avoid_decorating_minimal_or_already_illustrated_documents(self):
        source = "<h1>Visit</h1><svg><circle r='5'/></svg>"
        self.assertNotIn("data:image/jpeg", pdf_design.prepare(source, "grove")[0])
        doc = Document(BytesIO(office.template("docx", "Letter", [{"body":"Dear Jo,"}], [], theme="minimal")))
        self.assertFalse(doc.inline_shapes)

    def test_editable_slide_grid_typography_and_paginated_table(self):
        sections = [
            {"heading":"Next steps", "bullets":["1. Reserve space", "2. Send reminders", "3. Check kits"]},
            {"heading":"Friday reservations show how much room we still have for new members at the studio",
             "layout":"bar", "table":[["Day","Seats"],["Thursday",3],["Friday",8]]},
            {"heading":"Available places", "table":[["Session","Seats"]] +
             [[f"Session {i}", None if i == 1 else i] for i in range(1,24)]},
        ]
        deck = Presentation(BytesIO(office.template("pptx", "Studio", sections, [], theme="grove")))
        self.assertGreater(len(deck.slides), 4)
        styles_seen = set()
        for i, slide in enumerate(deck.slides):
            if i:
                heading = slide.shapes[0]
                p = heading.text_frame.paragraphs[0]
                styles_seen.add((heading.left, heading.top, p.font.name, p.font.size))
            for shape in slide.shapes:
                self.assertGreaterEqual(min(shape.left,shape.top), 0)
                self.assertLessEqual(shape.left+shape.width, deck.slide_width)
                self.assertLessEqual(shape.top+shape.height, deck.slide_height)
                if shape.has_table:
                    self.assertEqual(shape.table.cell(0,1).text_frame.paragraphs[0].alignment, PP_ALIGN.RIGHT)
        self.assertEqual(len(styles_seen), 1)
        labels = [s for s in deck.slides[1].shapes if s.has_text_frame and s.text in
                  ("Reserve space", "Send reminders", "Check kits")]
        self.assertEqual(len(labels), 3)
        self.assertEqual(len({(s.top, s.width) for s in labels}), 1)
        chart = next(s.chart for s in deck.slides[2].shapes if s.has_chart)
        self.assertEqual(str(chart.series[0].format.fill.fore_color.rgb), DIRECTIONS["grove"].accent)

    def test_word_styles_and_page_fields(self):
        sections = [{"heading":"Planning", "body":"Keep **five** seats open."},
                    {"heading":"Setup", "bullets":["• Move the rack", "- Call Jo"]}]
        doc = Document(BytesIO(office.template("docx", "Studio", sections, [], theme="atelier")))
        self.assertEqual(len(doc.inline_shapes), 1)
        self.assertEqual(doc.styles["Heading 1"].font.name, DIRECTIONS["atelier"].heading)
        self.assertEqual([p.text for p in doc.paragraphs if p.style.name=="Heading 1"], ["Planning","Setup"])
        self.assertEqual([p.text for p in doc.paragraphs if p.style.name=="List Bullet"], ["Move the rack","Call Jo"])
        self.assertIn("NUMPAGES", doc.sections[0].footer._element.xml)

    def test_excel_chart_and_formula_units(self):
        rows = [["Session","Seats","Booked"],["Printing",20,16],["Collage",18,14]]
        for kind in ("bar","line"):
            data = office.template("xlsx","Reservations",[],rows,chart=kind,theme="prism",calculations=[
                {"left":"Seats", "right":"Booked", "operation":"subtract", "name":"Available"}])
            ws = load_workbook(BytesIO(data)).active
            self.assertEqual(ws["D2"].number_format, ws["B2"].number_format)
            chart = ws._charts[0]
            self.assertGreaterEqual(chart.anchor._from.row, len(rows))
            self.assertFalse(chart.legend.overlay)
            self.assertFalse(chart.title.overlay)
            props = chart.series[0].graphicalProperties
            self.assertEqual((props if kind=="bar" else props.line).solidFill.srgbClr, DIRECTIONS["prism"].accent)

    def test_image_prompt_keeps_medium_and_adds_only_one_direction(self):
        self.assertEqual(styles.choose("generate_image","Watercolor of a forest"), "watercolor")
        self.assertEqual(styles.choose("generate_image","Bauhaus illustration of a forest"), "bauhaus")
        direction = DIRECTIONS["prism"].art
        prompt = image_generator.compose_prompt("A glass sculpture", "prism")
        with patch.multiple(config, NEMOTRON_API_KEY="local-test", IMAGE_MODEL="stabilityai/stable-diffusion-xl"), \
             patch.object(image_generator.httpx, "AsyncClient") as client:
            stream = MagicMock(side_effect=RuntimeError("offline mock"))
            client.return_value.__aenter__.return_value.stream = stream
            asyncio.run(image_generator.execute(prompt=prompt, theme="prism"))
            sent = stream.call_args.kwargs["json"]["text_prompts"][0]["text"]
            self.assertEqual(sent.count(direction), 1)
            self.assertTrue(sent.startswith("A glass sculpture"))
