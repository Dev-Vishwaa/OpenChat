import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from test_file_boundaries import config
import history


class ConversationCache(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(config, "CONVERSATIONS_DIR", folder))
        history.conversations.clear()
        self.addCleanup(history.conversations.clear)
        self.addCleanup(history._title.cache_clear)

    def test_unchanged_titles_avoid_parsing_and_rename_is_immediate(self):
        for n in range(12):
            history.save(str(n), [{"role":"user","content":"Hello"}])
        with patch.object(json, "load", wraps=json.load) as parse:
            self.assertEqual(len(history.summaries()),12)
            self.assertEqual(len(history.summaries()),12)
            self.assertEqual(parse.call_count,12)
            history.save("5",[{"role":"system","type":"title","content":"Renamed"}])
            self.assertIn("Renamed", [row["title"] for row in history.summaries()])
            self.assertEqual(parse.call_count,13)
            (config.CONVERSATIONS_DIR/"5.json").unlink()
            self.assertEqual(len(history.summaries()),11)

    def test_search_ignores_tools_and_attachment_payloads(self):
        history.save("one",[{"role":"user","content":"Open on Sunday","attachments":[{"content":"secret"}]},
                             {"role":"assistant","content":"internal","tool_calls":[{"id":"x"}]},
                             {"role":"tool","content":"secret"}])
        self.assertFalse(history.search_messages("secret",["one"]))
        self.assertFalse(history.search_messages("internal",["one"]))
        self.assertFalse(history.search_messages("Sunday",["../../one"]))
        self.assertEqual(history.search_messages("sunday",["one"])[0]["index"],0)

    def test_active_chats_survive_eviction_and_others_reload(self):
        with patch.object(history,"CACHE_LIMIT",3), patch.dict(history.active,live=object()):
            live = history.load("live")
            for n in range(10):
                history.save(str(n),[{"role":"user","content":str(n)}])
            self.assertEqual(len(history.conversations),3)
            self.assertIs(history.load("live"),live)
            self.assertNotIn("0",history.conversations)
            self.assertEqual(history.load("0")[-1]["content"],"0")
            self.assertEqual(len(history.conversations),3)
