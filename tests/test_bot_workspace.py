"""No live Docker, provider or personal conversation needed."""
import json
import unittest
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, patch
import test_chat_runs
from test_file_boundaries import local_test_client, main, unlock_client
from test_turn_plan import stream
import agent
import bot_workspace as bots
import config
import history


class BotBoundary(unittest.TestCase):
    def test_owner_session_requires_pairing_and_only_forwards_bot_cookie(self):
        workspace = main.bot_workspace
        # The file-boundary harness imports main with an isolated module cache.
        httpx = workspace.httpx
        with local_test_client() as client, patch.object(workspace, "stack", bots.Stack()) as stack:
            url = "/api/bots/session"
            self.assertEqual(client.post(url).status_code, 401)
            unlock_client(client)
            self.assertEqual(client.post(url, headers={"Origin":"https://example.org"}).status_code, 403)
            self.assertEqual(client.post(url).status_code, 503)
            stack.state = "ready"
            cookie = workspace.AUTH_COOKIE
            replies = [
                httpx.Response(200, headers=[("set-cookie", cookie+"=signed%2Bvalue; HttpOnly"),
                                             ("set-cookie","unrelated=session")]),
                httpx.Response(200), httpx.Response(403, text="upstream details"),
                httpx.ConnectError("upstream details"),
            ]
            with patch.object(httpx.AsyncHTTPTransport, "handle_async_request",
                              new=AsyncMock(side_effect=replies)) as send:
                opened = client.post(url, json={"userId":"ignored"})
                self.assertEqual(opened.status_code, 204)
                self.assertFalse(opened.content)
                self.assertIn("HttpOnly", opened.headers["set-cookie"])
                self.assertIn("SameSite=strict", opened.headers["set-cookie"])
                self.assertNotIn("unrelated", client.cookies)
                first = send.await_args.args[0]
                self.assertNotIn("cookie", first.headers)
                self.assertEqual(first.content, b"{}")
                self.assertEqual(first.headers["x-openchat-link"],workspace.LINK_TOKEN)
                self.assertEqual(first.headers["x-openchat-expires"],
                                 client.cookies[workspace.local_session.COOKIE].split(".")[0])
                reused = client.post(url)
                self.assertEqual(reused.status_code, 204)
                self.assertNotIn("set-cookie", reused.headers)
                self.assertEqual(send.await_args.args[0].headers["cookie"],cookie+"=signed%2Bvalue")
                for code in (403,502):
                    failure = client.post(url)
                    self.assertEqual(failure.status_code, code)
                    self.assertNotIn("upstream details", failure.text)

    def test_session_and_retry(self):
        with local_test_client() as client, patch.object(main.bot_workspace,"stack",bots.Stack()) as stack:
            self.assertEqual(client.get("/api/bots").status_code,401)
            unlock_client(client)
            self.assertEqual(client.get("/api/bots").json(),{"state":"off","detail":"","origin":None})
            self.assertEqual(client.post("/api/bots/retry").status_code,409)
            with patch.object(stack,"start") as start:
                stack.state="error"
                self.assertEqual(client.post("/api/bots/retry").status_code,200)
                start.assert_called_once()
            self.assertIn(bots.ORIGIN,client.get("/").headers["content-security-policy"])
            self.assertNotIn(bots.ORIGIN,client.get("/runtime-key").headers["content-security-policy"])

    def test_scope_keys_by_service(self):
        profile={"SCREEN_PROXY_SECRET":"screen","SANDBOX_SUPERVISOR_TOKEN":"control",
                 "ENCRYPTION_KEY":"store","DB_PASSWORD":"db"}
        for name in bots.SERVICES:
            env=bots.environment(profile,name)
            self.assertEqual("DATABASE_URL" in env,name in ("worker","api"))
            self.assertEqual("ENCRYPTION_KEY" in env,name in ("worker","api"))
            self.assertEqual("NVIDIA_API_KEY" in env,name in ("worker","api"))
            self.assertEqual("OPENCHAT_BOT_LINK" in env,name=="api")
            for key in ("OPENCHAT_REVIEW_BRAVE","OPENCHAT_REVIEW_PYTHON","OPENCHAT_REVIEW_SCRIPT","OPENCHAT_REVIEW_GUIDE"):
                self.assertEqual(key in env,name in ("worker","api"))
            self.assertNotIn("DB_PASSWORD",env)
            self.assertNotIn("GEMINI_API_KEY",env)
        with local_test_client() as client, patch.object(config,"GEMINI_API_KEY","private-provider-key"):
            unlock_client(client)
            response=client.get("/api/runtime")
            self.assertEqual(response.json()["gemini_source"],"server")
            self.assertNotIn("private-provider-key",response.text)

    def test_gemini_needs_an_authenticated_session(self):
        with patch.object(config,"GEMINI_API_KEY",""):
            with self.assertRaisesRegex(ValueError,"Open Bots"):
                agent.gemini_client(NS())


class ProviderSelection(unittest.IsolatedAsyncioTestCase):
    setUp = test_chat_runs.ReplacementRuns.setUp

    async def test_switch_models_per_run(self):
        self.ws.request={"provider":"gemini"}
        google=NS(chat=NS(completions=NS(create=AsyncMock(return_value=stream("Hello")))),close=AsyncMock())
        with patch.object(agent,"gemini_client",return_value=google):
            await agent.process_message("Hello", "gem", self.ws)
        call=google.chat.completions.create.await_args.kwargs
        self.assertEqual(call["model"],config.GEMINI_MODEL)
        self.assertNotIn("extra_body",call)
        self.create.assert_not_called()
        google.close.assert_awaited_once()
        self.assertEqual(history.load("gem")[-1]["content"],"Hello")
        for key,model in (("ultra",config.NEMOTRON_ULTRA),("lightning",config.NEMOTRON_LIGHTNING)):
            self.ws.request={"provider":key}
            self.create.return_value=stream("Hi")
            await agent.process_message("Hi",key,self.ws)
            self.assertEqual(self.create.await_args.kwargs["model"],model)

    async def test_quota_does_not_send_to_another_provider(self):
        error=RuntimeError("private upstream details")
        error.status_code=429
        self.ws.request={"provider":"gemini"}
        google=NS(chat=NS(completions=NS(create=AsyncMock(side_effect=error))),close=AsyncMock())
        with patch.object(agent,"gemini_client",return_value=google):
            await agent.process_message("Hello","limit",self.ws)
        self.create.assert_not_called()
        google.close.assert_awaited_once()
        event=self.ws.send_json.await_args.args[0]
        self.assertIn("quota",event["message"])
        self.assertNotIn("private",json.dumps(event))
