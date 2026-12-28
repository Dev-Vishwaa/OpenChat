import tempfile
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from test_file_boundaries import config,local_test_client,unlock_client
import history
import projects


class ProjectTests(TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(config,"CONVERSATIONS_DIR",root/"chats"))
        self.enterContext(patch.dict(history.conversations,{},clear=True))
        self.client = local_test_client()
        self.addCleanup(self.client.close)
        self.assertNotEqual(self.client.get("/api/projects",follow_redirects=False).status_code,200)
        unlock_client(self.client)
        history.save("a",[{"role":"user","content":"A"}])
        history.save("b",[{"role":"user","content":"B"}])

    def change(self, action, **options):
        response = self.client.post("/api/projects",json=dict(action=action,**options))
        self.assertEqual(response.status_code,200,response.text)
        return response.json()

    def test_scope_and_opt_in(self):
        key=self.change("project",name="Studio",instructions="Work in mm",notes="demo")["id"]
        self.change("chat",id="a",project=key,pinned=True)
        self.assertFalse(projects.context("a"))
        self.change("project",name="Studio",id=key,instructions="Work in mm",notes="demo",enabled=True)
        self.assertIn("Work in mm",projects.context("a"))
        self.assertFalse(projects.context("b"))
        self.assertNotIn("demo",self.client.get("/api/conversations").text)
        self.change("memory",notes="short paragraphs",enabled=True)
        self.assertIn("short paragraphs",projects.context("b"))
        self.assertNotIn("demo",projects.context("b"))
        self.change("memory",notes="")
        self.change("remove",id=key)
        self.assertFalse(projects.context("a"))
        self.assertEqual(self.client.get("/api/conversations/a").status_code,200)
        self.assertTrue(projects.summary()["chats"]["a"]["pinned"])

    def test_archive_and_delete(self):
        self.change("chat",id="b",archived=True)
        self.assertTrue(projects.summary()["chats"]["b"]["archived"])
        self.assertEqual(self.client.delete("/api/conversations/b").status_code,200)
        self.assertNotIn("b",projects.summary()["chats"])
        self.assertEqual(self.client.post("/api/projects",json={"action":"chat","id":"../a"}).status_code,404)

    def test_explicit_bot_memory_is_project_scoped(self):
        key=self.change("project",name="Trip",notes="train",enabled=True)["id"]
        self.change("chat",id="a",project=key)
        self.change("memory",enabled=True,notes="private-marker-65")
        self.assertFalse(projects.context("a",specialist=True))
        self.change("project",id=key,name="Trip",enabled=True,share_bots=True,notes="train",instructions="Use km")
        text=projects.context("a",specialist=True)
        self.assertIn("train",text)
        self.assertIn("Use km",text)
        self.assertNotIn("private-marker-65",text)
        self.assertFalse(projects.context("b",specialist=True))
        self.change("memory",enabled=True,share_bots=True,notes="private-marker-65")
        self.assertIn("private-marker-65",projects.context("b",specialist=True))
        self.change("memory",notes="")
        self.change("project",id=key,name="Trip",enabled=False,share_bots=True,notes="train")
        self.assertFalse(projects.context("a",specialist=True))
