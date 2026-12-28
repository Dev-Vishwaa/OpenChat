"""Offline boundary regression tests; no Docker/model/provider calls.

Run from project root: python -m unittest discover -s tests -v
HTTP tests use real FastAPI handlers with only the agent and extraction mocked.
The tools package initializer is bypassed to avoid unrelated provider imports.
"""
import ast
import asyncio
import importlib
import json
import os
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import AsyncMock, MagicMock, Mock, patch
import zipfile

BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))
import config
import local_session
import history
import file_store as store

tools_package = types.ModuleType("tools")
tools_package.__path__ = [str(BACKEND / "tools")]
sandbox_module = types.ModuleType("tools.sandbox_manager")
sandbox_module.get_sandbox = Mock(side_effect=AssertionError("Unexpected Docker access"))
agent_module = types.ModuleType("agent")
agent_module.process_message = AsyncMock()
agent_module.conversations = {}
with patch.dict(sys.modules, {"tools": tools_package, "tools.sandbox_manager": sandbox_module,
                              "agent": agent_module}):
    file_reader = importlib.import_module("tools.file_reader")
    preview = importlib.import_module("tools.preview_generator")
    app_generator = importlib.import_module("tools.app_generator")
    main = importlib.import_module("main")
from fastapi.testclient import TestClient


LOCAL_URL = "http://127.0.0.1"
def local_test_client():
    return TestClient(main.app, base_url=LOCAL_URL, client=("127.0.0.1", 40000),
                      headers={"Origin": LOCAL_URL})


def unlock_client(client):
    from local_session import PAIRING_CODE
    response = client.post("/login", data={"code": PAIRING_CODE}, follow_redirects=False)
    assert response.status_code == 303


class FileBoundaries(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.paths = {name: self.root / folder for name, folder in [
            ("UPLOAD_DIR", "uploads"), ("OUTPUT_DIR", "outputs"),
            ("CONVERSATIONS_DIR", "conversations"), ("GENERATED_APPS_DIR", "apps")]}
        for path in self.paths.values():
            path.mkdir()
        p = patch.multiple(config, **self.paths, UPLOAD_MAX_BYTES=64)
        p.start()
        self.addCleanup(p.stop)
        self.client = local_test_client()
        unlock_client(self.client)
        self.addCleanup(self.client.close)
        main.conversations.clear()
        main.process_message.reset_mock()

    def test_active_downloads_are_attachments_for_get_and_head(self):
        for ext in ("html", "htm", "xhtml", "svg", "xml", "js", "unknown"):
            name = "sample." + ext
            (self.paths["OUTPUT_DIR"] / name).write_text("sample")
            for method in (self.client.get, self.client.head):
                with self.subTest(name=name, method=method.__name__):
                    response = method("/api/download/" + name)
                    self.assertEqual(response.status_code, 200)
                    self.assertTrue(response.headers["content-disposition"].startswith("attachment;"))
                    self.assertEqual(response.headers["x-content-type-options"], "nosniff")
                    self.assertIn("sandbox", response.headers["content-security-policy"])

    def test_raster_and_pdf_use_explicit_inline_types(self):
        for name, mime in [("image.png", "image/png"), ("report.pdf", "application/pdf")]:
            (self.paths["OUTPUT_DIR"] / name).write_bytes(b"fixture")
            response = self.client.get("/api/download/" + name)
            self.assertEqual(response.headers["content-type"], mime)
            self.assertTrue(response.headers["content-disposition"].startswith("inline;"))

    def test_html_preview_is_returned_as_json(self):
        (self.paths["OUTPUT_DIR"] / "demo.html").write_text("<p>hello</p>")
        response = self.client.get("/api/preview/demo.html")
        self.assertEqual(response.headers["content-type"], "application/json")
        self.assertEqual(response.json()["view_type"], "iframe_html")
        self.assertEqual(response.json()["content"], "<p>hello</p>")

    def test_opaque_origin_cannot_access_api_or_websockets(self):
        from starlette.websockets import WebSocketDisconnect
        headers = {"Origin": "null"}
        self.assertEqual(self.client.get("/api/conversations", headers=headers).status_code, 403)
        for endpoint in ("/ws/chat", "/ws/transcribe"):
            with self.assertRaises(WebSocketDisconnect):
                with self.client.websocket_connect("ws://127.0.0.1" + endpoint, headers=headers):
                    self.fail("opaque origin was accepted")

    def test_safe_existing_files_and_legacy_references(self):
        path = self.paths["OUTPUT_DIR"] / "report.txt"
        path.write_text("report")
        self.assertEqual(store.resolve_file("report.txt"), path)
        self.assertEqual(store.resolve_file("outputs/report.txt"), path)
        self.assertEqual(self.client.get("/api/download/report.txt").text, "report")
        self.assertEqual(self.client.head("/api/download/report.txt").status_code, 200)
        self.assertEqual(self.client.get("/api/preview/report.txt").json()["content"], "report")

    def test_traversal_absolute_windows_and_encoded_paths_rejected(self):
        for bad in ["../secret.txt", "/etc/passwd", "C:/secret.txt", "C:secret.txt",
                    "..\\secret.txt", "outputs/../config.py", "uploads//x.txt",
                    "%2e%2e%2fsecret.txt", "secret.txt:stream", "a\x00.txt", ".env"]:
            with self.subTest(path=bad):
                with self.assertRaises(store.InvalidPath):
                    store.resolve_file(bad)
                self.assertFalse(preview.generate_preview(bad)["success"])

    def test_backend_and_working_directory_files_are_not_downloadable(self):
        secret = self.root / "secret.txt"
        secret.write_text("private")
        old = Path.cwd()
        try:
            os.chdir(self.root)
            self.assertEqual(self.client.get("/api/download/secret.txt").status_code, 404)
            self.assertFalse(self.client.get("/api/preview/secret.txt").json()["success"])
        finally:
            os.chdir(old)
        self.assertFalse(self.client.get("/api/preview/%2Fetc%2Fpasswd").json()["success"])

    def test_symlinks_rejected_in_files_and_subdirectories(self):
        secret = self.root / "secret.txt"
        secret.write_text("private")
        try:
            (self.paths["OUTPUT_DIR"] / "link.txt").symlink_to(secret)
            (self.paths["GENERATED_APPS_DIR"] / "link").symlink_to(self.root, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("Symlink creation not supported in this test environment")
        with self.assertRaises(store.InvalidPath):
            store.resolve_file("link.txt")
        with self.assertRaises(store.InvalidPath):
            store.confined_path(self.paths["GENERATED_APPS_DIR"], "link/escaped.txt", nested=True)
        self.assertEqual(self.client.get("/api/download/link.txt").status_code, 400)

    def test_root_symlinks_rejected(self):
        link = self.root / "linked-root"
        try:
            link.symlink_to(self.paths["UPLOAD_DIR"], target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("Symlinks unavailable")
        with self.assertRaises(store.InvalidPath):
            store.confined_path(link, "file.txt")

    def test_upload_names_are_unique_and_do_not_overwrite(self):
        with patch.object(main.file_reader, "execute", AsyncMock(return_value={"content": "hello"})) as reader:
            responses = [self.client.post("/api/upload", files={"file": ("notes.txt", b"hello")}) for _ in range(2)]
        for r in responses:
            self.assertEqual(r.status_code, 200)
            data = r.json()
            self.assertEqual(data["filename"], "notes.txt")
            self.assertRegex(data["stored_filename"], r"^[a-f0-9]{32}\.txt$")
            self.assertEqual(data["size_bytes"], 5)
            self.assertEqual(store.resolve_file("uploads/" + data["stored_filename"]).read_bytes(), b"hello")
        self.assertNotEqual(responses[0].json()["file_id"], responses[1].json()["file_id"])
        self.assertTrue(reader.call_args.kwargs["filepath"].startswith("uploads/"))

    def test_upload_validation_and_cleanup(self):
        for name, data, expected in [("../escape.txt", b"a", 400), ("program.exe", b"a", 415),
                                     ("empty.txt", b"", 400), ("large.txt", b"x" * 65, 413)]:
            with self.subTest(name=name), patch.object(main.file_reader, "execute", AsyncMock()) as reader:
                r = self.client.post("/api/upload", files={"file": (name, data)})
                self.assertEqual(r.status_code, expected)
                reader.assert_not_called()
                self.assertEqual(list(self.paths["UPLOAD_DIR"].iterdir()), [])

    def test_extraction_failure_is_not_success(self):
        with patch.object(main.file_reader, "execute", AsyncMock(return_value={"error": "failed"})):
            r = self.client.post("/api/upload", files={"file": ("document.pdf", b"%PDF")})
        self.assertEqual(r.status_code, 422)
        self.assertEqual(list(self.paths["UPLOAD_DIR"].iterdir()), [])

    def test_upload_id_collision_preserves_existing_file(self):
        collision = "a" * 32
        path = self.paths["UPLOAD_DIR"] / (collision + ".txt")
        path.write_text("keep")
        with patch.object(main.uuid, "uuid4", return_value=types.SimpleNamespace(hex=collision)):
            r = self.client.post("/api/upload", files={"file": ("notes.txt", b"new")})
        self.assertEqual(r.status_code, 500)
        self.assertEqual(path.read_text(), "keep")

    def test_request_size_checked_before_multipart_parsing(self):
        r = self.client.post("/api/upload", content=b"", headers={"content-length": "99999999"})
        self.assertEqual(r.status_code, 413)
        boundary = "test-boundary"
        def chunks():
            yield (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="large.txt"\r\n\r\n').encode()
            for _ in range(18):
                yield b"x" * 65536
            yield f"\r\n--{boundary}--\r\n".encode()
        r = self.client.post("/api/upload", content=chunks(), headers={"content-type": f"multipart/form-data; boundary={boundary}"})
        self.assertEqual(r.status_code, 413)
        self.assertEqual(list(self.paths["UPLOAD_DIR"].iterdir()), [])

    def test_conversation_validation_for_http_and_websocket(self):
        for bad in ["../escape", "C:escape", ".env", "bad/name", "bad\\name", "", "x" * 129]:
            with self.assertRaises(store.InvalidPath):
                store.conversation_path(bad)
        for method in ("get", "delete", "put"):
            kwargs = {"json": {"title": "title"}} if method == "put" else {}
            self.assertEqual(getattr(self.client, method)("/api/conversations/C:escape", **kwargs).status_code, 400)
        with self.client.websocket_connect("ws://127.0.0.1/ws/chat") as ws:
            ws.send_json({"type": "message", "content": "hello", "conversation_id": "../escape"})
            self.assertEqual(ws.receive_json()["type"], "error")
            ws.send_json([])
            self.assertEqual(ws.receive_json()["type"], "error")
            ws.send_json({"type": "new_chat"})
            self.assertRegex(ws.receive_json()["conversation_id"], r"^[a-f0-9-]+$")
        main.process_message.assert_not_called()

    def test_legacy_conversation_id_still_works(self):
        path = store.conversation_path("test_123")
        path.write_text(json.dumps([{"role": "user", "content": "hello"}]))
        self.assertEqual(self.client.get("/api/conversations/test_123").status_code, 200)
        self.assertEqual(self.client.put("/api/conversations/test_123", json={"title": "renamed"}).status_code, 200)
        self.assertEqual(self.client.delete("/api/conversations/test_123").status_code, 200)

    def test_file_reader_rejects_outside_paths_before_sandbox(self):
        with patch.object(file_reader, "get_sandbox") as sandbox:
            result = asyncio.run(file_reader.execute(filepath=str(self.root / "secret.txt")))
        self.assertIn("error", result)
        sandbox.assert_not_called()

    def test_file_reader_accepts_managed_reference(self):
        (self.paths["UPLOAD_DIR"] / "notes.txt").write_text("hello")
        sandbox = MagicMock()
        box = sandbox.__aenter__.return_value
        box.run = AsyncMock(side_effect=["",json.dumps({"content":"hello"})])
        with patch.object(file_reader, "get_sandbox", return_value=sandbox):
            self.assertEqual(asyncio.run(file_reader.execute(filepath="uploads/notes.txt"))["content"], "hello")

    def test_generated_app_rejects_invalid_manifest_before_writing(self):
        for path in ["../escape.py", "/tmp/escape.py", "C:/escape.py", "src/../../escape.py", "src\\escape.py", "CON.txt"]:
            result = asyncio.run(app_generator.execute(name="demo", files=[{"path": path, "content": "x"}]))
            self.assertIn("error", result)
        result = asyncio.run(app_generator.execute(name="../escape", files=[{"path": "a.txt", "content": "x"}]))
        self.assertIn("error", result)
        self.assertEqual(list(self.paths["GENERATED_APPS_DIR"].iterdir()), [])
        self.assertEqual(list(self.paths["OUTPUT_DIR"].iterdir()), [])

    def test_generated_app_rejects_duplicate_and_conflicting_paths(self):
        for paths in [("A.txt", "a.txt"), ("src", "src/a.txt")]:
            result = asyncio.run(app_generator.execute(name="demo", files=[{"path": p, "content": "x"} for p in paths]))
            self.assertIn("error", result)

    def test_single_page_preserves_source_bytes(self):
        html = "<!DOCTYPE html>\n<h1>★</h1>\r\n"
        game = asyncio.run(app_generator.execute(name="stars", html=html, _single_page=True))
        self.assertEqual(store.resolve_file(game["preview_file"]).read_bytes(),html.encode())
        with zipfile.ZipFile(store.resolve_file(game["file"])) as z:
            self.assertEqual(z.read("index.html"),html.encode())

    def test_generated_app_zip_roundtrip_and_unique_ids(self):
        files = [{"path": "src/index.html", "content": "<h1>Hello</h1>"},
                 {"path": ".gitignore", "content": "node_modules/"}]
        first, second = [asyncio.run(app_generator.execute(name="demo", files=files)) for _ in range(2)]
        self.assertNotIn("error", first)
        self.assertNotEqual(first["file"], second["file"])
        with zipfile.ZipFile(store.resolve_file(first["file"])) as z:
            self.assertEqual(z.read("src/index.html"), b"<h1>Hello</h1>")
            self.assertIsNone(z.testzip())
        self.assertTrue(store.resolve_file(first["preview_file"]).is_file())

    def test_agent_emits_explicit_artifacts_only(self):
        source = (BACKEND / "agent.py").read_text()
        self.assertNotIn("_get_files_snapshot",source)
        self.assertIn("pdf_delivery.final_outputs(", source)
        import pdf_delivery
        turn = [{"role":"user","content":"Export the table"},
                {"role":"tool","content":'{"files":["report.csv"],"output":"old.csv"}'},
                {"role":"assistant","content":"Saved"}]
        self.assertEqual(pdf_delivery.final_outputs(turn), ["report.csv"])

if __name__ == "__main__":
    unittest.main()
