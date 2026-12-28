"""Offline Office preview boundaries. Desktop rendering has a separate opt-in check."""
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

from test_file_boundaries import config, local_test_client, main, unlock_client
from tools import office

renderer = main.office_render


class OfficePreviews(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(config,"OUTPUT_DIR",root))
        self.enterContext(patch.dict(renderer._cache, {}, clear=True))
        self.path = root / "Report.docx"
        self.path.write_bytes(office.template("docx","Reading room",[{"body":"Open the hall on Saturday."}],[]))

    def test_cached_printout_requires_login_and_unchanged_source(self):
        def render(path,key):
            return renderer.Render(key,[("Word",b"%PDF-sample",[.77],None)],False)
        client = local_test_client()
        self.addCleanup(client.close)
        with patch.object(renderer.sys,"platform","win32"),patch.object(renderer,"render_copy",side_effect=render) as worker:
            data = renderer.manifest(self.path.name)
            self.assertEqual(data["view_type"],"office")
            self.assertEqual(data,renderer.manifest(self.path.name))
            self.assertEqual(worker.call_count,1)
        url = f'/api/office-preview/{data["render_id"]}/0/0'
        self.assertNotEqual(client.get(url,follow_redirects=False).status_code,200)
        unlock_client(client)
        result = client.get(url)
        self.assertEqual(result.content,b"%PDF-sample")
        self.assertIn("no-store",result.headers["cache-control"])
        self.assertEqual(client.get(url[:-1]+"2").status_code,404)
        self.assertEqual(client.get(url.replace("/0/0","/-1/0")).status_code,404)
        self.path.write_bytes(b"new version")
        self.assertEqual(client.get(url).status_code,404)

    def test_no_external_document_links_or_macros(self):
        for name,data in [
            ("word/vbaProject.bin",b"fixture"),
            ("word/_rels/image.xml.rels", b'<Relationships><Relationship TargetMode="External" Type="image" Target="https://example.invalid/pic"/></Relationships>'),
            ("word/part.xml",b'<word><instrText> INCLUDETEXT </instrText></word>')]:
            buf = io.BytesIO(self.path.read_bytes())
            with zipfile.ZipFile(buf,"a") as z:
                z.writestr(name,data)
            with self.assertRaises(ValueError):
                renderer.check_package(buf.getvalue(),".docx")

    def test_text_fallback_on_renderer_failure(self):
        client = local_test_client()
        self.addCleanup(client.close)
        unlock_client(client)
        with patch.object(renderer,"render_copy",side_effect=TimeoutError()):
            result = client.get("/api/preview/Report.docx").json()
        self.assertEqual(result["view_type"],"html")
        self.assertIn("Open the hall",result["content"])

    def test_rejects_external_excel_calculations(self):
        from openpyxl import Workbook
        book = Workbook()
        book.active["A1"] = '=WEBSERVICE("https://example.invalid")'
        buf = io.BytesIO()
        book.save(buf)
        with self.assertRaises(ValueError):
            renderer.check_package(buf.getvalue(),".xlsx")
