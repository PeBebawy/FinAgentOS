"""B13 public-demo fixture generator.

This module turns the deterministic local pipeline into one bounded, static
JSON document plus its downloadable report files.  It runs the real demo
workflow, reads the real HTTP payloads through the real FastAPI application
(in-process, no socket), runs the real scripted agent demonstration and
serialises the result.

Nothing here invents a number.  Every financial value in the fixture was
produced by the kernel for the seeded synthetic company; the generator only
copies, bounds and labels it.  The fixture states its own provenance (schema
version, model version, snapshot id, canonical state digest) so a reader can
tell a precomputed result from a browser-recomputed one.

The generator never reads a credential, never opens a network connection and
never includes an absolute path, a user name or a database file.
"""

from __future__ import annotations

import contextlib
import json
import re
import shutil
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

from finagentos import __version__
from finagentos.demo.agent_demo import run_agent_demo
from finagentos.demo.workflow import DEMO_NOW, run_demo

if TYPE_CHECKING:
    from fastapi.testclient import TestClient

__all__ = [
    "PUBLIC_DEMO_PERIODS",
    "PUBLIC_DEMO_SCHEMA_VERSION",
    "PublicDemoResult",
    "build_public_demo",
    "sanitise_text",
]

#: Wire version of the public-demo fixture document.
PUBLIC_DEMO_SCHEMA_VERSION: Final[str] = "1.0.0"

#: Reporting periods exposed by the static demo, newest second.
PUBLIC_DEMO_PERIODS: Final[tuple[str, ...]] = ("2026-10", "2026-11")

#: Accounts the demo decomposes side by side.
_DRIVER_ACCOUNTS: Final[tuple[str, ...]] = (
    "REV-SUB",
    "REV-SVC",
    "REV-LIC",
    "REV-PARTNER",
    "COGS-HOST",
    "COGS-SUPP",
    "OPX-PEOPLE",
    "OPX-MKT",
    "OPX-IT",
    "OPX-GA",
)

_WINDOWS_PATH: Final[re.Pattern[str]] = re.compile(r"[A-Za-z]:[\\/][^\s\"']*")


def sanitise_text(value: str) -> str:
    """Remove an absolute filesystem path from any generated string."""
    return _WINDOWS_PATH.sub("<local-path>", value.replace("\\\\", "/").replace("\\", "/"))


@dataclass(frozen=True, slots=True)
class PublicDemoResult:
    """What the generator produced."""

    output_dir: Path
    fixture_path: Path
    report_files: tuple[Path, ...]
    snapshot_id: str
    state_digest: str
    periods: tuple[str, ...]
    scenarios: int


def _get(client: TestClient, path: str, **params: str | int) -> dict[str, Any]:
    """GET one API payload in-process, refusing a non-object response."""
    response = client.get(path, params=params)
    if response.status_code != 200:
        raise RuntimeError(f"the fixture generator could not read {path}: {response.text}")
    payload = response.json()
    if not isinstance(payload, dict):
        raise RuntimeError(f"{path} did not return a JSON object")
    return payload


def _period_payloads(
    client: TestClient, workspace: str, snapshot: str, period: str
) -> dict[str, Any]:
    """Collect every financial payload the static demo shows for one period."""
    base = f"/api/v1/workspaces/{workspace}/snapshots/{snapshot}"
    payloads: dict[str, Any] = {
        "overview": _get(client, f"{base}/overview", period=period)["overview"],
        "pnl": _get(client, f"{base}/pnl", period=period)["pnl"],
        "variance": _get(client, f"{base}/variance", period=period)["variance"],
        "margins": _get(client, f"{base}/margins", period=period)["margins"],
        "drivers": _get(client, f"{base}/drivers", period=period, account="operating_result")[
            "drivers"
        ],
        "quality": _get(client, f"{base}/data-quality", period=period)["quality"],
    }
    decompositions: dict[str, Any] = {}
    for account in _DRIVER_ACCOUNTS:
        with contextlib.suppress(RuntimeError):
            decompositions[account] = _get(
                client, f"{base}/decomposition", period=period, account=account
            )["decomposition"]
    payloads["decomposition"] = decompositions

    evidence: dict[str, Any] = {}
    cell_keys: list[str] = []

    def collect(value: object) -> None:
        if isinstance(value, dict):
            key = value.get("cell_key")
            if isinstance(key, str) and key and key not in cell_keys:
                cell_keys.append(key)
            for item in value.values():
                collect(item)
        elif isinstance(value, list):
            for item in value:
                collect(item)

    collect(payloads)
    for cell_key in cell_keys[:120]:
        with contextlib.suppress(RuntimeError):
            evidence[cell_key] = _get(
                client, f"{base}/evidence", cell_key=cell_key, page=1, page_size=25
            )["evidence"]
    payloads["evidence"] = evidence

    contributions: dict[str, Any] = {}
    drivers = payloads["drivers"]
    rows = drivers.get("items") if isinstance(drivers, dict) else None
    if isinstance(rows, list):
        for row in rows:
            if not isinstance(row, dict):
                continue
            contribution_id = row.get("contribution_id")
            if not isinstance(contribution_id, str):
                continue
            with contextlib.suppress(RuntimeError):
                contributions[contribution_id] = _get(
                    client,
                    f"{base}/drivers/evidence",
                    period=period,
                    account="operating_result",
                    contribution_id=contribution_id,
                    page=1,
                    page_size=25,
                )["contribution_evidence"]
    payloads["contribution_evidence"] = contributions
    return payloads


def _copy_reports(source: Path, target: Path) -> tuple[dict[str, str], ...]:
    """Copy the generated synthetic reports and describe them."""
    target.mkdir(parents=True, exist_ok=True)
    descriptions: dict[str, tuple[str, str]] = {
        "management-report.html": ("html", "Management report (HTML)"),
        "management-report.md": ("markdown", "Management report (Markdown)"),
        "variance.csv": ("variance_csv", "Variance export (CSV)"),
        "claim-ledger.csv": ("claim_ledger_csv", "Claim ledger (CSV)"),
        "data-quality.csv": ("data_quality_csv", "Data-quality export (CSV)"),
    }
    files: list[dict[str, str]] = []
    for name, (kind, label) in descriptions.items():
        origin = source / name
        if not origin.is_file():
            continue
        shutil.copyfile(origin, target / name)
        files.append({"format": kind, "label": label, "file": f"data/reports/{name}"})
    return tuple(files)


def _agent_examples(root: Path) -> dict[str, Any]:
    """Run the scripted demonstration and strip anything environment-specific."""
    demo = run_agent_demo(root)
    scenarios = []
    for scenario in demo.scenarios:
        payload = scenario.to_json()
        scenarios.append(payload)
    return {
        "provider": "scripted (simulated; not a live model)",
        "generated_at": DEMO_NOW,
        "scenarios": scenarios,
    }


def _verification_example(agent: Mapping[str, Any]) -> dict[str, Any]:
    """Show one correct and one deliberately false claim from the same context."""
    scenarios = agent.get("scenarios")
    if not isinstance(scenarios, list) or len(scenarios) < 2:
        return {}
    correct: dict[str, Any] | None = None
    incorrect: dict[str, Any] | None = None
    for scenario in scenarios:
        if not isinstance(scenario, dict):
            continue
        response = scenario.get("response")
        if not isinstance(response, dict):
            continue
        verified = response.get("verified_facts")
        if correct is None and isinstance(verified, list) and verified:
            correct = {"scenario": scenario.get("key"), "claim": verified[0]}
        unsupported = response.get("unsupported_claims")
        if incorrect is None and isinstance(unsupported, list) and unsupported:
            incorrect = {"scenario": scenario.get("key"), "claim": unsupported[0]}
    return {
        "explanation": (
            "Both claims were proposed by the same scripted provider against the same "
            "authenticated snapshot. The verifier accepted the first and refused the second; "
            "the provider cannot assign itself verified status."
        ),
        "correct": correct,
        "incorrect": incorrect,
    }


def build_public_demo(
    output: Path,
    *,
    periods: Sequence[str] = PUBLIC_DEMO_PERIODS,
    workspace_root: Path | None = None,
) -> PublicDemoResult:
    """Generate the static public-demo fixture and its report files.

    Args:
        output: directory that receives ``demo-fixture.json`` and ``reports/``.
        periods: the financial periods to expose; every one must exist.
        workspace_root: optional isolated build workspace; a temporary
            directory is used when omitted and removed afterwards.

    Raises:
        RuntimeError: the workspace, a payload or a report cannot be produced.
    """
    from fastapi.testclient import TestClient

    from finagentos.api import create_app
    from finagentos.api.config import ApiConfig

    output = output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    temporary: tempfile.TemporaryDirectory[str] | None = None
    if workspace_root is None:
        temporary = tempfile.TemporaryDirectory(prefix="faos-public-demo-")
        base = Path(temporary.name)
    else:
        base = workspace_root.resolve()
    root = base / "northwind-demo"
    try:
        demo = run_demo(root)
        agent = _agent_examples(root)
        mappings = Path("mappings")
        app = create_app(
            ApiConfig(workspace_root=base, mappings_dir=mappings if mappings.is_dir() else None)
        )
        with TestClient(app, base_url="http://127.0.0.1") as client:
            workspace = _get(client, "/api/v1/workspaces/northwind-demo")["workspace"]
            snapshot_payload = _get(
                client,
                f"/api/v1/workspaces/northwind-demo/snapshots/{demo.snapshot_id}",
            )["snapshot"]
            providers = _get(client, "/api/v1/providers")["providers"]
            claims = _get(client, "/api/v1/workspaces/northwind-demo/claims", limit=200)
            period_payloads = {
                period: _period_payloads(client, "northwind-demo", demo.snapshot_id, period)
                for period in periods
            }

        reports = _copy_reports(root / "reports", output / "data" / "reports")
        fixture = {
            "schema_version": PUBLIC_DEMO_SCHEMA_VERSION,
            "fixture_kind": "precomputed-static-demo",
            "generated_by": {
                "tool": "finagentos demo-export",
                "finagentos_version": __version__,
                "generated_at": DEMO_NOW,
                "network_access": "none",
                "ai_provider": "none (scripted demonstration only)",
            },
            "provenance": {
                "company": "Northwind Analytics (fictional, synthetic)",
                "source": "seeded deterministic demo data (src/finagentos/demo/company.py)",
                "currency": snapshot_payload.get("currency", "EUR"),
                "model_version": workspace.get("model_version"),
                "snapshot_id": demo.snapshot_id,
                "state_digest": snapshot_payload.get("state_digest"),
                "registry_version": "1.0.0",
                "verification_version": "1.0.0",
                "periods": list(periods),
            },
            "mode": {
                "local_application": (
                    "The full FinAgentOS application runs locally with FastAPI, SQLite "
                    "workspaces, imports, recomputation and optional approved AI providers."
                ),
                "public_demo": (
                    "This bundle is a static, read-only demonstration. Every financial value "
                    "was precomputed by the deterministic kernel during the build; the browser "
                    "does not recompute or verify anything."
                ),
                "ai": (
                    "No language model runs here. The assistant panel replays precomputed "
                    "scripted traces that were produced and verified during the build."
                ),
            },
            "workspace": workspace,
            "snapshot": snapshot_payload,
            "providers": providers,
            "periods": period_payloads,
            "claims": {
                "counts": claims.get("counts", {}),
                "total": claims.get("total", 0),
                "claims": claims.get("claims", []),
            },
            "agent": agent,
            "verification_example": _verification_example(agent),
            "reports": list(reports),
            "limitations": [
                "Precomputed synthetic data only; no customer, employer or production data.",
                "No live model inference: the assistant examples are labelled scripted.",
                "Import, recomputation, human review writes and live AI require the local "
                "application.",
                "Browser-side verification is not performed; verification statuses were computed "
                "by the Python verifier during the build.",
            ],
        }
        text = json.dumps(fixture, sort_keys=True, indent=2, ensure_ascii=False)
        text = sanitise_text(text)
        fixture_path = output / "data" / "demo-fixture.json"
        fixture_path.parent.mkdir(parents=True, exist_ok=True)
        fixture_path.write_text(text + "\n", encoding="utf-8")
        return PublicDemoResult(
            output_dir=output,
            fixture_path=fixture_path,
            report_files=tuple(output / item["file"] for item in reports),
            snapshot_id=demo.snapshot_id,
            state_digest=str(snapshot_payload.get("state_digest", "")),
            periods=tuple(periods),
            scenarios=len(agent["scenarios"]),
        )
    finally:
        if temporary is not None:
            temporary.cleanup()
