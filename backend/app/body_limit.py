"""Bound the ASGI stream before multipart parsing, including chunked requests."""

from starlette.responses import JSONResponse

from app.config import get_settings


class BodyLimit:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        limit = (
            get_settings().ofc_max_upload_bytes + 64 * 1024
            if scope["path"] == "/api/files"
            else 1024 * 1024
        )
        # Pre-read a bounded body so the parser never sees an unbounded upload.
        chunks = []
        size = 0
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            size += len(message.get("body", b""))
            if size > limit:
                return await JSONResponse({"detail": "Request byte limit exceeded"}, 413)(
                    scope, receive, send
                )
            chunks.append(message.get("body", b""))
            if not message.get("more_body", False):
                break
        delivered = False

        async def bounded_receive():
            nonlocal delivered
            if delivered:
                return await receive()
            delivered = True
            return {"type": "http.request", "body": b"".join(chunks), "more_body": False}

        return await self.app(scope, bounded_receive, send)
