"""Offline regressions for OpenChat's free hosted image route."""
import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import unquote

import httpx
from PIL import Image

from test_file_boundaries import config
from test_turn_plan import stream
from tools import image_generator
import agent
import history
import test_chat_runs


def photo(size=(768,768)):
    buf = io.BytesIO()
    Image.new("RGB", size, "gold").save(buf, "JPEG")
    return buf.getvalue()


class HostedImages(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.multiple(config, OUTPUT_DIR=self.root,
            IMAGE_MODEL=config.POLLINATIONS_MODEL, NEMOTRON_API_KEY="",
            GEMINI_API_KEY="", IMAGE_API_URL="https://unused.invalid"))
        self.sent = []
        self.response = httpx.Response(200, headers={"Content-Type":"image/jpeg"}, content=photo())

        def send(request):
            self.sent.append(request)
            if isinstance(self.response, Exception):
                raise self.response
            return self.response

        self.enterContext(patch.object(httpx, "AsyncHTTPTransport",
                                       side_effect=lambda **kw: httpx.MockTransport(send)))

    async def test_keyless_generation_fixed_host_encoded_path_and_single_verified_png(self):
        prompt = "A blue boat / red sails? #sunrise & light"
        result = await image_generator.execute(prompt, filename="boat", messages=["private history"],
                                                url="https://unused.invalid", key="ignored")
        self.assertEqual(result.get("provider"), "Pollinations")
        self.assertEqual(len(self.sent), 1)
        request = self.sent[0]
        self.assertEqual(request.url.host, "image.pollinations.ai")
        self.assertTrue(unquote(str(request.url)).startswith("https://image.pollinations.ai/prompt/"+prompt))
        self.assertEqual(set(request.url.params), {"width", "height", "private", "safe", "seed"})
        self.assertEqual(request.url.params["safe"], "true")
        self.assertEqual(request.url.params["private"], "true")
        self.assertEqual(request.url.params["width"], "768")
        self.assertNotIn("authorization", request.headers)
        self.assertNotIn("cookie", request.headers)
        self.assertNotIn("private history", unquote(str(request.url)))
        self.assertEqual(len(list(self.root.iterdir())), 1)
        with Image.open(self.root / result["file"]) as img:
            self.assertEqual(img.size, (768,768))
            self.assertEqual(img.format, "PNG")
            img.verify()

    async def test_aspect_ratio_and_area_cap(self):
        for w,h in [(1024,1024), (1920,1080), (768,1024), (512,512)]:
            out_w,out_h = image_generator._free_size(w,h)
            self.assertLessEqual(out_w*out_h, 768**2)
            self.assertAlmostEqual((out_w/out_h)/(w/h), 1, delta=.025)
        self.response = httpx.Response(200,headers={"Content-Type":"image/jpeg"},content=photo((880,664)))
        result = await image_generator.execute("camera", width=1024,height=768)
        self.assertEqual((result["width"],result["height"]), (880,664))

    async def test_invalid_briefs_and_paths_never_reach_network(self):
        with patch.object(config, "NEMOTRON_API_KEY", "private-key"):
            for brief in ("", "a"*6200, "menu with api_key=secret", "private-key", "nvapi-aaaaaaaaaaaaa"):
                self.assertIn("error", await image_generator.execute(brief))
            self.assertIn("error", await image_generator.execute("boat",filename="../bad"))
        self.assertFalse(self.sent)

    async def test_invalid_images_redirects_and_network_failures_never_publish_or_leak(self):
        for response in [httpx.Response(302,headers={"Location":"https://unused.invalid"}),
                         httpx.Response(200,text="private"),
                         httpx.Response(200,content=b"private",headers={"content-type":"image/png"}),
                         httpx.Response(200,content=photo((600,300)),headers={"content-type":"image/jpeg"}),
                         httpx.ReadTimeout("private"), httpx.ConnectError("private")]:
            self.response = response
            result = await image_generator.execute("private")
            self.assertTrue(result.get("terminal"))
            self.assertNotIn("private", str(result))
        self.assertEqual(len(self.sent), 6)
        self.assertFalse(list(self.root.iterdir()))

    async def test_cooldown_card_is_not_an_illustration(self):
        self.response = httpx.Response(402,headers={"Content-Type":"image/jpeg","Retry-After":"38"},content=photo())
        result = await image_generator._pollinations("a fishing boat",768,768)
        self.assertTrue(result["limited"])
        self.assertEqual(result["retry_after"],38)
        self.assertNotIn("png",result)
        self.response = httpx.Response(402,headers={"Content-Type":"image/jpeg"},content=photo())
        denied = await image_generator._pollinations("a fishing boat",768,768)
        self.assertNotIn("retry_after",denied)
        self.assertFalse(denied["retryable"])

    async def test_rate_limit_in_chat_does_not_retry_or_create_an_attachment(self):
        test_chat_runs.ReplacementRuns.setUp(self)
        self.response = httpx.Response(429,headers={"Retry-After":"23"})
        call = SimpleNamespace(index=0, id="image1", function=SimpleNamespace(
            name="generate_image", arguments=json.dumps({"prompt":"A watercolor boat"})))
        self.create.side_effect = [stream(call=call)]
        await agent.process_message("/image A watercolor boat","boat",self.ws)
        self.assertEqual(self.create.await_count, 1)
        self.assertEqual(len(self.sent), 1)
        self.assertIn("23 seconds", history.load("boat")[-1]["content"])
        self.assertFalse(any(c.args[0]["type"] in ("image_generated","file_generated")
                             for c in self.ws.send_json.await_args_list))
        self.assertFalse(list(self.root.iterdir()))
