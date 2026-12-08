"""B11.4: actual received-body size enforcement (not just Content-Length).

The old boundary only inspected the declared ``Content-Length``. These tests
exercise the bounded request processor with the real ASGI transport:

* a normal JSON request is accepted;
* an oversized declared body is refused before parsing;
* an oversized chunked body with no ``Content-Length`` is refused;
* an understated ``Content-Length`` cannot smuggle an oversized body through;
* a fragmented body is counted across chunks;
* an oversized body fails before JSON parsing (413, not 422);
* multipart uploads keep working within their separate limit.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from finagentos.api import create_app
from finagentos.api.config import ApiConfig

JSON_LIMIT = 4096
UPLOAD_LIMIT = 4096
MAPPINGS = Path(__file__).resolve().parents[3] / "mappings"


@pytest.fixture()
def limited_api(tmp_path: Path) -> Iterator[dict[str, Any]]:
    """Create an app with small, explicit limits."""
    cfg = ApiConfig(
        workspace_root=tmp_path / "root",
        mappings_dir=MAPPINGS,
        max_json_bytes=JSON_LIMIT,
        max_upload_bytes=UPLOAD_LIMIT,
    )
    app = create_app(cfg)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        token = client.get("/api/v1/session").json()["token"]
        yield {
            "client": client,
            "headers": {"X-FinAgentOS-Token": token},
            "root": tmp_path / "root",
        }


def _payload(size: int, *, valid: bool = True) -> bytes:
    """Return a JSON body of exactly `size` bytes (or deliberately invalid)."""
    if not valid:
        return b"{" + b"x" * (size - 1)
    prefix = b'{"workspace_id": "demo", "pad": "'
    suffix = b'"}'
    padding = b"x" * max(0, size - len(prefix) - len(suffix))
    body = prefix + padding + suffix
    assert len(body) == size
    return body


def test_normal_json_request_is_accepted(limited_api: dict[str, Any]) -> None:
    client: TestClient = limited_api["client"]
    response = client.post(
        "/api/v1/workspaces/demo",
        json={"workspace_id": "demo"},
        headers=limited_api["headers"],
    )
    assert response.status_code == 201, response.text


def test_oversized_declared_body_is_refused_early(limited_api: dict[str, Any]) -> None:
    client: TestClient = limited_api["client"]
    response = client.post(
        "/api/v1/workspaces/demo",
        content=_payload(JSON_LIMIT + 500),
        headers={**limited_api["headers"], "Content-Type": "application/json"},
    )
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "E_PAYLOAD_TOO_LARGE"


def test_oversized_chunked_body_without_content_length_is_refused(
    limited_api: dict[str, Any],
) -> None:
    client: TestClient = limited_api["client"]
    body = _payload(JSON_LIMIT + 500)

    def chunks() -> Iterator[bytes]:
        for start in range(0, len(body), 512):
            yield body[start : start + 512]

    response = client.post(
        "/api/v1/workspaces/demo",
        content=chunks(),
        headers={**limited_api["headers"], "Content-Type": "application/json"},
    )
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "E_PAYLOAD_TOO_LARGE"


def test_understated_content_length_is_refused_at_the_boundary(
    limited_api: dict[str, Any],
) -> None:
    client: TestClient = limited_api["client"]
    body = _payload(JSON_LIMIT + 500)
    response = client.post(
        "/api/v1/workspaces/x",
        content=body,
        headers={
            **limited_api["headers"],
            "Content-Type": "application/json",
            "Content-Length": "32",
        },
    )
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "E_PAYLOAD_TOO_LARGE"


def test_fragmented_body_is_counted_across_chunks(limited_api: dict[str, Any]) -> None:
    """No single chunk exceeds the limit, but the sum does."""
    client: TestClient = limited_api["client"]
    body = _payload(JSON_LIMIT + 1)

    def tiny_chunks() -> Iterator[bytes]:
        for start in range(0, len(body), 100):
            yield body[start : start + 100]

    response = client.post(
        "/api/v1/workspaces/demo",
        content=tiny_chunks(),
        headers={**limited_api["headers"], "Content-Type": "application/json"},
    )
    assert response.status_code == 413


def test_oversized_body_is_refused_before_json_parsing(limited_api: dict[str, Any]) -> None:
    """Invalid JSON over the limit must be 413, proving no parser ran."""
    client: TestClient = limited_api["client"]
    response = client.post(
        "/api/v1/workspaces/demo",
        content=_payload(JSON_LIMIT + 500, valid=False),
        headers={**limited_api["headers"], "Content-Type": "application/json"},
    )
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "E_PAYLOAD_TOO_LARGE"


def test_invalid_json_within_the_limit_still_reaches_validation(
    limited_api: dict[str, Any],
) -> None:
    """Positive control: the limit is not simply rejecting every body."""
    client: TestClient = limited_api["client"]
    response = client.post(
        "/api/v1/workspaces/demo",
        content=b'{"workspace_id": ',
        headers={**limited_api["headers"], "Content-Type": "application/json"},
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "E_VALIDATION"


def test_multipart_upload_within_its_own_limit_still_works(limited_api: dict[str, Any]) -> None:
    client: TestClient = limited_api["client"]
    created = client.post(
        "/api/v1/workspaces/demo",
        json={"workspace_id": "uploads"},
        headers=limited_api["headers"],
    )
    assert created.status_code == 201, created.text
    csv = b"account_id,period,currency,amount,row_id\nREV-001,2026-01,EUR,100.00,r1\n"
    response = client.post(
        "/api/v1/workspaces/uploads/imports",
        files={"file": ("actual.csv", csv, "text/csv")},
        data={"kind": "actual", "format": "generic"},
        headers=limited_api["headers"],
    )
    assert response.status_code not in (413, 415), response.text


def test_oversized_multipart_is_refused(limited_api: dict[str, Any]) -> None:
    client: TestClient = limited_api["client"]
    client.post(
        "/api/v1/workspaces/demo",
        json={"workspace_id": "uploads2"},
        headers=limited_api["headers"],
    )
    big = b"account_id,period,currency,amount,row_id\n" + b"REV-001,2026-01,EUR,100.00,r1\n" * 2000
    response = client.post(
        "/api/v1/workspaces/uploads2/imports",
        files={"file": ("actual.csv", big, "text/csv")},
        data={"kind": "actual", "format": "generic"},
        headers=limited_api["headers"],
    )
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "E_PAYLOAD_TOO_LARGE"
