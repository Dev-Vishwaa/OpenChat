"""Own the checkpoint's isolated bot services for the lifetime of OpenChat."""
import asyncio
from http.client import HTTPConnection, HTTPException as HTTPError
import json
import os
from pathlib import Path
import shutil
import secrets
import socket
import subprocess
import sys
import threading
import time

import httpx
from fastapi import APIRouter, HTTPException, Request, Response

import config
import local_session

HOME = config.BASE_DIR / "integrations" / "rakazo"
APP = HOME / "runtime"
PRIVATE = config.BACKEND_DIR / "data" / "rakazo"
PROFILE = PRIVATE / "profile.json"
HOST = "127.0.0.1"
WEB, API, SUPERVISOR, PG = 5187, 3187, 7187, 54387
ORIGIN = f"http://{HOST}:{WEB}"
DB = "openchat-rakazo-db"
LINK_TOKEN = secrets.token_urlsafe(32)
AUTH_COOKIE = "openchat-rakazo.session_token"
HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
SERVICES = {"supervisor":"infra/sandboxes/supervisor", "api":"apps/api",
            "worker":"apps/worker", "web":"apps/web"}
router = APIRouter()


def healthy(port, route):
    conn = HTTPConnection(HOST, port, timeout=1)
    try:
        conn.request("GET",route)
        response = conn.getresponse()
        return response.status == 200
    except (OSError, HTTPError):
        return False
    finally:
        conn.close()


def google_connected(cookie):
    if not cookie or stack.status()["state"] != "ready":
        return False
    conn = HTTPConnection(HOST,API,timeout=2)
    try:
        conn.request("HEAD", "/internal/openchat/chat/completions", headers={
            "x-openchat-link":LINK_TOKEN, "cookie":f"{AUTH_COOKIE}={cookie}"})
        return conn.getresponse().status == 204
    except (OSError,HTTPError,ValueError):
        return False
    finally:
        conn.close()


def environment(profile, service):
    # Never pass the contents of OpenChat's environment to a bot or Vite.
    env = {k: os.environ[k] for k in ("PATH","SystemRoot","WINDIR","COMSPEC","PATHEXT","NUMBER_OF_PROCESSORS")
           if k in os.environ}
    home = str(PRIVATE/"process")
    env.update(TEMP=home, TMP=home, TMPDIR=home, HOME=home, USERPROFILE=home,
               NODE_ENV="production", OPENCHAT_PORT=str(config.PORT), WEB_PORT=str(WEB),
               API_PROXY_TARGET=f"http://{HOST}:{API}", RAKAZO_IMAGE_TAG="local",
               SCREEN_PROXY_SECRET=profile["SCREEN_PROXY_SECRET"])
    if service == "web":
        return env
    env.update(DATA_DIR=str(PRIVATE/"files"), SANDBOX_SUPERVISOR_TOKEN=profile["SANDBOX_SUPERVISOR_TOKEN"],
               SANDBOX_CONTROL_VIA_LOOPBACK="true", SUPERVISOR_HOST=HOST, SUPERVISOR_PORT=str(SUPERVISOR),
               RAKAZO_COMPUTER_IMAGE="rakazo/computer:local")
    if service == "supervisor":
        return env
    env.update({k:v for k,v in profile.items() if k != "DB_PASSWORD"})
    env.update(DATABASE_URL=f"postgres://rakazo_dev:{profile['DB_PASSWORD']}@{HOST}:{PG}/rakazo",
               OPENCHAT_WORKER_HEALTH=str(PRIVATE/"worker.json"), WEB_ORIGIN=ORIGIN,
               BETTER_AUTH_URL=ORIGIN, API_URL=env["API_PROXY_TARGET"], API_PORT=str(API), API_HOST=HOST,
               SANDBOX_SUPERVISOR_URL=f"http://{HOST}:{SUPERVISOR}", SANDBOX_PROVIDER="docker",
               CLOUD_AGENT_PROVIDER="none", WAKEUP_DRIVER="graphile", AGENT_RUNTIME="pi",
               SIGNUPS_ENABLED="false", AUTH_BREACHED_PASSWORD_CHECK_ENABLED="false",
               ANALYTICS_PROVIDER="none", PI_DEFAULT_PROVIDER="nvidia",
               PI_DEFAULT_MODEL=config.NEMOTRON_MODEL, NVIDIA_API_KEY=config.NEMOTRON_API_KEY)
    if service == "api":
        env.update(OPENCHAT_BOT_LINK=LINK_TOKEN, OPENCHAT_GEMINI_MODEL=config.GEMINI_MODEL)
        owner = PRIVATE / "owner-id"
        if owner.is_file():
            env["OPENCHAT_BOT_OWNER"] = owner.read_text(encoding="utf8").strip()
    # Direct chats start in the API. The worker handles queued and resumed turns.
    if service in ("api", "worker"):
        from side_browser import brave_binary
        from brave_review import GUIDE
        try:
            brave = brave_binary()
        except FileNotFoundError:
            brave = ""
        env.update(OPENCHAT_REVIEW_PYTHON=sys.executable,
                   OPENCHAT_REVIEW_SCRIPT=str(Path(__file__).resolve().with_name("brave_review.py")),
                   OPENCHAT_REVIEW_BRAVE=brave, OPENCHAT_REVIEW_GUIDE=GUIDE)
    return env


class Stack:
    def __init__(self):
        self.state = "off"
        self.detail = ""
        self.lock = threading.Lock()
        self.stop_event = threading.Event()
        self.children = {}
        self.database = None
        self.thread = None

    def status(self):
        if self.state == "ready" and any(p.poll() is not None for p in self.children.values()):
            self.state, self.detail = "error", "A bot service stopped. Retry to reconnect."
        return {"state":self.state, "detail":self.detail,
                "origin":ORIGIN if self.state == "ready" else None}

    def start(self):
        with self.lock:
            if self.stop_event.is_set() or self.state in {"starting","ready"}:
                return
            self.state, self.detail = "starting", "Starting bot workspace"
            self.thread = threading.Thread(target=self._launch, name="bot-workspace",daemon=True)
            self.thread.start()

    def _docker(self, *args, timeout=35):
        return subprocess.run(["docker", *args],capture_output=True, stdin=subprocess.DEVNULL,
                              timeout=timeout,creationflags=HIDDEN,text=True,errors="replace")

    def _database(self):
        # Closing a Windows terminal abruptly can leave the database running.
        # Only reclaim this exact installation's loopback container.
        label = "openchat.rakazo.root"
        folder = str((PRIVATE/"postgres").resolve())
        found = self._docker("inspect","--type=container",DB)
        if found.returncode == 0:
            info = json.loads(found.stdout)[0]
            if (info["Config"]["Labels"].get(label) == folder
                    and info["Config"]["Image"] == "postgres:18"
                    and info["State"]["Running"]
                    and info["NetworkSettings"]["Ports"].get("5432/tcp") ==
                        [{"HostIp":HOST,"HostPort":str(PG)}]):
                return info["Id"]
            raise RuntimeError("Unrelated database using the same name")
        db = self._docker("run","--pull=never","--rm","-d","--name",DB,
                          "--label",f"{label}={folder}", "-p",f"{HOST}:{PG}:5432",
                          "--mount",f"type=bind,source={folder},target=/var/lib/postgresql",
                          "postgres:18")
        if db.returncode:
            raise RuntimeError("Cannot start local database")
        return db.stdout.strip()

    def _launch(self):
        reason = "The local bot workspace is missing or incomplete."
        try:
            self._close_children()
            profile = json.loads(PROFILE.read_text(encoding="utf8"))
            if not (PRIVATE/"postgres/18/docker/PG_VERSION").is_file():
                raise RuntimeError()
            (PRIVATE/"process").mkdir(exist_ok=True)
            reason = "Node.js is required for the bot workspace."
            node = shutil.which("node")
            if not node:
                raise RuntimeError()
            for port in (WEB, API, SUPERVISOR):
                reason = f"Local port {port} is busy."
                with socket.socket() as sock:
                    sock.bind((HOST,port))
            self.detail = "Connecting to bot data"
            reason = "Start Docker Desktop and retry the bot workspace."
            self.database = self._database()
            reason = "The private bot database could not start."
            for _ in range(25):
                if self.stop_event.wait(.4):
                    raise RuntimeError()
                if self._docker("exec",self.database,"pg_isready","-q","-U","rakazo","-d","rakazo").returncode == 0:
                    break
            else:
                raise RuntimeError()
            self.detail = "Loading bots and conversations"
            started = time.time()
            for name,folder in SERVICES.items():
                reason = f"The bot {name} service could not start."
                self.children[name] = subprocess.Popen(
                    [node,str(HOME/"child.mjs"),name],cwd=APP/folder,env=environment(profile,name),
                    stdin=subprocess.PIPE,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,creationflags=HIDDEN)
                threading.Thread(target=self._drain,args=(name,self.children[name]),daemon=True).start()
            deadline = time.monotonic() + 110
            while time.monotonic() < deadline:
                if self.stop_event.wait(.4):
                    raise RuntimeError()
                for name,child in self.children.items():
                    if child.poll() is not None:
                        reason = f"The bot {name} service stopped during startup."
                        raise RuntimeError()
                marker = PRIVATE/"worker.json"
                if (marker.exists() and marker.stat().st_mtime >= started and healthy(API,"/ready")
                        and healthy(SUPERVISOR,"/health") and healthy(WEB,"/")):
                    self.state,self.detail = "ready",""
                    return
            reason = "Bot services took too long to start. Retry when Docker is ready."
            raise RuntimeError()
        except Exception:
            self._close_children()
            self.state,self.detail = "error",reason

    @staticmethod
    def _drain(name, child):
        # The provider's stderr may include sensitive account information.
        # Keep it out of OpenChat's logs and API responses.
        for _ in child.stderr:
            pass

    def _close_children(self):
        for child in self.children.values():
            if child.stdin:
                child.stdin.close()
        for child in self.children.values():
            try:
                child.wait(timeout=14)
            except subprocess.TimeoutExpired:
                child.terminate()
                child.wait(timeout=5)
        self.children.clear()
        if self.database:
            self._docker("stop","-t","20",self.database)
            self.database = None

    def close(self):
        self.stop_event.set()
        if self.thread:
            self.thread.join()
        self.state = "off"
        self._close_children()


stack = Stack()


@router.get("/api/bots")
async def bot_status():
    return stack.status()


@router.post("/api/bots/session")
async def open_workspace(request: Request):
    token, remaining = await linked_session(request.cookies)
    response = Response(status_code=204)
    set_cookie(response, request, token, remaining)
    return response


def set_cookie(response, request, token, remaining):
    if token != request.cookies.get(AUTH_COOKIE):
        response.set_cookie(AUTH_COOKIE, token, httponly=True, samesite="strict",
                            secure=request.url.scheme == "https", path="/", max_age=remaining)
        response.headers["X-Workspace-Session"] = "new"


async def linked_session(cookies):
    # LocalSessionMiddleware validates the exact Origin and local browser session.
    # Only pass the expiry and the workspace's own cookie to the private API.
    expiry = local_session.session_expiry(cookies.get(local_session.COOKIE))
    if expiry <= time.time():
        raise HTTPException(401, "Unlock OpenChat")
    if stack.status()["state"] != "ready":
        raise HTTPException(503, "Bot workspace is not ready.")
    current = cookies.get(AUTH_COOKIE)
    headers = {"x-openchat-link": LINK_TOKEN, "x-openchat-expires": str(expiry), "origin": ORIGIN}
    try:
        async with httpx.AsyncClient(timeout=8, trust_env=False, follow_redirects=False,
                                     cookies={AUTH_COOKIE: current} if current else {}) as client:
            result = await client.post(
                f"http://{HOST}:{API}/api/auth/openchat-session", headers=headers, json={})
        token = result.cookies.get(AUTH_COOKIE)
    except (httpx.HTTPError, httpx.CookieConflict, ValueError):
        raise HTTPException(502, "Bot workspace connection failed.") from None
    if result.status_code != 200 or not (current or token):
        raise HTTPException(403, "Unable to open the linked bot workspace.")
    remaining = int(expiry - time.time())
    if remaining < 1:
        raise HTTPException(401, "Unlock OpenChat")
    return token or current, remaining


@router.post("/api/bots/retry")
async def retry():
    if stack.state != "error":
        raise HTTPException(409,"No failed workspace to retry.")
    await asyncio.to_thread(stack.start)
    return stack.status()
