import asyncio
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from test_file_boundaries import config
from tools import (
    code_executor as code,
    office,
    image_generator,
    extract_document,
    sandbox_manager,
)


class Artifacts(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(config, "OUTPUT_DIR", self.root))

    def test_templates_round_trip(self):
        from docx import Document
        from pptx import Presentation
        from openpyxl import load_workbook

        for kind in ("docx", "pptx", "xlsx"):
            r = asyncio.run(
                office.generate(
                    kind,
                    "report",
                    title="Results",
                    sections=[{"heading": "Yield", "body": "42 units"}],
                    rows=[["Metric", "Units"], ["Yield", 42]],
                )
            )
            p = self.root / r["file"]
            if kind == "docx":
                self.assertIn("42 units", extract_document.extract(p)["content"])
            if kind == "pptx":
                self.assertEqual(len(Presentation(p).slides), 2)
            if kind == "xlsx":
                self.assertEqual(load_workbook(p).active["B2"].value, 42)

    def test_stdout_only_and_automatic_file_exports(self):
        for manifest, payloads in [('[]\n', []), ('["one.txt","two.txt"]\n', [b"1", b"2"])]:
            box = MagicMock()
            box.__aenter__.return_value.run = AsyncMock(side_effect=["42\n", manifest, *payloads])
            with patch.object(code, "get_sandbox", return_value=box):
                result = asyncio.run(code.run_script("print(42)"))
            self.assertEqual(result["output"], "42\n")
            self.assertEqual(result["exit_code"], 0)
            self.assertEqual([(self.root / f).read_bytes() for f in result["files"]], payloads)

    def test_disposable_export_with_validated_package(self):
        valid = office.template("docx", "Title", [{"body": "Hello"}], [])
        box = MagicMock()
        box.__aenter__.return_value.run = AsyncMock(
            side_effect=["script output", valid]
        )
        with patch.object(code, "get_sandbox", return_value=box):
            result = asyncio.run(code.run_script("sample", expected="report.docx"))
        self.assertEqual((self.root / result["files"][0]).read_bytes(), valid)
        box.__aexit__.assert_awaited_once()
        with self.assertRaises(Exception):
            code.store_artifact("bad.xlsx", b"invalid")
        self.assertEqual(len(list(self.root.iterdir())), 1)

    def test_deadline_and_cancellation_remove_container(self):
        async def check():
            calls = []

            async def fake(args, *a, **kw):
                calls.append(args)
                if args[0] == "exec" and args[-1] == "-":
                    raise TimeoutError()
                return ""

            with patch.object(sandbox_manager, "command", side_effect=fake):
                r = await code.execute("pass")
                self.assertIn("deadline", r["error"])
                self.assertEqual(calls[-1][:2], ["rm", "-f"])
                self.assertIn("--pids-limit", next(c for c in calls if c[0] == "run"))
                self.assertNotEqual(
                    sandbox_manager.Sandbox().name, sandbox_manager.Sandbox().name
                )

        asyncio.run(check())

    def test_docx_tables_and_sheet_limits(self):
        from docx import Document

        d = Document()
        d.add_table(rows=1, cols=1).cell(0, 0).text = "table evidence"
        p = self.root / "table.docx"
        d.save(p)
        self.assertIn("table evidence", extract_document.extract(p)["content"])
        p = self.root / "data.csv"
        p.write_text("value\n" + "1\n" * 55 + "last\n")
        result = extract_document.extract(p)
        self.assertFalse(result["notices"])
        self.assertIn("last", result["content"])
        p.write_text("value\n" + "1\n" * extract_document.MAX_ROWS + "overflow\n")
        result = extract_document.extract(p)
        self.assertTrue(result["notices"])
        self.assertNotIn("overflow", result["content"])

    def test_mixed_pdf_uses_ocr_only_for_scanned_page(self):
        import sys
        from types import SimpleNamespace as NS
        from unittest.mock import Mock

        pdf = MagicMock()
        pdf.open.return_value.__enter__.return_value.pages = [
            NS(extract_text=lambda: "digital"),
            NS(extract_text=lambda: ""),
        ]
        images = Mock()
        images.convert_from_path.return_value = [object()]
        ocr = Mock()
        ocr.image_to_string.return_value = "scanned"
        with patch.dict(
            sys.modules, {"pdfplumber": pdf, "pdf2image": images, "pytesseract": ocr}
        ):
            r = extract_document.extract(self.root / "mixed.pdf")
        self.assertIn("digital", r["content"])
        self.assertIn("scanned", r["content"])
        self.assertEqual(images.convert_from_path.call_args.kwargs["first_page"], 2)
        ocr.image_to_string.assert_called_once()

    def test_flux_rejects_filtered_or_incomplete_results_and_invalid_sizes(self):
        import httpx
        import base64
        from PIL import Image
        image=io.BytesIO()
        Image.new("RGB",(1024,1024)).save(image,"JPEG")
        payload=base64.b64encode(image.getvalue()).decode()
        with patch.multiple(config,NEMOTRON_API_KEY="test",IMAGE_MODEL=config.FLUX_MODEL):
            for reason in ("CONTENT_FILTERED", "ERROR", None):
                art={"base64":payload}
                if reason:
                    art["finishReason"]=reason
                client=httpx.AsyncClient(transport=httpx.MockTransport(
                    lambda req:httpx.Response(200,json={"artifacts":[art]})))
                with patch.object(httpx,"AsyncClient",return_value=client):
                    result=asyncio.run(image_generator.execute("example"))
                self.assertIn("error",result)
                self.assertEqual(bool(result.get("filtered")),reason=="CONTENT_FILTERED")
            with patch.object(httpx,"AsyncClient") as mock:
                for width,height in ((513,1024),(1536,1536),(256,512)):
                    result=asyncio.run(image_generator.execute("demo",width=width,height=height))
                    self.assertIn("error",result)
                mock.assert_not_called()
        self.assertFalse(list(self.root.iterdir()))

    def test_mock_image_provider_success_and_rejection(self):
        import httpx
        import base64
        from PIL import Image

        image = io.BytesIO()
        fixture=Image.new("RGB", (1024, 1024))
        fixture.paste("blue",(100,200,800,900))
        fixture.save(image, "JPEG")
        data = base64.b64encode(image.getvalue()).decode()
        for status in (200, 404, 429):
            requests=[]
            def reply(req):
                import json
                requests.append(json.loads(req.content))
                return httpx.Response(status,json={"artifacts":[{"base64":data,"finishReason":"SUCCESS"}]})
            transport=httpx.MockTransport(reply)
            async_client = httpx.AsyncClient(transport=transport)
            with (
                patch.multiple(config, NEMOTRON_API_KEY="test-only",IMAGE_MODEL=config.FLUX_MODEL),
                patch.object(httpx, "AsyncClient", return_value=async_client),
            ):
                result = asyncio.run(
                    image_generator.execute("fixture", filename="picture")
                )
            self.assertEqual("file" in result, status == 200)
            self.assertTrue(requests[0]["prompt"].startswith("fixture"))
            self.assertNotIn("text_prompts",requests[0])
            if status==200:
                with Image.open(self.root/result["file"]) as im:
                    self.assertEqual(im.format,"PNG")
                    self.assertEqual(im.size,(1024,1024))
            elif status==404:
                self.assertIn("unavailable",result["error"])
        self.assertEqual(len(list(self.root.iterdir())), 1)

    def test_image_decode_and_failure(self):
        from PIL import Image

        buf = io.BytesIO()
        Image.new("RGB", (4, 4)).save(buf, "JPEG")
        self.assertTrue(
            image_generator.decode_image(buf.getvalue()).startswith(b"\x89PNG")
        )
        with self.assertRaisesRegex(ValueError, "unexpected image size"):
            image_generator.decode_image(buf.getvalue(), (1024,1024))
        empty = io.BytesIO()
        Image.new("RGBA",(256,256)).save(empty,"PNG")
        with self.assertRaisesRegex(ValueError, "transparent"):
            image_generator.decode_image(empty.getvalue(), (256,256))
        with self.assertRaises(Exception):
            image_generator.decode_image(b"not image data")
        with patch.multiple(config, NEMOTRON_API_KEY="", IMAGE_MODEL=config.FLUX_MODEL):
            self.assertIn("error", asyncio.run(image_generator.execute("demo")))
        self.assertEqual(list(self.root.iterdir()), [])
