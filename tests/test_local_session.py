import unittest
import sys
import tempfile
from pathlib import Path
from unittest.mock import Mock, patch

from starlette.websockets import WebSocketDisconnect
from test_file_boundaries import LOCAL_URL, local_test_client, main, unlock_client
import local_session
import config


class LocalSessionTests(unittest.TestCase):
    def setUp(self):
        self.client = local_test_client()
        self.addCleanup(self.client.close)

    def test_private_routes_require_a_session(self):
        for path in ("/api/conversations", "/api/conversations/demo", "/api/download/demo.txt",
                     "/api/preview/demo.html", "/api/upload", "/app.js", "/docs"):
            self.assertEqual(self.client.get(path).status_code, 401, path)
        for method, path in (("post", "/api/upload"), ("delete", "/api/conversations/demo"),
                             ("put", "/api/conversations/demo")):
            self.assertEqual(getattr(self.client, method)(path).status_code, 401)
        self.assertEqual(self.client.get("/", follow_redirects=False).headers["location"], "/login")
        for path in ("/ws/chat", "/ws/transcribe"):
            with self.assertRaises(WebSocketDisconnect):
                with self.client.websocket_connect("ws://127.0.0.1" + path):
                    self.fail("anonymous websocket connected")

    def test_login_cookie_expiry_and_tampering(self):
        self.assertNotIn(local_session.PAIRING_CODE, self.client.get("/login").text)
        self.assertEqual(self.client.post("/login", data={"code": "incorrect"}).status_code, 401)
        unlock_client(self.client)
        token = self.client.cookies.get(local_session.COOKIE)
        self.assertEqual(self.client.head("/api/session").status_code, 204)
        with patch("local_session.time.time", return_value=local_session.session_expiry(token) + 1):
            self.assertEqual(self.client.head("/api/session").status_code, 401)
        self.client.cookies.clear()
        self.client.cookies.set(local_session.COOKIE, token + "a")
        self.assertEqual(self.client.head("/api/session").status_code, 401)

    def test_launcher_ticket_is_single_use_private_and_bound_to_this_instance(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(config, "CONVERSATIONS_DIR", folder / "conversations"))
        login = self.client.get("/login")
        instance = login.headers["X-OpenChat-Instance"]
        url = local_session.launch_url(LOCAL_URL, instance)
        ticket = url.split("#launch=")[1]
        self.assertNotIn(ticket, local_session._launch_path().read_text())
        self.assertNotIn(ticket, self.client.get("/login").text)

        def redeem():
            return self.client.post("/login", data={"code": ticket}, follow_redirects=False)

        with patch.object(local_session, "INSTANCE_ID", "different-process"):
            self.assertEqual(redeem().status_code, 401)
        self.assertEqual(self.client.post("/login", data={"code": ticket},
                         headers={"Origin":"https://other.invalid"}).status_code, 403)
        self.assertEqual(redeem().status_code, 303)
        self.assertFalse(local_session._launch_path().exists())
        self.assertEqual(self.client.head("/api/session").status_code, 204)
        self.client.cookies.clear()
        self.assertEqual(redeem().status_code, 401)
        ticket = local_session.launch_url(LOCAL_URL, instance).split("#launch=")[1]
        with patch("local_session.time.time", return_value=local_session.time.time() + 61):
            self.assertEqual(redeem().status_code, 401)
        self.assertEqual(self.client.head("/api/session").status_code, 401)

    def test_host_origin_and_peer_checks_precede_handlers(self):
        unlock_client(self.client)
        for origin in ("null", "https://other.invalid", "http://127.0.0.1:9000"):
            self.assertEqual(self.client.get("/api/conversations", headers={"Origin": origin}).status_code, 403)
            for path in ("/ws/chat", "/ws/transcribe"):
                with self.assertRaises(WebSocketDisconnect):
                    with self.client.websocket_connect("ws://127.0.0.1" + path, headers={"Origin": origin}):
                        self.fail("wrong origin accepted")
        del self.client.headers["origin"]
        with self.assertRaises(WebSocketDisconnect):
            with self.client.websocket_connect("ws://127.0.0.1/ws/chat"):
                self.fail("missing origin accepted")
        self.assertEqual(self.client.delete("/api/conversations/sample").status_code, 403)
        self.assertEqual(self.client.get("/", headers={"Host": "other.invalid"}).status_code, 403)
        from fastapi.testclient import TestClient
        with TestClient(main.app, base_url=LOCAL_URL, client=("192.0.2.1", 1234)) as remote:
            self.assertEqual(remote.get("/login").status_code, 403)

    def test_body_and_field_limits(self):
        unlock_client(self.client)
        self.assertEqual(self.client.post("/login", content=b"x"*9000).status_code, 413)
        self.assertEqual(self.client.put("/api/conversations/demo", json={"title":"x"*201}).status_code, 422)
        with self.client.websocket_connect("ws://127.0.0.1/ws/chat") as ws:
            for item in ({"content": "x" * (config.CHAT_MAX_CHARS + 1)}, {"content": {}},
                         {"type": "edit_message", "index": -1}, {"mode": "unknown"}):
                ws.send_json({"type": "message", "conversation_id": "unit", "content": "hello", **item})
                self.assertEqual(ws.receive_json()["type"], "error")
            ws.send_text(" " * (config.CHAT_FRAME_BYTES + 1))
            with self.assertRaises(WebSocketDisconnect) as closed:
                ws.receive_text()
            self.assertEqual(closed.exception.code, 1009)

    def test_audio_frame_limit_precedes_recognition(self):
        unlock_client(self.client)
        vosk = Mock()
        recognizer = vosk.KaldiRecognizer.return_value
        recognizer.AcceptWaveform.return_value = False
        recognizer.PartialResult.return_value = '{"partial": "hello"}'
        with patch.object(main.speech, "_local_model", return_value=object()), patch.dict(sys.modules, {"vosk": vosk}):
            with self.client.websocket_connect("ws://127.0.0.1/ws/transcribe") as ws:
                ws.receive_json()
                ws.receive_json()
                ws.send_bytes(b"\x00" * 1024)
                self.assertEqual(ws.receive_json()["text"], "hello")
                ws.send_bytes(b"\x00" * 65537)
                with self.assertRaises(WebSocketDisconnect) as closed:
                    ws.receive_text()
                self.assertEqual(closed.exception.code, 1009)
                recognizer.AcceptWaveform.assert_called_once()

    def test_explicit_finish_returns_final_words_before_close(self):
        unlock_client(self.client)
        vosk = Mock()
        rec = vosk.KaldiRecognizer.return_value
        rec.AcceptWaveform.return_value = False
        rec.PartialResult.return_value = '{"partial":"good"}'
        rec.FinalResult.return_value = '{"text":"good morning"}'
        with patch.object(main.speech, "_local_model", return_value=object()), patch.dict(sys.modules, {"vosk": vosk}):
            with self.client.websocket_connect("ws://127.0.0.1/ws/transcribe") as ws:
                self.assertEqual(ws.receive_json()["type"],"status")
                self.assertEqual(ws.receive_json()["type"],"ready")
                ws.send_bytes(bytes(4096))
                self.assertEqual(ws.receive_json()["text"],"good")
                ws.send_text("finish")
                self.assertEqual(ws.receive_json(), {"type":"final","text":"good morning"})
                self.assertEqual(ws.receive_json(), {"type":"done"})
                rec.FinalResult.assert_called_once()

    def test_dictation_missing_engine_reports_error(self):
        unlock_client(self.client)
        with patch.object(main.speech,"open_decoder",side_effect=RuntimeError("unavailable")):
            with self.client.websocket_connect("ws://127.0.0.1/ws/transcribe") as ws:
                ws.receive_json()
                self.assertEqual(ws.receive_json()["type"],"error")

    def test_valid_session_reaches_chat(self):
        unlock_client(self.client)
        with self.client.websocket_connect("ws://127.0.0.1/ws/chat") as ws:
            ws.send_json({"type": "new_chat"})
            self.assertEqual(ws.receive_json()["type"], "new_chat")
