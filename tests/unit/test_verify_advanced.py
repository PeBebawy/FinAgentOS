"""Independent verification of authenticated advanced window claims.

The fixture is a complete twelve-month year: actual revenue grows by 1,000.00
minor units per month from 101,000.00, budget is 100,000.00 every month.

    YTD actual   = 11,770.00 EUR
    YTD budget   = 11,000.00 EUR
    YTD variance =    770.00 EUR

Every value below is checked against the kernel, not against a formula
repeated in the test.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from finagentos.domain.accounts import Account, AccountType
from finagentos.domain.currency import Currency
from finagentos.kernel import Dataset, KernelRow, build_snapshot
from finagentos.kernel.snapshot import Snapshot
from finagentos.verify.advanced import (
    UnsupportedWindowError,
    advanced_cells,
    advanced_fact_pack,
    recompute_metric_window,
    window_summary_payload,
)
from finagentos.verify.claims import (
    ClaimType,
    ComparisonBasis,
    ComparisonIdentity,
    Direction,
    Evidence,
    FinancialClaim,
    Unit,
)
from finagentos.verify.verifier import verify_claim_authenticated

EUR = Currency.of("EUR")
ACCOUNTS = (Account("REV-001", "Revenue", AccountType.REVENUE, ordinal=10),)


def _rows(
    prefix: str, batch: str, sha: str, amount_minor: int, scale: int = 0
) -> tuple[KernelRow, ...]:
    """Return twelve monthly rows for one dataset."""
    return tuple(
        KernelRow(
            "REV-001",
            f"2026-{month:02d}",
            "EUR",
            amount_minor + scale * month,
            f"{prefix}-{month}",
            batch,
            sha,
        )
        for month in range(1, 13)
    )


def snapshot(*, drop_month: int | None = None) -> Snapshot:
    """Build the complete-year fixture, optionally with one missing actual."""
    actual = tuple(
        row
        for row in _rows("a", "batch-a", "sha-a", 101_000, scale=1_000)
        if drop_month is None or row.period_id != f"2026-{drop_month:02d}"
    )
    return build_snapshot(
        accounts=ACCOUNTS,
        currency=EUR,
        datasets=(
            Dataset("actual", "actual", actual),
            Dataset("budget", "budget", _rows("b", "batch-b", "sha-b", 100_000)),
        ),
        model_version="0.6.0",
    )


def _cell(pack, suffix: str):
    """Return the one cell whose key ends with ``suffix``."""
    return next(cell for cell in pack.cells if cell.cell_key.endswith(suffix))


def _claim(cell, *, value: Decimal | None = None, text: str = "Year to date.") -> FinancialClaim:
    """Build a fact claim exactly matching one cell's identity."""
    assert cell.value is not None
    return FinancialClaim(
        claim_id="claim-1",
        claim_type=ClaimType.FACT,
        text=text,
        value=cell.value if value is None else value,
        identity=ComparisonIdentity(
            metric_identity=cell.metric_identity,
            account_id=cell.account_id,
            period=cell.period,
            currency=cell.currency,
            unit=cell.unit,
            comparison_basis=cell.comparison_basis,
            direction=cell.direction,
        ),
        evidence=Evidence(cell_ids=(cell.cell_key,), row_ids=cell.evidence_row_ids),
    )


def test_advanced_pack_is_authenticated_and_window_identified() -> None:
    pack = advanced_fact_pack(snapshot(), period="2026-11", snapshot_id="S1")
    assert pack.is_authenticated
    assert pack.has_bound_evidence
    ytd = _cell(pack, "ytd:revenue:2026-01..2026-11:actual_vs_budget:actual")
    assert ytd.value == Decimal("11770.00")
    assert ytd.period == "2026-01..2026-11"
    # A monthly cell has a different identity by construction.
    assert all(cell.metric_identity != "pnl:revenue:2026-11" for cell in pack.cells)


def test_correct_window_claim_is_verified() -> None:
    pack = advanced_fact_pack(snapshot(), period="2026-11", snapshot_id="S1")
    cell = _cell(pack, "ytd:operating_result:2026-01..2026-11:actual_vs_budget:variance")
    verdict = verify_claim_authenticated(_claim(cell), pack, registry_version="1.0.0")
    assert verdict.status.value == "verified"


def test_wrong_amount_is_unsupported() -> None:
    pack = advanced_fact_pack(snapshot(), period="2026-11", snapshot_id="S1")
    cell = _cell(pack, "ytd:revenue:2026-01..2026-11:actual_vs_budget:actual")
    verdict = verify_claim_authenticated(
        _claim(cell, value=Decimal("1000.00")), pack, registry_version="1.0.0"
    )
    assert verdict.status.value == "unsupported"
    assert verdict.reason is not None
    assert verdict.reason.value == "value_mismatch"


def test_wrong_account_currency_and_unit_are_unsupported() -> None:
    pack = advanced_fact_pack(snapshot(), period="2026-11", snapshot_id="S1")
    cell = _cell(pack, "ytd:operating_result:2026-01..2026-11:actual_vs_budget:actual")
    base = _claim(cell)
    for identity in (
        ComparisonIdentity(
            metric_identity=base.identity.metric_identity,
            account_id="REV-ONE",
            period=base.identity.period,
            currency=base.identity.currency,
            unit=base.identity.unit,
            comparison_basis=base.identity.comparison_basis,
            direction=base.identity.direction,
        ),
        ComparisonIdentity(
            metric_identity=base.identity.metric_identity,
            account_id=base.identity.account_id,
            period=base.identity.period,
            currency="USD",
            unit=base.identity.unit,
            comparison_basis=base.identity.comparison_basis,
            direction=base.identity.direction,
        ),
        ComparisonIdentity(
            metric_identity=base.identity.metric_identity,
            account_id=base.identity.account_id,
            period=base.identity.period,
            currency=base.identity.currency,
            unit=Unit(base.identity.unit.kind, 3),
            comparison_basis=base.identity.comparison_basis,
            direction=base.identity.direction,
        ),
    ):
        claim = FinancialClaim(
            claim_id="claim-1",
            claim_type=ClaimType.FACT,
            text="Year to date.",
            value=base.value,
            identity=identity,
            evidence=base.evidence,
        )
        verdict = verify_claim_authenticated(claim, pack, registry_version="1.0.0")
        assert verdict.status.value == "unsupported"


def test_monthly_value_presented_as_year_to_date_is_unsupported() -> None:
    pack = advanced_fact_pack(snapshot(), period="2026-11", snapshot_id="S1")
    ytd = _cell(pack, "ytd:revenue:2026-01..2026-11:actual_vs_budget:actual")
    assert ytd.value is not None
    identity = ComparisonIdentity(
        metric_identity="pnl:revenue:2026-11",
        account_id=None,
        period="2026-11",
        currency=ytd.currency,
        unit=ytd.unit,
        comparison_basis=ComparisonBasis.NONE,
        direction=Direction.NA,
    )
    claim = FinancialClaim(
        claim_id="claim-1",
        claim_type=ClaimType.FACT,
        text="Year to date.",
        value=ytd.value,
        identity=identity,
        evidence=Evidence(cell_ids=(ytd.cell_key,), row_ids=ytd.evidence_row_ids),
    )
    verdict = verify_claim_authenticated(claim, pack, registry_version="1.0.0")
    assert verdict.status.value == "unsupported"
    assert verdict.reason is not None
    assert verdict.reason.value == "metric_mismatch"


def test_qtd_identity_cannot_verify_a_rolling_window() -> None:
    pack = advanced_fact_pack(snapshot(), period="2026-11", snapshot_id="S1")
    qtd = _cell(pack, "qtd:revenue:2026-10..2026-11:actual_vs_budget:actual")
    assert qtd.value is not None
    identity = ComparisonIdentity(
        metric_identity=(
            "aggregate:pnl:rolling_3:revenue:2026-09..2026-11:actual_vs_budget:actual"
        ),
        account_id=qtd.account_id,
        period="2026-09..2026-11",
        currency=qtd.currency,
        unit=qtd.unit,
        comparison_basis=qtd.comparison_basis,
        direction=qtd.direction,
    )
    claim = FinancialClaim(
        claim_id="claim-1",
        claim_type=ClaimType.FACT,
        text="Quarter to date.",
        value=qtd.value,
        identity=identity,
        evidence=Evidence(cell_ids=(qtd.cell_key,), row_ids=qtd.evidence_row_ids),
    )
    verdict = verify_claim_authenticated(claim, pack, registry_version="1.0.0")
    assert verdict.status.value == "unsupported"
    assert {reason.value for reason in verdict.reasons} >= {"metric_mismatch", "period_mismatch"}


def test_wrong_comparison_basis_is_unsupported() -> None:
    pack = advanced_fact_pack(snapshot(), period="2026-11", snapshot_id="S1")
    cell = _cell(pack, "ytd:revenue:2026-01..2026-11:actual_vs_budget:variance")
    assert cell.value is not None
    identity = ComparisonIdentity(
        metric_identity=cell.metric_identity,
        account_id=cell.account_id,
        period=cell.period,
        currency=cell.currency,
        unit=cell.unit,
        comparison_basis=ComparisonBasis.PRIOR_VS_ACTUAL,
        direction=cell.direction,
    )
    claim = FinancialClaim(
        claim_id="claim-1",
        claim_type=ClaimType.FACT,
        text="Year to date.",
        value=cell.value,
        identity=identity,
        evidence=Evidence(cell_ids=(cell.cell_key,), row_ids=cell.evidence_row_ids),
    )
    verdict = verify_claim_authenticated(claim, pack, registry_version="1.0.0")
    assert verdict.status.value == "unsupported"
    assert verdict.reason is not None
    assert verdict.reason.value == "basis_mismatch"


def test_fabricated_source_row_is_unsupported() -> None:
    pack = advanced_fact_pack(snapshot(), period="2026-11", snapshot_id="S1")
    cell = _cell(pack, "ytd:revenue:2026-01..2026-11:actual_vs_budget:actual")
    assert cell.value is not None
    claim = FinancialClaim(
        claim_id="claim-1",
        claim_type=ClaimType.FACT,
        text="Year to date.",
        value=cell.value,
        identity=cell.identity,
        evidence=Evidence(cell_ids=(cell.cell_key,), row_ids=("fabricated-row",)),
    )
    verdict = verify_claim_authenticated(claim, pack, registry_version="1.0.0")
    assert verdict.status.value == "unsupported"
    assert verdict.reason is not None
    assert verdict.reason.value == "unknown_row_id"


def test_partial_window_publishes_no_value_and_is_unverifiable() -> None:
    pack = advanced_fact_pack(snapshot(drop_month=5), period="2026-11", snapshot_id="S1")
    cell = _cell(pack, "ytd:revenue:2026-01..2026-11:actual_vs_budget:actual")
    assert cell.value is None
    assert cell.value_reason is not None
    claim = FinancialClaim(
        claim_id="claim-1",
        claim_type=ClaimType.FACT,
        text="Year to date.",
        value=Decimal("1000"),
        identity=cell.identity,
        evidence=Evidence(cell_ids=(cell.cell_key,)),
    )
    verdict = verify_claim_authenticated(claim, pack, registry_version="1.0.0")
    assert verdict.status.value == "unverifiable"


def test_advanced_cells_are_deterministic() -> None:
    first = advanced_cells(snapshot(), period="2026-11", snapshot_id="S1")
    second = advanced_cells(snapshot(), period="2026-11", snapshot_id="S1")
    assert [cell.cell_key for cell in first] == [cell.cell_key for cell in second]
    assert [cell.value for cell in first] == [cell.value for cell in second]


def test_window_summary_requires_authenticated_cells() -> None:
    from finagentos.domain.windows import WindowType

    snap = snapshot()
    pack = advanced_fact_pack(snap, period="2026-11", snapshot_id="S1")
    payload = window_summary_payload(
        snap, period="2026-11", metric="revenue", window="ytd", fact_pack=pack
    )
    assert payload["complete"] is True
    assert payload["actual"] == "11770"
    assert payload["variance"] == "770"
    assert str(payload["metric_identity"]).startswith("aggregate:pnl:ytd:revenue:2026-01..2026-11")
    cell_keys = payload["cell_keys"]
    assert isinstance(cell_keys, dict)
    assert str(cell_keys["actual"]).endswith(":actual")

    # A pack that only exposes QTD cannot answer a YTD question: no value leaks.
    narrow = advanced_fact_pack(
        snap, period="2026-11", snapshot_id="S1", window_types=(WindowType.QTD,)
    )
    with pytest.raises(UnsupportedWindowError):
        window_summary_payload(
            snap, period="2026-11", metric="revenue", window="ytd", fact_pack=narrow
        )


def test_partial_window_summary_reports_missing_periods() -> None:
    snap = snapshot(drop_month=5)
    pack = advanced_fact_pack(snap, period="2026-11", snapshot_id="S1")
    payload = window_summary_payload(
        snap, period="2026-11", metric="revenue", window="ytd", fact_pack=pack
    )
    assert payload["complete"] is False
    assert payload["actual"] is None
    missing = payload["missing_actual_periods"]
    assert isinstance(missing, list)
    assert "2026-05" in missing


def test_recomputation_is_independent_and_digest_bound() -> None:
    recomputed = recompute_metric_window(
        snapshot(), period="2026-11", window_type="ytd", metric="revenue"
    )
    assert recomputed.complete
    assert recomputed.value == Decimal("11770.00")
    assert recomputed.variation == Decimal("770.00")
    # The same inputs reproduce the same digest; a different window does not.
    again = recompute_metric_window(
        snapshot(), period="2026-11", window_type="ytd", metric="revenue"
    )
    assert again.result_digest == recomputed.result_digest
    other = recompute_metric_window(
        snapshot(), period="2026-11", window_type="qtd", metric="revenue"
    )
    assert other.result_digest != recomputed.result_digest


def test_unsupported_comparison_basis_is_refused_not_omitted() -> None:
    snap = build_snapshot(
        accounts=ACCOUNTS,
        currency=EUR,
        datasets=(
            Dataset("actual", "actual", _rows("a", "batch-a", "sha-a", 101_000)),
            Dataset("budget", "budget", _rows("b", "batch-b", "sha-b", 100_000)),
            Dataset("scenario-a", "scenario", _rows("s", "batch-s", "sha-s", 105_000)),
        ),
        model_version="0.6.0",
    )
    with pytest.raises(Exception, match="comparison basis"):
        advanced_cells(
            snap,
            period="2026-11",
            snapshot_id="S1",
            comparison_label="scenario-a",
        )
