"""Authentication for a single local OpenChat process."""
import asyncio
import hashlib
import hmac
import ipaddress
import json
import re
import secrets
import time
from contextlib import asynccontextmanager

from fastapi import APIRouter, Form, Request
from starlette.datastructures import Headers
from starlette.requests import HTTPConnection
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse

import config
from history import write_json

router = APIRouter()
PAIRING_CODE = secrets.token_urlsafe(18)
INSTANCE_ID = secrets.token_hex(16)
LAUNCH_SECONDS = 60
_SIGNING_KEY = secrets.token_bytes(32)
SESSION_SECONDS = 12 * 60 * 60
COOKIE = "openchat_session"
LOCAL_HOST = re.compile(r"(?:localhost|127\.0\.0\.1|\[::1\])(?::[0-9]{1,5})?")

@asynccontextmanager
async def lifespan(app):
    print("Backup pairing code for manual sign-in: " + PAIRING_CODE, flush=True)
    yield


def _launch_path():
    return config.CONVERSATIONS_DIR.parent / f".launch-{config.PORT}.json"


def launch_url(base_url, instance_id):
    """Let a new launcher process open an existing server without storing a password."""
    ticket = secrets.token_urlsafe(32)
    write_json(_launch_path(), {
        "digest": hashlib.sha256((instance_id + ticket).encode()).hexdigest(),
        "expires": time.time() + LAUNCH_SECONDS,
    })
    # A fragment never enters HTTP request lines or server access logs.
    return f"{base_url}/login#launch={ticket}"


def _redeem_launch(ticket):
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", ticket):
        return False
    path = _launch_path()
    try:
        saved = json.loads(path.read_text("utf-8"))
        expected = hashlib.sha256((INSTANCE_ID + ticket).encode()).hexdigest()
        if time.time() >= saved["expires"] or not hmac.compare_digest(saved["digest"], expected):
            return False
        # No await between checking and consuming the single-use ticket.
        path.unlink()
    except (OSError, ValueError, TypeError, KeyError):
        return False
    return True


def signature(value):
    return hmac.new(_SIGNING_KEY, value.encode("ascii"), hashlib.sha256).hexdigest()


def issue_session():
    value = f"{int(time.time()) + SESSION_SECONDS}.{secrets.token_hex(16)}"
    return value + "." + signature(value)


def session_expiry(cookie):
    if not cookie or not re.fullmatch(r"[0-9]{1,12}\.[0-9a-f]{32}\.[0-9a-f]{64}", cookie):
        return 0
    value, supplied = cookie.rsplit(".", 1)
    return int(value.split(".")[0]) if hmac.compare_digest(signature(value), supplied) else 0


def login_page(invalid=False):
    nonce = secrets.token_urlsafe(24)
    error = '<p role="alert">Incorrect pairing code. Try the code in the server terminal.</p>' if invalid else ''
    return HTMLResponse(f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Unlock OpenChat</title>
<style>body{{font:1rem system-ui;color:#eee;background:#10141a;margin:12vh auto;padding:1.5rem;max-width:30rem}}
input,button{{font:inherit;padding:.7rem;margin:.6rem 0}} label,input{{display:block}}</style>
<main><h1>Unlock OpenChat</h1><p>Run the OpenChat start file to sign in automatically, or enter the backup code from the server terminal.</p>
{error}<form method="post" action="/login"><label for="code">Pairing code</label>
<input id="code" name="code" type="password" maxlength="64" autocomplete="off" required autofocus>
<button>Unlock OpenChat</button></form></main>
<script nonce="{nonce}">
function openFromLauncher() {{
    const ticket = new URLSearchParams(location.hash.slice(1)).get('launch');
    if (!ticket) return;
    history.replaceState(null, '', '/login');
    document.querySelector('main').hidden = true;
    const form = document.createElement('form');
    form.method = 'post';
    form.action = '/login';
    const value = document.createElement('input');
    value.type = 'hidden';
    value.name = 'code';
    value.value = ticket;
    form.append(value);
    document.body.append(form);
    form.submit();
}}
window.addEventListener('hashchange', openFromLauncher);
openFromLauncher();
</script></html>""", status_code=401 if invalid else 200,
        headers={"X-OpenChat-Instance": INSTANCE_ID, "Referrer-Policy": "same-origin",
                 "Content-Security-Policy": f"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"})


@router.get("/login", include_in_schema=False)
async def login():
    return login_page()


@router.post("/login", include_in_schema=False)
async def unlock(request: Request, code: str = Form(...)):
    if not hmac.compare_digest(code.encode(), PAIRING_CODE.encode()) and not _redeem_launch(code):
        return login_page(invalid=True)
    response = RedirectResponse("/", status_code=303)
    response.set_cookie(COOKIE, issue_session(), httponly=True, samesite="strict",
                        secure=request.url.scheme == "https", max_age=SESSION_SECONDS, path="/")
    return response


@router.head("/api/session", status_code=204, include_in_schema=False)
async def session_status():
    return None


class LocalSessionMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] not in {"http", "websocket"}:
            return await self.app(scope, receive, send)

        ws = scope["type"] == "websocket"
        headers = Headers(scope=scope)
        hosts = headers.getlist("host")
        host = hosts[0].lower() if len(hosts) == 1 else ""
        origins = headers.getlist("origin")
        scheme = "https" if scope["scheme"] in {"https", "wss"} else "http"
        origin = f"{scheme}://{host}"
        try:
            local_peer = ipaddress.ip_address((scope.get("client") or ("",))[0]).is_loopback
        except ValueError:
            local_peer = False
        needs_origin = ws or scope.get("method") not in {"GET", "HEAD", "OPTIONS"}
        forbidden = (not local_peer or not LOCAL_HOST.fullmatch(host)
                     or ((needs_origin or origins) and origins != [origin])
                     or headers.get("sec-fetch-site") == "cross-site")
        path = scope["path"]
        expiry = session_expiry(HTTPConnection(scope).cookies.get(COOKIE))
        remaining = expiry - time.time()
        if forbidden or (remaining <= 0 and path != "/login"):
            if ws:
                return await send({"type": "websocket.close", "code": 1008})
            if not forbidden and path in {"/", "/index.html"}:
                response = RedirectResponse("/login", status_code=303)
            else:
                response = JSONResponse({"detail": "Request denied" if forbidden else "Unlock OpenChat"},
                                        status_code=403 if forbidden else 401)
            response.headers["Cache-Control"] = "no-store"
            return await response(scope, receive, send)

        if ws:
            if remaining <= 0:
                return await send({"type": "websocket.close", "code": 1008})
            try:
                return await asyncio.wait_for(self.app(scope, receive, send), timeout=remaining)
            except asyncio.TimeoutError:
                return await send({"type": "websocket.close", "code": 1008})

        async def protect_response(message):
            if message["type"] == "http.response.start":
                message["headers"] = [(k,v) for k,v in message["headers"] if k != b"cache-control"]
                message["headers"].append((b"cache-control", b"no-store"))
            await send(message)

        return await self.app(scope, receive, protect_response)
