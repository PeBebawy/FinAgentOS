"""Bounded HTTP transport and endpoint policy for provider adapters.

This module is the single sanctioned egress point (ARCHITECTURE.md rule R3).
It does more than send bytes:

* the destination is fixed by configuration and compared against an explicit
  policy before every call;
* redirects are refused rather than followed, so a provider cannot move the
  conversation to another host;
* response size is capped before parsing;
* credentials are sent only in the ``Authorization`` header and are redacted
  from every error message.

No model-supplied string ever reaches this module as a URL.
"""

from __future__ import annotations

import contextlib
import socket
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol

from finagentos.agent.errors import ProviderError, ProviderErrorKind

__all__ = [
    "EndpointPolicy",
    "HttpResponse",
    "HttpTransport",
    "UrllibTransport",
    "normalise_base_url",
    "redact",
]

_MAX_REQUEST_BYTES = 4 * 1024 * 1024
#: Documented ceiling for any provider response body, successful or error.
_MAX_RESPONSE_BYTES = 2 * 1024 * 1024


class _Readable(Protocol):
    """A byte stream that supports a bounded read."""

    def read(self, size: int, /) -> bytes:
        """Read at most ``size`` bytes."""
        ...


def _bounded_read(stream: _Readable, limit: int) -> bytes:
    """Read at most ``limit`` bytes, refusing anything larger.

    The stream is read with a one-byte overflow sentinel so an oversized
    body is detected before the whole payload is allocated.  ``read(n)``
    itself allocates at most ``n`` bytes, which is the bounded sentinel.

    Raises:
        ProviderError: the body exceeds the documented ceiling.
    """
    data = stream.read(limit + 1)
    if len(data) > limit:
        raise ProviderError(
            ProviderErrorKind.BAD_RESPONSE,
            "provider response exceeds the documented 2 MiB size ceiling",
            transport_invoked=True,
            response_received=True,
        )
    return data


@dataclass(frozen=True, slots=True)
class HttpResponse:
    """A bounded HTTP response."""

    status: int
    headers: Mapping[str, str]
    body: bytes


class HttpTransport(Protocol):
    """A synchronous HTTP transport (injectable for contract tests)."""

    def request(
        self,
        url: str,
        *,
        method: str,
        headers: Mapping[str, str],
        body: bytes,
        timeout: float,
    ) -> HttpResponse:
        """Send one request and return the response.

        Raises:
            ProviderError: a timeout or transport failure.
        """
        ...


@dataclass(frozen=True, slots=True)
class EndpointPolicy:
    """The fixed destination a provider adapter may contact.

    A loopback endpoint is permitted by default.  Any other host requires the
    owner to enable external egress explicitly; the default development
    configuration therefore cannot send financial information off the
    machine.
    """

    scheme: str
    host: str
    port: int
    allow_external: bool = False

    def __post_init__(self) -> None:
        """Validate the policy's own fields."""
        if self.scheme not in {"http", "https"}:
            raise ValueError("endpoint scheme must be http or https")
        if not isinstance(self.host, str) or not self.host:
            raise ValueError("endpoint host must be a non-empty string")
        if isinstance(self.port, bool) or not isinstance(self.port, int):
            raise ValueError("endpoint port must be an integer")
        if not 1 <= self.port <= 65535:
            raise ValueError("endpoint port is out of range")
        if not self.is_loopback and not self.allow_external:
            raise ValueError(
                "a non-loopback provider endpoint requires explicit external egress configuration"
            )

    @property
    def is_loopback(self) -> bool:
        """Return whether the destination is the local machine."""
        return self.host in {"127.0.0.1", "::1", "localhost"}

    @classmethod
    def from_url(cls, url: str, *, allow_external: bool = False) -> EndpointPolicy:
        """Build a policy from a configured base URL.

        Raises:
            ValueError: the URL is malformed, carries credentials/query or
                points at a host that external-egress configuration has not
                authorised.
        """
        parts = urllib.parse.urlsplit(url)
        if parts.scheme not in {"http", "https"}:
            raise ValueError("provider URL must be http(s)")
        if not parts.hostname:
            raise ValueError("provider URL has no host")
        if parts.username or parts.password:
            raise ValueError("provider URL must not embed credentials")
        if parts.query or parts.fragment:
            raise ValueError("provider URL must not carry a query or fragment")
        default_port = 443 if parts.scheme == "https" else 80
        return cls(
            scheme=parts.scheme,
            host=parts.hostname,
            port=parts.port or default_port,
            allow_external=allow_external,
        )

    def validate(self, url: str) -> None:
        """Refuse any URL that is not exactly the configured destination.

        Raises:
            ProviderError: the URL differs from the policy.
        """
        parts = urllib.parse.urlsplit(url)
        port = parts.port or (443 if parts.scheme == "https" else 80)
        if parts.scheme != self.scheme or parts.hostname != self.host or port != self.port:
            raise ProviderError(
                ProviderErrorKind.REDIRECT,
                "the request destination is not the configured provider endpoint",
            )
        if parts.username or parts.password:
            raise ProviderError(
                ProviderErrorKind.REDIRECT, "provider URL must not carry credentials"
            )
        if not (parts.path or "/").startswith("/"):
            raise ProviderError(ProviderErrorKind.REDIRECT, "invalid provider request path")


def normalise_base_url(url: str) -> str:
    """Validate a configured base URL and remove a trailing slash."""
    EndpointPolicy.from_url(url, allow_external=True)
    return url.rstrip("/")


def redact(text: str, *secrets: str | None) -> str:
    """Replace every non-empty secret in ``text`` with a marker."""
    result = text
    for secret in secrets:
        if secret:
            result = result.replace(secret, "[redacted]")
    return result


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Refuse redirects: a redirect is a destination change, not a retry."""

    def redirect_request(  # type: ignore[override]
        self,
        req: urllib.request.Request,
        fp: object,
        code: int,
        msg: str,
        headers: Mapping[str, str],
        newurl: str,
    ) -> None:
        """Return ``None`` so urllib surfaces the 3xx as an HTTPError."""
        return None


class UrllibTransport:
    """A standard-library HTTP transport with redirects disabled."""

    def __init__(self) -> None:
        """Build one opener; it is reused for the provider's lifetime."""
        self._opener = urllib.request.build_opener(_NoRedirect)

    def request(
        self,
        url: str,
        *,
        method: str,
        headers: Mapping[str, str],
        body: bytes,
        timeout: float,
    ) -> HttpResponse:
        """Send one bounded request.

        Raises:
            ProviderError: a timeout, DNS/socket failure or oversized request.
        """
        if len(body) > _MAX_REQUEST_BYTES:
            raise ProviderError(
                ProviderErrorKind.BAD_RESPONSE, "provider request exceeds the size ceiling"
            )
        request = urllib.request.Request(url, data=body, headers=dict(headers), method=method)
        try:
            with self._opener.open(request, timeout=timeout) as response:
                return HttpResponse(
                    status=int(response.status),
                    headers={key.lower(): value for key, value in response.headers.items()},
                    body=_bounded_read(response, _MAX_RESPONSE_BYTES),
                )
        except urllib.error.HTTPError as error:
            try:
                error_body = b"" if error.fp is None else _bounded_read(error, _MAX_RESPONSE_BYTES)
            except ProviderError as oversized:
                raise ProviderError(
                    oversized.kind,
                    oversized.message,
                    status=int(error.code),
                    transport_invoked=True,
                    response_received=True,
                ) from oversized
            finally:
                with contextlib.suppress(Exception):
                    error.close()
            return HttpResponse(
                status=int(error.code),
                headers={key.lower(): value for key, value in (error.headers or {}).items()},
                body=error_body,
            )
        except TimeoutError as error:
            raise ProviderError(
                ProviderErrorKind.TIMEOUT,
                "the provider did not answer before the configured deadline",
                retryable=True,
            ) from error
        except urllib.error.URLError as error:
            if isinstance(error.reason, (TimeoutError, socket.timeout)):
                raise ProviderError(
                    ProviderErrorKind.TIMEOUT,
                    "the provider did not answer before the configured deadline",
                    retryable=True,
                ) from error
            raise ProviderError(
                ProviderErrorKind.UNAVAILABLE,
                "the configured provider endpoint is unreachable",
                retryable=True,
            ) from error
        except OSError as error:
            raise ProviderError(
                ProviderErrorKind.UNAVAILABLE,
                "the configured provider endpoint is unreachable",
                retryable=True,
            ) from error
