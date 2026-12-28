import unittest
from test_file_boundaries import config
import history, usage


class Decisions(unittest.TestCase):
    def test_summary_preserves_files_and_decisions_without_payloads(self):
        msgs=[{"role":"user","content":"We agreed to a Friday deadline.","attachments":[
            {"name":"brief.docx","stored_filename":"abc_brief.docx","content":"SENSITIVE"*3000}]},
            {"role":"tool","tool_call_id":"a","content":'{"file":"schedule.xlsx","raw":"IGNORE"}'},
            {"role":"assistant","content":"OK"},
            {"role":"user","content":"A newer request"},{"role":"assistant","content":"A"*7000},
            {"role":"user","content":"Please keep going."}]
        answer=usage.fit_context(history.for_model(msgs)[1:],[],2800)
        self.assertLessEqual(usage.estimate(answer),2800)
        self.assertEqual(answer[-1]["content"],"Please keep going.")
        for kept in ("Friday","abc_brief.docx","schedule.xlsx"):
            self.assertIn(kept,str(answer))
        self.assertTrue(all("_files" not in msg and "_brief" not in msg for msg in answer))
        for omitted in ("SENSITIVE","IGNORE"):
            self.assertNotIn(omitted,str(answer))

    def test_carry_without_attachment(self):
        msgs=[{"role":"user","content":"Use euros","keep":True,"attachments":[
            {"name":"file","stored_filename":"internal","content":"sensitive"*2000}]},
              {"role":"assistant","content":"OK"},{"role":"user","content":"Now total these."}]
        original=history.for_model(msgs)[1:]
        compact=usage.fit_context(original,[],2600)
        self.assertIn("Use euros",str(compact))
        self.assertNotIn("sensitive",str(compact))
        self.assertNotIn("_decision",str(compact))
        self.assertEqual(str(usage.fit_context(original,[],50000)).count("Use euros"),1)
        msgs[0]["keep"]=False
        self.assertNotIn("Use euros",str(usage.fit_context(history.for_model(msgs)[1:],[],2600)))
