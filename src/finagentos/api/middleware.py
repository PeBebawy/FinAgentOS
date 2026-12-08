"""Bounded request processing for the local API.

The previous boundary trusted the declared ``Content-Length``.  A client can
omit it, understate it or stream a chunked body, so this module enforces the
size of the bytes the server *actually receives*:

* the declared length is still rejected early (it is the cheap path);
* a non-multipart body is read in bounded chunks and rejected the moment it
  crosses the JSON limit, before any parser sees it — memory stays bounded by
  ``limit + one chunk``;
* a multipart body is streamed to Starlette's parser through a counting
  wrapper that raises ``E_PAYLOAD_TOO_LARGE`` as soon as the upload limit is
  crossed, so a large upload is never fully buffered first.

The same middleware keeps the established local boundary: loopback ``Host``,
``Origin`` validation and the per-process token for unsafe methods.
"""

from __future__ import annotations

from typing import Any, cast

from finagentos.api.config import ApiConfig
from finagentos.api.errors import ApiError, PayloadTooLargeError, error_payload
from finagentos.api.security import check_csrf

__all__ = ["LocalRequestBoundary"]

_SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Cache-Control": "no-store",
}


class LocalRequestBoundary:
    """Raw ASGI middleware enforcing the local security and size contract."""

    def __init__(self, app: Any, *, config: ApiConfig) -> None:
        """Bind the middleware to one configuration."""
        self.app = app
        self.config = config

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        """Validate the request, bound its body, then hand off to the app."""
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = {
            key.decode("latin-1").lower(): value.decode("latin-1")
            for key, value in scope.get("headers", ())
        }
        host = headers.get("host", "")
        if not self.config.is_allowed_host(host):
            await self._reject(
                send,
                ApiError(
                    code="E_HOST_NOT_ALLOWED",
                    message="the Host header is not an authorised loopback host",
                    status_code=403,
                ),
            )
            return

        try:
            check_csrf(
                self.config,
                method=scope.get("method", "GET"),
                origin=headers.get("origin"),
                host=host,
                token=headers.get("x-finagentos-token"),
            )
        except ApiError as error:
            await self._reject(send, error)
            return

        content_type = headers.get("content-type", "")
        is_multipart = content_type.startswith("multipart/form-data")
        limit = self.config.max_upload_bytes if is_multipart else self.config.max_json_bytes

        declared = headers.get("content-length")
        if declared is not None:
            if not declared.isdigit():
                await self._reject(
                    send,
                    ApiError(
                        code="E_INVALID_CONTENT_LENGTH",
                        message="the Content-Length header is malformed",
                        status_code=400,
                    ),
                )
                return
            if int(declared) > limit:
                await self._reject(send, self._too_large(limit))
                return

        async def tracked_send(message: dict[str, Any]) -> None:
            if message["type"] == "http.response.start":
                response_headers = list(message.get("headers", []))
                present = {key.decode("latin-1").lower() for key, _ in response_headers}
                for name, value in _SECURITY_HEADERS.items():
                    if name.lower() not in present:
                        response_headers.append((name.encode("latin-1"), value.encode("latin-1")))
                has_csp = any(
                    key.decode("latin-1").lower() == "content-security-policy"
                    for key, _ in response_headers
                )
                if scope.get("path", "").startswith("/api/") and not has_csp:
                    response_headers.append((b"content-security-policy", b"default-src 'none'"))
                message = {**message, "headers": response_headers}
            await send(message)

        if is_multipart:
            await self.app(scope, self._counting_receive(receive, limit), tracked_send)
            return

        buffered = await self._read_bounded(receive, limit)
        if buffered is None:
            await self._reject(send, self._too_large(limit))
            return
        await self.app(scope, self._replay(buffered, receive), tracked_send)

    async def _read_bounded(self, receive: Any, limit: int) -> list[dict[str, Any]] | None:
        """Read a body in chunks until it ends or crosses the limit."""
        messages: list[dict[str, Any]] = []
        size = 0
        while True:
            message = await receive()
            if message["type"] != "http.request":
                messages.append(message)
                return messages
            size += len(message.get("body") or b"")
            if size > limit:
                return None
            messages.append(message)
            if not message.get("more_body", False):
                return messages

    def _counting_receive(self, receive: Any, limit: int) -> Any:
        """Stream a multipart body, refusing it the moment it is too large."""
        received = 0

        async def counting() -> dict[str, Any]:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body") or b"")
                if received > limit:
                    raise self._too_large(limit)
            return cast(dict[str, Any], message)

        return counting

    def _replay(self, messages: list[dict[str, Any]], receive: Any) -> Any:
        """Replay an already-read body, then delegate disconnect handling."""
        index = 0

        async def replay() -> dict[str, Any]:
            nonlocal index
            if index < len(messages):
                message = messages[index]
                index += 1
                return message
            return cast(dict[str, Any], await receive())

        return replay

    def _too_large(self, limit: int) -> PayloadTooLargeError:
        """Return the documented payload-limit failure."""
        return PayloadTooLargeError(f"the request exceeds the {limit}-byte local limit")

    async def _reject(self, send: Any, error: ApiError) -> None:
        """Send a stable error envelope without invoking the application."""
        import json

        body = json.dumps(error_payload(error)).encode("utf-8")
        await send(
            {
                "type": "http.response.start",
                "status": error.status_code,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode("ascii")),
                    *_SECURITY_HEADERS_BYTES,
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})


_SECURITY_HEADERS_BYTES = tuple(
    (name.lower().encode("latin-1"), value.encode("latin-1"))
    for name, value in _SECURITY_HEADERS.items()
)
