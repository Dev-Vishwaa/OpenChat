"""Check the side browser's session boundary and public-only network."""
import asyncio
import unittest
from unittest.mock import patch

from starlette.websockets import WebSocketDisconnect
from test_file_boundaries import local_test_client, main, unlock_client
import browser_network


class BrowserTests(unittest.TestCase):
    def test_display_pixels_and_logical_viewport(self):
        viewport = main.side_browser.viewport
        self.assertEqual(viewport({"width":875,"height":775,"scale":1.25}), (875,775,1.25,700,620))
        self.assertEqual(viewport({"width":875,"height":775,"scale":1.5}), (875,775,1.5,584,517))
        self.assertEqual(viewport({"width":640,"height":480}), (640,480,1,640,480))
        for scale in (None, True, 0, .1, 9, float("inf"), float("nan"), "2"):
            with self.assertRaises(ValueError):
                viewport({"width":875,"height":775,"scale":scale})
        with self.assertRaises(ValueError):
            viewport({"width":3840,"height":2160,"scale":.25})

    def test_requires_session_and_same_origin(self):
        with local_test_client() as client:
            with self.assertRaises(WebSocketDisconnect):
                with client.websocket_connect("ws://127.0.0.1/ws/browser"):
                    self.fail("No session")
            unlock_client(client)
            with self.assertRaises(WebSocketDisconnect):
                with client.websocket_connect("ws://127.0.0.1/ws/browser",headers={"Origin":"https://example.org"}):
                    self.fail("Cross origin")
            self.assertNotEqual(client.post("/api/browser/read",json={"url":"https://example.org"}).status_code,200)

    def test_no_privileged_or_nonpublic_navigation(self):
        check = main.side_browser.public_url
        for value in ("file:///example","chrome://version","about:blank","http://127.0.0.1/",
                      "https://192.168.0.1/","http://[::1]","https://user:secret@example.org",
                      "https://example.org:9001","data:text/html,foo",None):
            self.assertFalse(check(value))
        self.assertTrue(check("https://example.org/?a=b#news"))

    def test_local_urls_rejected_before_browser_launch(self):
        with local_test_client() as client, patch.object(main.side_browser,"new_page") as launch:
            unlock_client(client)
            with client.websocket_connect("ws://127.0.0.1/ws/browser") as ws:
                ws.send_json({"url":"http://127.0.0.1/", "width":360,"height":450})
                self.assertIn("error", ws.receive_json())
            launch.assert_not_called()


class BrowserNetworkTests(unittest.IsolatedAsyncioTestCase):
    async def test_network_is_ephemeral_and_checks_resolved_addresses(self):
        async with browser_network.public_network() as settings:
            port = int(settings["server"].split(":")[-1])
            for ip, dest_port in [("127.0.0.1",80),("192.168.1.1",443),("10.0.1.9",80),("93.184.216.34",8123)]:
                reader, writer = await asyncio.open_connection("127.0.0.1",port)
                with patch("socket.getaddrinfo",return_value=[(2,1,0,"",(ip,dest_port))]), \
                     patch("browser_network.asyncio.open_connection") as connect:
                    writer.write(b"\x05\x01\x00")
                    self.assertEqual(await reader.readexactly(2),b"\x05\x00")
                    writer.write(b"\x05\x01\x00\x03\x0bexample.org"+dest_port.to_bytes(2,"big"))
                    self.assertEqual(await reader.readexactly(2),b"\x05\x02")
                    connect.assert_not_called()
                writer.close()
                await writer.wait_closed()
        with self.assertRaises(OSError):
            await asyncio.open_connection("127.0.0.1",port)
