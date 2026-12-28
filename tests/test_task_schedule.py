import unittest
import task_schedule as schedule


class Schedule(unittest.TestCase):
    def setUp(self):
        self.text=("At 08:45 paperwork is complete. Prepare a timeline by 12:00. "
                   "Paint 40 minutes and dry 1 hour independently. Check 15 minutes after both. "
                   "Calculate critical path with a possible 30-minute delay.")
        self.args=dict(tasks=[
            dict(name="Paint",minutes=40,owner="A",after=[]),
            dict(name="Dry",minutes=60,owner="B",after=[]),
            dict(name="Check",minutes=15,owner="Review",after=["Paint","Dry"])],
            completed="paperwork is complete",delayed_task="Paint",delay_minutes=30)

    def result(self):
        return schedule.calculate(self.text,schedule.window(self.text),self.args)

    def test_parallel_noncritical_delay(self):
        result=self.result()["answer"]
        for item in ("10:00","120 minutes spare","Dry → Check","10:10","110 minutes remain","11:05"):
            self.assertIn(item,result)

    def test_reject_invented_and_missing_prerequisites(self):
        self.args["tasks"][-1]["after"]=["Paint"]
        self.assertIn("error",self.result())
        self.args["tasks"][-1]["after"]=["Paint","Check"]
        self.assertIn("error",self.result())

    def test_unknown_duration_and_status(self):
        self.args["completed"]="Unrelated work is complete"
        self.assertNotIn("Unrelated",self.result()["answer"])
        self.args["completed"]=""
        self.args["tasks"][0]["minutes"]=30
        self.assertIn("error",self.result())

    def test_ground_omitted_scenario(self):
        self.args.update(delayed_task="",delay_minutes=0,completed="")
        result=self.result()["answer"]
        self.assertIn("paperwork is complete",result)
        self.assertIn("10:30",result)
        self.assertIn("90 minutes remain",result)
        self.assertEqual(schedule.delay_in("A 25-minute design delay."),25)

    def test_only_explicit_timed_plans(self):
        for s in ["Summarize the meeting by 16:00", "Compute the critical path without a deadline",self.text+" 14:00"]:
            self.assertIsNone(schedule.window(s))
        self.assertEqual(schedule.window(self.text),(525,720))
