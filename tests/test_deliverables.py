import unittest
from test_file_boundaries import config
from deliverables import Bundle


class BundleTest(unittest.TestCase):
    def test_cross_format_and_resume(self):
        tools=["generate_doc","generate_excel","generate_pdf"]
        b=Bundle("Use Grove style",tools)
        self.assertEqual(b.theme,"grove")
        data=b.check("generate_doc",dict(sections=[{"table":[["Class","Seats"],["Print",20]]}]))
        result={}
        b.commit(result,data)
        resumed=Bundle("Use Grove style",tools)
        resumed.restore(result)
        resumed.check("generate_excel",dict(rows=[["Class","seats"],["PRINT",20.0]]))
        html="<table><tr><th>Name</th><th>Seats</th></tr><tr><td>Print</td><td>25</td></tr></table>"
        with self.assertRaisesRegex(ValueError,"earlier file used 20"):
            resumed.check("generate_pdf",dict(html_content=html))
        resumed.check("generate_pdf",dict(html_content=html.replace("Seats","Bookings")))

    def test_no_shared_theme_for_unrelated_files(self):
        self.assertIsNone(Bundle("",["deep_search","generate_doc"]).theme)
        self.assertIsNone(Bundle("use different styles",["generate_doc","generate_pdf"]).theme)
