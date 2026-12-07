"""Golden report rendering and CSV schema tests (B7.2/B7.3)."""

from __future__ import annotations

from support import PERIOD, REGISTRY  # type: ignore[import-not-found]

from finagentos.ingest.report import QualityReport
from finagentos.report import (
    CLAIM_LEDGER_COLUMNS,
    VARIANCE_COLUMNS,
    build_management_report,
    render_claim_ledger_csv,
    render_data_quality_csv,
    render_html,
    render_variance_csv,
)


def _report(snapshot, *, quality=None):
    return build_management_report(
        snapshot,
        period=PERIOD,
        registry_version=REGISTRY,
        snapshot_id="snap-golden-report",
        quality_reports=quality,
        title="Acme Synthetic Co — Management Report",
    )


def test_golden_html_contains_the_hand_calculated_kernel_values(snapshot) -> None:
    html = render_html(_report(snapshot))
    for expected in (
        "EUR 1,200.00",
        "EUR 1,000.00",
        "20.00 %",
        "EUR 700.00",
        "EUR 400.00",
        "EUR 500.00",
        "EUR 150.00",
        "58.33 %",
        "40.00 %",
        "41.67 %",
        "15.00 %",
        "200.00",
        "100.00",
        "50.00",
        "-100.00",
    ):
        assert expected in html, expected
    assert "Management Report" in html
    assert "snap-golden-report" in html
    assert "finagentos.management.v1" in html


def test_golden_variance_csv_has_exact_values_and_documented_columns(snapshot) -> None:
    # Machine-readable CSV must not be presentation-rounded (Phase 2.2): money
    # stays at the currency minor unit and variance_pct is the exact unrounded
    # ratio scaled by 100, not the 2-decimal display value.
    csv_text = render_variance_csv(_report(snapshot))
    lines = csv_text.splitlines()
    assert lines[0] == ",".join(VARIANCE_COLUMNS)
    revenue = next(line for line in lines if line.startswith("REV-001"))
    assert revenue == ("REV-001,Subscription revenue,1200.00,1000.00,200.00,20,favourable,")
    cogs = next(line for line in lines if line.startswith("COGS-001"))
    assert cogs == (
        "COGS-001,Cloud infrastructure,500.00,600.00,-100.00,"
        "-16.66666666666666666666666667,favourable,"
    )


def test_claim_ledger_csv_has_the_documented_schema(snapshot) -> None:
    report = _report(snapshot)
    csv_text = render_claim_ledger_csv(report.appendix)
    assert csv_text.splitlines()[0] == ",".join(CLAIM_LEDGER_COLUMNS)
    assert csv_text.count("\n") == 1  # header only: no claims supplied


def test_data_quality_summary_is_rendered_and_exported(snapshot) -> None:
    quality = {
        "actual": QualityReport(rows_read=3, accepted=2, warning=1, blocked=0, findings=()),
        "budget": QualityReport(rows_read=3, accepted=3, warning=0, blocked=0, findings=()),
    }
    report = _report(snapshot, quality=quality)
    html = render_html(report)
    assert "Data-quality summary" in html
    assert "Rows read" in html
    assert "actual" in html
    assert "budget" in html
    csv_text = render_data_quality_csv(report)
    assert csv_text.splitlines()[0] == "dataset_label,rows_read,accepted,warning,blocked,status"
    assert "actual,3,2,1,0,ok" in csv_text
    assert "budget,3,3,0,0,ok" in csv_text


def test_missing_input_is_rendered_as_missing_not_zero(snapshot) -> None:
    from finagentos.domain.accounts import Account, AccountCategory, AccountType
    from finagentos.domain.currency import Currency
    from finagentos.kernel import Dataset, KernelRow, build_snapshot

    period = PERIOD
    accounts = (
        Account("REV-001", "Revenue", AccountType.REVENUE, ordinal=10),
        Account(
            "OPX-001",
            "People",
            AccountType.OPEX,
            category=AccountCategory.PEOPLE,
            ordinal=20,
        ),
    )

    def row(account: str, amount: int, row_id: str, dataset: str) -> KernelRow:
        return KernelRow(account, period, "EUR", amount, row_id, f"batch-{dataset}")

    missing = build_snapshot(
        accounts=accounts,
        currency=Currency.of("EUR"),
        datasets=(
            Dataset(
                "actual",
                "actual",
                (
                    row("REV-001", 100_000, "a-r", "actual"),
                    row("OPX-001", 20_000, "a-o", "actual"),
                ),
            ),
            Dataset("budget", "budget", (row("REV-001", 100_000, "b-r", "budget"),)),
        ),
        model_version="0.6.0",
    )
    report = build_management_report(
        missing, period=period, registry_version=REGISTRY, snapshot_id="snap-missing"
    )
    operating = next(row for row in report.pnl_rows if row.kind == "operating_result")
    assert operating.actual is None or operating.budget is None
    assert any("missing" in note.lower() for note in report.limitations)
    assert "n/a" in render_html(report)
