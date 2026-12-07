"""The synthetic verification scenarios of the demo (B8, Phase 5.3).

Each scenario is a typed claim payload with an independently specified
expected outcome.  The demo workflow verifies every claim against the
persisted snapshot and asserts the observed verdict equals the expectation;
a mismatch fails the demo rather than being reported as success.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

__all__ = ["ANNOTATED_CLAIM_ID", "DEMO_CLAIMS", "DemoClaim"]

PERIOD: Final[str] = "2026-11"
SUB_VARIANCE_CELL: Final[str] = f"{PERIOD}:leaf:REV-SUB:variance"
SUB_VARIANCE_METRIC: Final[str] = f"pnl:leaf:REV-SUB:{PERIOD}"
PARTNER_PCT_CELL: Final[str] = f"{PERIOD}:leaf:REV-PARTNER:pct"
PARTNER_PCT_METRIC: Final[str] = f"pnl:leaf:REV-PARTNER:{PERIOD}:pct"


@dataclass(frozen=True, slots=True)
class DemoClaim:
    """One demo claim with its independently specified expected verdict."""

    payload: dict[str, object]
    expected_status: str
    expected_reason: str | None


def _fact(
    claim_id: str,
    text: str,
    value: str,
    *,
    period: str = PERIOD,
    currency: str = "EUR",
    metric: str = SUB_VARIANCE_METRIC,
    account: str = "REV-SUB",
    unit_kind: str = "currency",
    cell_ids: tuple[str, ...] = (SUB_VARIANCE_CELL,),
    direction: str = "favourable",
) -> dict[str, object]:
    return {
        "claim_id": claim_id,
        "claim_type": "fact",
        "text": text,
        "value": value,
        "metric_identity": metric,
        "account": account,
        "period": period,
        "currency": currency,
        "unit": {"kind": unit_kind, "scale": 0},
        "comparison_basis": "budget_vs_actual",
        "direction": direction,
        "evidence": {"cell_ids": list(cell_ids), "row_ids": []},
    }


DEMO_CLAIMS: Final[tuple[DemoClaim, ...]] = (
    DemoClaim(
        _fact(
            "demo-correct",
            "Subscription revenue variance was EUR 4,100.00 favourable.",
            "4100.00",
        ),
        "verified",
        None,
    ),
    DemoClaim(
        _fact(
            "demo-wrong-number",
            "Subscription revenue variance was EUR 4,000.00 favourable.",
            "4000.00",
        ),
        "unsupported",
        "value_mismatch",
    ),
    DemoClaim(
        _fact(
            "demo-wrong-period",
            "Subscription revenue variance was EUR 4,100.00 favourable.",
            "4100.00",
            period="2026-10",
        ),
        "unsupported",
        "period_mismatch",
    ),
    DemoClaim(
        _fact(
            "demo-wrong-currency",
            "Subscription revenue variance was USD 4,100.00 favourable.",
            "4100.00",
            currency="USD",
        ),
        "unsupported",
        "currency_mismatch",
    ),
    DemoClaim(
        _fact(
            "demo-unrelated-evidence",
            "Subscription revenue variance was EUR 4,100.00 favourable.",
            "4100.00",
            cell_ids=(SUB_VARIANCE_CELL, f"{PERIOD}:leaf:OPX-PEOPLE:variance"),
        ),
        "unsupported",
        "metric_mismatch",
    ),
    DemoClaim(
        _fact(
            "demo-extra-prose-amount",
            "Subscription revenue variance was EUR 4,100.00, funded by EUR 99,999.00 of savings.",
            "4100.00",
        ),
        "unsupported",
        "uncited_number",
    ),
    DemoClaim(
        {
            "claim_id": "demo-causal-hypothesis",
            "claim_type": "hypothesis",
            "text": "Revenue beat budget because the partner campaign worked.",
            "value": "4100.00",
            "metric_identity": SUB_VARIANCE_METRIC,
            "account": "REV-SUB",
            "period": PERIOD,
            "currency": "EUR",
            "unit": {"kind": "currency", "scale": 0},
            "comparison_basis": "budget_vs_actual",
            "direction": "favourable",
            "evidence": {"cell_ids": [SUB_VARIANCE_CELL], "row_ids": []},
        },
        "unverifiable",
        "not_machine_verifiable",
    ),
    DemoClaim(
        _fact(
            "demo-insufficient-evidence",
            "Revenue performance improved.",
            "4100.00",
            cell_ids=(),
        ),
        "unverifiable",
        "not_machine_verifiable",
    ),
    DemoClaim(
        _fact(
            "demo-human-annotation",
            "Subscription revenue variance was EUR 4,100.01 favourable.",
            "4100.01",
        ),
        "unsupported",
        "value_mismatch",
    ),
    DemoClaim(
        _fact(
            "demo-zero-budget",
            "Partner revenue variance was 0 percent.",
            "0",
            metric=PARTNER_PCT_METRIC,
            account="REV-PARTNER",
            unit_kind="percent",
            cell_ids=(PARTNER_PCT_CELL,),
        ),
        "unverifiable",
        "not_machine_verifiable",
    ),
)

ANNOTATED_CLAIM_ID: Final[str] = "demo-human-annotation"
ANNOTATION_REASON: Final[str] = (
    "Reviewed: the one-cent difference is a source-system rounding artefact; not machine-verified."
)
