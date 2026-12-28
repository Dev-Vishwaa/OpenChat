import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_file_boundaries import config, local_test_client, unlock_client
from tools import office
from docx import Document
from pptx import Presentation
from openpyxl import load_workbook


class Workspace(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.multiple(config, OUTPUT_DIR=self.root, UPLOAD_DIR=self.root/"uploads"))
        self.client = local_test_client()
        self.addCleanup(self.client.close)
        unlock_client(self.client)

    def save(self, name, find, value, expected=200):
        url = "/api/workspace/"+name
        model = self.client.get(url).json()
        index = next(i for i,f in enumerate(model["fields"]) if find(f))
        body = dict(revision=model["revision"],latest=model["versions"][-1],changes={str(index):value})
        response = self.client.post(url,json=body)
        self.assertEqual(response.status_code,expected,response.text)
        if expected==200:
            self.assertEqual(self.client.post(url,json=body).status_code,409)
            filename = response.json()["file"]
            revisions = self.client.get("/api/workspace/"+filename).json()["versions"]
            self.assertEqual(revisions,[name,filename])
            return self.root/filename

    def test_paragraph_and_target_slide(self):
        sections = [{"heading":"Weekend","body":"The library is open."},{"heading":"Budget","body":"Buy five books."}]
        for ext in ("docx","pptx"):
            name = "Report."+ext
            original = office.template(ext,"Library",sections,[])
            (self.root/name).write_bytes(original)
            path = self.save(name,lambda f:f["text"]=="Buy five books.","Buy six books.")
            self.assertEqual((self.root/name).read_bytes(),original)
            if ext == "docx":
                doc = Document(path)
                self.assertEqual(doc.paragraphs[-1].text,"Buy six books.")
                self.assertIn("The library is open.",[p.text for p in doc.paragraphs])
            else:
                slides = Presentation(path).slides
                self.assertIn("Buy six books.",[s.text for s in slides[2].shapes if s.has_text_frame])
                self.assertIn("The library is open.",[s.text for s in slides[1].shapes if s.has_text_frame])

    def test_slide_order_and_notes(self):
        name="Library.pptx"
        data=office.template("pptx","Plan",[{"heading":"Start","body":"Open at nine.","notes":"First note"},
            {"heading":"End","body":"Close at five.","notes":"Second note"}],[])
        (self.root/name).write_bytes(data)
        url="/api/workspace/"+name
        model=self.client.get(url).json()
        body=dict(revision=model["revision"],latest=name,changes={},slide_order=[0,2,2])
        self.assertEqual(self.client.post(url,json=body).status_code,400)
        body["slide_order"]=[0,2,1]
        saved=self.client.post(url,json=body).json()["file"]
        deck=Presentation(self.root/saved)
        self.assertIn("Second note",deck.slides[1].notes_slide.notes_text_frame.text)
        self.assertIn("Close at five.",[s.text for s in deck.slides[1].shapes if s.has_text_frame])
        revised=self.client.get("/api/workspace/"+saved).json()
        self.assertTrue(any(f["group"]=="Slide 2" and f["text"]=="End" for f in revised["fields"]))
        self.assertEqual(data,(self.root/name).read_bytes())

    def test_sheet_protects_formulas_and_pasted_values(self):
        name = "Budget.xlsx"
        (self.root/name).write_bytes(office.template("xlsx","Workshop",[],[["Item","Price"],["Book",3]],totals=["Price"]))
        self.save(name,lambda f:f["label"]=="B3","x",400)
        result = self.save(name,lambda f:f["label"]=="A2","=SUM(A1:A5)")
        book = load_workbook(result)
        self.assertEqual(book.active["A2"].data_type,"s")
        self.assertEqual(book.active["B3"].data_type,"f")
        book.close()

    def test_only_managed_output_and_valid_json(self):
        config.UPLOAD_DIR.mkdir()
        (config.UPLOAD_DIR/"private.txt").write_text("unrelated")
        self.assertEqual(self.client.get("/api/workspace/private.txt").status_code,404)
        self.assertEqual(self.client.get("/api/workspace/.revisions.json").status_code,400)
        (self.root/"app.json").write_text("{}")
        self.save("app.json",lambda f:True,"[",400)
        self.assertFalse((self.root/".revisions.json").exists())
