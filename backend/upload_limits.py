"""Bound upload requests before the multipart parser spools their bodies."""
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse
import config


class UploadBodyLimitMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] in {"GET", "HEAD", "OPTIONS"}:
            return await self.app(scope, receive, send)
        # Allow multipart headers and boundaries as well as file bytes.
        limit = config.UPLOAD_MAX_BYTES + 1024 * 1024 if scope["path"] == "/api/upload" else 8192
        headers = dict(scope.get("headers", []))
        try:
            declared = int(headers.get(b"content-length", b"0"))
            if declared < 0:
                raise ValueError
        except ValueError:
            return await JSONResponse({"detail": "Invalid content length"}, status_code=400)(scope, receive, send)
        if declared > limit:
            return await JSONResponse({"detail": "Request exceeds size limit"}, status_code=413)(scope, receive, send)
        received = 0

        async def limited_receive():
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    raise HTTPException(status_code=413, detail="Request exceeds size limit")
            return message

        return await self.app(scope, limited_receive, send)
