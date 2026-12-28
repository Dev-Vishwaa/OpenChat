"""Offline checks for image-only Workers AI routing, credentials and final file delivery."""
import base64
import json
import unittest
from types import SimpleNamespace as NS
from unittest.mock import patch

import httpx
from PIL import Image

from test_file_boundaries import config
from test_hosted_images import photo
import test_chat_runs
from test_turn_plan import stream
import agent
import history
from chat_runs import ChatRun
from tools import cloudflare_images as cf, image_generator


class CloudflareImages(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        test_chat_runs.ReplacementRuns.setUp(self)
        self.root = config.CONVERSATIONS_DIR.parent / "outputs"
        self.root.mkdir()
        self.token = "cfut_" + "test" * 10
        self.account = "b" * 32
        self.enterContext(patch.multiple(config, OUTPUT_DIR=self.root,
            IMAGE_MODEL=config.CLOUDFLARE_AUTO, CLOUDFLARE_IMAGE_TOKEN=self.token,
            CLOUDFLARE_ACCOUNT_ID=self.account, NEMOTRON_API_KEY="chat-only",
            GEMINI_API_KEY="other-provider", IMAGE_API_URL="https://unused.invalid"))
        self.sent = []
        self.status = 200
        self.body = {"success": True, "errors": [], "messages": [],
                     "result": {"image": base64.b64encode(photo((1024,1024))).decode()}}

        def send(request):
            self.sent.append(request)
            return httpx.Response(self.status, json=self.body, headers={"cf-ai-neurons":"104.20"})

        self.enterContext(patch.object(httpx,"AsyncHTTPTransport",
                          side_effect=lambda **kw: httpx.MockTransport(send)))

    def test_selection(self):
        for text, model in [
            ("a butterfly", cf.FAST), ("high quality image", cf.DETAIL),
            ("photo-realistic desert", cf.PHOTO), ("an event poster", cf.POSTER),
            ("do not use Pollinations", cf.FAST), ("no typography", cf.FAST),
            ("a poster using Klein 4B", cf.FAST), ("Klein 9B portrait", cf.DETAIL),
            ("FLUX.2 Dev", cf.PHOTO), ("lucid origin", cf.POSTER),
            ("an illustration via Pollinations", config.POLLINATIONS_MODEL)]:
            self.assertEqual(image_generator.select_model(text), model, text)

    def test_size_cap(self):
        for width,height in [(256,256),(1024,1024),(4096,2048),(1080,1920),(4096,256)]:
            w,h = cf.dimensions(width,height)
            self.assertLessEqual(w*h, 1024**2)
            self.assertTrue(all(256 <= x <= 1920 and x % 16 == 0 for x in (w,h)))

    async def test_provider_contract_for_each_model(self):
        for model in cf.NAMES:
            result = await image_generator.execute("Blue train", _image_model=model,
                              url="https://ignored.invalid", messages=["private text"])
            self.assertEqual(result["model"], cf.NAMES[model])
            req = self.sent[-1]
            self.assertEqual(str(req.url), f"https://api.cloudflare.com/client/v4/accounts/{self.account}/ai/run/{model}")
            self.assertEqual(req.headers["authorization"], "Bearer " + self.token)
            self.assertNotIn("cookie", req.headers)
            self.assertNotIn("private text", req.content.decode())
            self.assertNotIn("chat-only", req.content.decode())
            self.assertNotIn(self.token, json.dumps(result))
            self.assertEqual(result["neurons"], 104.2)
            if model == cf.POSTER:
                self.assertEqual(json.loads(req.content)["steps"], 25)
            else:
                self.assertTrue(req.headers["content-type"].startswith("multipart/form-data"))
                self.assertEqual(b'name="steps"' in req.content, model == cf.PHOTO)

    async def test_bad_inputs_never_sent(self):
        for text in (self.token, self.account, "put chat-only in a photo", "cfut_"+"x"*25):
            self.assertTrue((await image_generator.execute(text))["terminal"])
        with patch.object(config, "CLOUDFLARE_ACCOUNT_ID", "invalid/account"):
            self.assertTrue((await image_generator.execute("train"))["terminal"])
        self.assertFalse(self.sent)

    async def test_failure_no_credential_leak_retry_or_cross_provider_request(self):
        for status, error in [(200,"bad result"),(302,"redirect"),(400,"content filter"),
                              (401,"denied"),(403,"denied"),(429,"daily limit"),(503,"unavailable")]:
            self.status, self.body = status, {"errors":[{"message":error+" "+self.token}]}
            result = await image_generator.execute("boat")
            self.assertTrue(result.get("terminal"))
            self.assertEqual(bool(result.get("filtered")), status == 400)
            self.assertNotIn(self.token,str(result))
            self.assertNotIn(self.account,str(result))
        self.assertEqual(len(self.sent),7)
        self.assertTrue(all(r.url.host == "api.cloudflare.com" for r in self.sent))
        self.assertFalse(list(self.root.iterdir()))

    async def test_one_verified_file_in_chat(self):
        # Neither a more expensive model nor a second image can be selected by
        # an untrusted tool argument when the user only asked for one image.
        calls = [NS(index=i,id="pic"+str(i),function=NS(name="generate_image",
            arguments=json.dumps({"prompt":"photo-realistic train "+str(i), "_image_model":cf.PHOTO})))
            for i in range(2)]

        class Draft:
            async def close(self): pass
            async def __aiter__(self):
                yield NS(choices=[NS(delta=NS(content=None,tool_calls=calls),finish_reason="tool_calls")])

        self.create.side_effect=[Draft(),stream("Your image is attached.")]
        run = ChatRun(self.ws, {"type":"message","conversation_id":"testimage",
                      "content":"/image Draw a blue train"},agent.process_message)
        run.start()
        await run.task
        events=[c.args[0] for c in self.ws.send_json.await_args_list]
        self.assertEqual(events[-1]["type"],"done")
        self.assertEqual(len(self.sent),1)
        self.assertTrue(str(self.sent[0].url).endswith(cf.FAST))
        files=[e for e in events if e["type"]=="file_generated"]
        self.assertEqual(len(files),1)
        self.assertEqual([e["url"] for e in events if e["type"]=="image_generated"],[files[0]["url"]])
        with Image.open(self.root/files[0]["name"]) as im:
            self.assertEqual(im.format,"PNG")
            im.verify()
        self.assertNotIn(self.token,str(events)+str(history.load("testimage"))+str(self.create.await_args_list))
        self.assertIn("104.20 neurons",str(events))
        self.assertNotIn("generate_image", [s["function"]["name"] for s in self.create.await_args.kwargs.get("tools",[])])
