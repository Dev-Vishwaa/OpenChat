"""Regression tests for PDF revisions, offline layout and checked publication."""
import asyncio
from io import BytesIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from test_file_boundaries import config
import pdf_delivery
import pdf_styles
from activity import Activity
from tools import pdf_generator as pdf
from pypdf import PdfReader
from bs4 import BeautifulSoup


def user(text):
    return {"role": "user", "content": text}


def result(**values):
    return {"role": "tool", "content": json.dumps(values)}


def answer(text="Attached."):
    return {"role": "assistant", "content": text}


class PublicationTests(unittest.TestCase):
    def test_a_style_revision_is_one_file_on_reload(self):
        for request in ("add proper images use different pdf style generate proper storyline",
                        "Redo the PDF and change its PDF layout",
                        "Make one PDF not 3 PDFs", "Create a single PDF with 3 reference files",
                        "Merge three PDFs into a single PDF",
                        "Create a three-page PDF with two different illustrations"):
            with self.subTest(request=request):
                turn = [user(request), result(file="one.pdf"), result(file="two.pdf"),
                        result(file="three.pdf"), answer()]
                self.assertEqual(pdf_delivery.for_display(turn)[0]["published_files"], ["three.pdf"])

    def test_distinct_revision_names_and_reopening_an_older_turn(self):
        messages = [user("Create a PDF"), result(file="draft.pdf"), result(file="final-v2.pdf"),
                    answer(), user("Create another PDF"), result(file="other.pdf"), answer()]
        display = pdf_delivery.for_display(messages)
        self.assertEqual(display[0]["published_pdfs"], ["final-v2.pdf"])
        self.assertEqual(display[4]["published_pdfs"], ["other.pdf"])
        self.assertNotIn("published_pdfs", messages[0])

    def test_requested_sets_and_non_pdf_artifacts_survive(self):
        for request in ("Make two separate PDFs", "Create one PDF per city", "Make 3 PDF files",
                        "A PDF for the team and a PDF for clients", "An individual PDF for each city",
                        "One PDF for school and one PDF for work", "Make 2 PDF"):
            with self.subTest(request=request):
                turn = [user(request), result(file="A.pdf"), result(file="B.pdf"), answer()]
                self.assertEqual(pdf_delivery.published_pdfs(turn), ["A.pdf", "B.pdf"])
        turn = [user("Create an export"), result(files=["a.pdf", "b.pdf", "x.csv"]), answer()]
        self.assertEqual(pdf_delivery.published_pdfs(turn), ["a.pdf", "b.pdf"])
        self.assertIsNone(pdf_delivery.published_pdfs([user("Just text"), answer()]))

    def test_stopped_unfinished_and_failed_calls_are_not_published_as_final(self):
        turn = [user("Create a PDF"), result(file="draft.pdf")]
        self.assertEqual(pdf_delivery.published_pdfs(turn), [])
        self.assertEqual(pdf_delivery.published_pdfs(turn + [dict(answer(), interrupted=True)]), [])
        turn += [result(file="broken.pdf", error="failed"), answer()]
        self.assertEqual(pdf_delivery.published_pdfs(turn), ["draft.pdf"])


class PrintTests(unittest.TestCase):
    def test_prompt_style_selection_and_explicit_overrides(self):
        requests = {
            "atelier": "Make a luxury fragrance PDF",
            "prism": "Design a PDF for a technology launch",
            "grove": "Make a forest conservation PDF",
            "bauhaus": "Create a design festival PDF",
            "blueprint": "Create an architectural PDF",
            "executive": "Create a PDF project roadmap for the board",
            "technical": "Make a Python API reference PDF",
            "minimal": "Write my resume as a PDF",
            "editorial": "Make an illustrated philosophy essay PDF",
            "poster": "Make a flyer PDF for a cooking workshop",
            "culinary": "Build a recipe PDF with ingredients",
            "finance": "Make a cash flow PDF",
            "workbook": "Convert this into a worksheet PDF about Python",
            "research": "Write a research report on finance in PDF",
            "travel": "Make a PDF itinerary for a weekend getaway",
        }
        self.assertEqual(set(requests), set(pdf_styles.STYLES))
        for style, request in requests.items():
            with self.subTest(style=style):
                self.assertEqual(pdf_styles.request_style([user(request)]), style)
                self.assertIn(style, pdf_styles.style_instructions(style))
                html, chosen = pdf.prepare("<h1>A title</h1><p>Body</p>", style)
                self.assertEqual(chosen, style)
                self.assertIn(f"print-{style}", BeautifulSoup(html, "html.parser").body["class"])
        self.assertEqual(pdf_styles.request_style([user("/pdf Budget in editorial style")]), "editorial")
        self.assertEqual(pdf_styles.request_style([user("A recipe PDF, theme: minimal")]), "minimal")
        self.assertEqual(pdf_styles.request_style([user("What is a PDF?")]), None)
        self.assertEqual(pdf_styles.request_style([user("Read my PDF")]), None)
        self.assertEqual(pdf_styles.request_style([user("/pdf A guide")]), "auto")

    def test_styles_from_document_structure(self):
        for markup, style in [
            ("<h2>Day 1</h2><p>A</p><h2>Day 2</h2>", "travel"),
            ("<pre>print(1)</pre>", "technical"),
            ("<h2>Ingredients</h2><ol><li>Stir</li></ol>", "culinary"),
            ("<table><tr><th>Amount</th></tr><tr><td>$40</td></tr></table>", "finance"),
            ("<h2>Abstract</h2><p>Trial</p><h2>References</h2>", "research"),
        ]:
            self.assertEqual(pdf.prepare(markup)[1], style)

    def test_followup_and_recorded_preparation_time(self):
        previous = user("Prepare a PDF itinerary")
        previous["activity"] = {"steps":[{"tool":"generate_pdf", "status":"done", "style":"travel"}]}
        self.assertEqual(pdf_styles.request_style([previous, answer(), user("generate")]), "travel")
        self.assertEqual(pdf_styles.request_style([previous, answer(), user("Redo in minimal style")]), "minimal")
        self.assertIsNone(pdf_styles.request_style([previous, answer(), user("Tell me a joke")]))
        self.assertIsNone(pdf_styles.request_style([previous, answer(), user("New topic"), answer(), user("again")]))
        log = Activity()
        log.pdf_request_ms = 2
        with patch.object(log, "elapsed", return_value=10302):
            log.prepare("generate_pdf")
            log.prepare("generate_pdf")
            log.start("generate_pdf", {})
        log.progress({"type":"pdf_progress", "stage":"Rendering PDF pages", "style":"travel"})
        self.assertEqual(len(log.steps), 1)
        self.assertEqual(log.steps[0]["start_ms"], 2)
        self.assertEqual(log.steps[0]["subject"], "Travel style")
        self.assertEqual(log.steps[0]["details"].count("Preparation · 10.3s"), 1)

    def test_preparation_removes_clipping_and_keeps_all_sections(self):
        sections = "".join(f"<div><h2>{i}. Lesson</h2><p>Paragraph {i}</p></div>" for i in range(1,9))
        html = '<h1>Life lessons</h1><div style="height:5px;overflow:hidden">' + sections + '</div>'
        document, auto = pdf.prepare(html)
        self.assertTrue(auto)
        self.assertNotIn("height:5px", document)
        self.assertEqual(document.count('class="print-item"'), 8)
        self.assertIn("Paragraph 8", document)
        self.assertIn("<svg", document)
        self.assertIn("height:5px", pdf.prepare(html, "custom")[0])

    def test_reject_broken_incomplete_and_external_content(self):
        with self.assertRaises(ValueError):
            pdf.inspect_pdf(b"%PDF-incomplete")
        for source in ("", "<p></p>", "<html><body><p>Incomplete", '<img src="https://example.org/x.png">'):
            with self.subTest(source=source), self.assertRaises(ValueError):
                pdf.prepare(source)

    def test_real_rendered_page_count_content_and_progress(self):
        events = []

        class Progress:
            async def send_json(self, event):
                events.append(event["stage"])

        with tempfile.TemporaryDirectory() as tmp, patch.object(config, "OUTPUT_DIR", Path(tmp)):
            html = "<h1>Travel guide</h1><p>Introduction</p>" + "".join(
                f"<section><h2>Stage {n}</h2><p>Details for stop {n}.</p></section>" for n in range(1, 9))
            result = asyncio.run(pdf.execute(html, "travel.pdf", websocket=Progress()))
            self.assertNotIn("error", result)
            self.assertEqual(result["pages"], 1)
            self.assertFalse(result["file"].endswith(".pdf.pdf"))
            data = (Path(tmp) / result["file"]).read_bytes()
            text = PdfReader(BytesIO(data)).pages[0].extract_text()
            self.assertIn("Details for stop 8.", text)
            self.assertIn("Formatting PDF", events)
            self.assertIn("Checking PDF pages", events)
            self.assertEqual(len(list(Path(tmp).iterdir())), 1)

    def test_clipped_custom_layout_does_not_create_an_artifact(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(config, "OUTPUT_DIR", Path(tmp)):
            result = asyncio.run(pdf.execute('<div style="height:3px;overflow:hidden">Hidden section</div>',
                                            theme="custom"))
            self.assertIn("clips text", result["error"])
            self.assertEqual(list(Path(tmp).iterdir()), [])
