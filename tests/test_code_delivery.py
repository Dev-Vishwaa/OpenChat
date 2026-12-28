import json
import unittest
from unittest.mock import patch

import test_chat_runs
import agent
import code_delivery as delivery
import config
import history
import pdf_delivery
from chat_runs import ChatRun

FENCE = chr(96) * 3
SOURCE = '<!doctype html>\r\n<html>\r\n  <title>One game</title>\r\n  <p>✨</p>\r\n</html>\r\n'
ANSWER = f'Save as {chr(96)}minimal‑game.html{chr(96)}\n{FENCE}html\r\n{SOURCE}{FENCE}\r\n'


def exchange(prompt="give me the file", answer=ANSWER):
    return [{"role":"user", "content":"Show the code"},
            {"role":"assistant", "content":answer},
            {"role":"user", "content":prompt}]


class CodeDelivery(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        test_chat_runs.ReplacementRuns.setUp(self)
        self.enterContext(patch.object(config, "OUTPUT_DIR", self.path.parent.parent / "outputs"))
        config.OUTPUT_DIR.mkdir()

    async def test_download_and_repeat_skip_provider_and_survive_reload_and_regenerate(self):
        history.save("game", exchange()[:-1])
        for request in ({"type":"message","content":"give me the file"},
                        {"type":"regenerate"},
                        {"type":"message","content":"Please send me the file again!"}):
            self.ws.send_json.reset_mock()
            run = ChatRun(self.ws, {"conversation_id":"game", **request}, agent.process_message)
            run.start()
            await run.task
            events = [call.args[0] for call in self.ws.send_json.await_args_list]
            self.assertEqual([e["type"] for e in events], ["run_started","file_generated","usage","done"])
            self.assertEqual(events[1]["name"], "minimal-game.html")
            self.create.assert_not_awaited()
            history.conversations.clear()
            messages = history.load("game")
            self.assertNotIn("pending", messages[-2])
            self.assertNotIn(FENCE, messages[-1]["content"])
            self.assertNotIn("delivered_files", history.for_model(messages)[-1])
            display = pdf_delivery.for_display(messages)
            self.assertEqual(display[-2]["published_files"], ["minimal-game.html"])
            self.assertEqual(display[-1]["delivered_files"], ["minimal-game.html"])
            self.assertEqual([p.read_bytes() for p in config.OUTPUT_DIR.iterdir()], [SOURCE.encode()])

    def test_clear_followups_and_explicit_type(self):
        for prompt in ("give it to me as a file", "just the file, not the code",
                       "Can you attach the HTML file please?", "Download file", "send me that as an .html file"):
            with self.subTest(prompt=prompt):
                self.assertEqual(delivery.direct_reply(exchange(prompt))["delivered_files"], ["minimal-game.html"])
        changed = exchange("export this as a Python file", f"{FENCE}python\nprint(42)\n{FENCE}")
        self.assertEqual(delivery.direct_reply(changed)["delivered_files"], ["code.py"])
        self.assertEqual((config.OUTPUT_DIR/"code.py").read_bytes(), b"print(42)\n")

    def test_edits_new_briefs_conversions_and_incomplete_answers_are_not_exported(self):
        for prompt in ("give me the file with a red background", "please fix the file",
                       "give me a pdf file", "why didn't you send me the file?", "/app new version",
                       "show me the code", "explain how to download the file"):
            self.assertIsNone(delivery.direct_reply(exchange(prompt)), prompt)
        for value in (ANSWER.split("</html>")[0], "No code here", f"{FENCE}html\n{FENCE}",
                      "<think>\n" + ANSWER + "</think>\nVisible answer"):
            self.assertIsNone(delivery.direct_reply(exchange(answer=value)))
        for index, extra in ((1,{"interrupted":True}), (2,{"artifact":{"partial":True}}),
                             (2,{"attachments":[{"name":"clip"}]})):
            messages = exchange()
            messages[index].update(extra)
            self.assertIsNone(delivery.direct_reply(messages))
        self.assertEqual(list(config.OUTPUT_DIR.iterdir()), [])

    def test_multiple_blocks_need_a_selection(self):
        answer = ANSWER + f"\n{FENCE}css\np {{ color: red; }}\n{FENCE}"
        self.assertNotIn("delivered_files", delivery.direct_reply(exchange(answer=answer)))
        self.assertEqual(list(config.OUTPUT_DIR.iterdir()), [])
        self.assertEqual(delivery.direct_reply(exchange("give me the css file",answer))["delivered_files"], ["code.css"])

    def test_no_overwrite_and_only_safe_names(self):
        original = config.OUTPUT_DIR/"minimal-game.html"
        original.write_bytes(b"edited")
        for _ in range(2):
            self.assertEqual(delivery.direct_reply(exchange())["delivered_files"], ["minimal-game-2.html"])
        self.assertEqual(original.read_bytes(), b"edited")
        malicious = f"Save as ../unsafe.html\n{FENCE}html\n{SOURCE}{FENCE}"
        self.assertEqual(delivery.direct_reply(exchange(answer=malicious))["delivered_files"], ["one-game.html"])

    def test_existing_files_reuse_only_final_published_version(self):
        messages = exchange("give me the PDF file", "Completed.")
        for name in ["final.pdf", "draft.pdf"]:
            (config.OUTPUT_DIR / name).write_bytes(b"example")
            messages.insert(1, {"role":"tool","content":json.dumps({"file":name})})
        self.assertEqual(delivery.direct_reply(messages)["delivered_files"], ["final.pdf"])
        (config.OUTPUT_DIR/"final.pdf").unlink()
        self.assertIsNone(delivery.direct_reply(messages))

    def test_old_reprint_folds_only_if_original_was_saved_and_unchanged(self):
        messages = exchange() + [{"role":"assistant","content":ANSWER.replace("One game", "Two games")}]
        self.assertEqual(delivery.for_display(messages), messages)
        self.assertEqual(list(config.OUTPUT_DIR.iterdir()), [])
        delivery.direct_reply(messages[:-1])
        shown = delivery.for_display(messages)
        self.assertTrue(shown[-1]["fold_reprint"])
        self.assertEqual(shown[-1]["content"], messages[-1]["content"])
        self.assertNotIn("fold_reprint",messages[-1])
        repeated = delivery.direct_reply(messages + [{"role":"user","content":"I just want the file"}])
        self.assertEqual(repeated["delivered_files"], ["minimal-game.html"])
        self.assertEqual(len(list(config.OUTPUT_DIR.iterdir())), 1)
        (config.OUTPUT_DIR/"minimal-game.html").write_bytes(b"edited")
        self.assertEqual(delivery.for_display(messages), messages)
