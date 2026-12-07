"""B7 Markdown export, cross-format consistency and escaping tests."""

from __future__ import annotations

import re
from decimal import Decimal

from support import PERIOD, REGISTRY, make_snapshot  # type: ignore[import-not-found]

from finagentos.report import (
    build_management_report,
    render_html,
    render_markdown,
)
from finagentos.report.formatting import format_money, format_percentage
from finagentos.report.model import TEMPLATE_ID

_SECTION_ORDER = (
    "1. Executive financial summary",
    "2. Data-quality summary",
    "3. P&L overview",
    "4. Actual vs budget performance",
    "5. Revenue, gross profit and operating result",
    "6. Margin analysis",
    "7. Material financial variances",
    "8. Ranked contribution drivers",
    "9. Rate and volume decomposition",
    "10. Unexplained variance and rounding residuals",
    "11. Verified financial facts",
    "12. Human annotations — not machine-verified",
    "13. Interpretations",
    "14. Hypotheses",
    "15. Recommendations",
    "16. Verification appendix",
)


def _report(snapshot=None, **kwargs):
    return build_management_report(
        snapshot or make_snapshot(),
        period=PERIOD,
        registry_version=REGISTRY,
        snapshot_id="snap-md",
        **kwargs,
    )


def test_markdown_contains_every_documented_section_in_prd_order() -> None:
    markdown = render_markdown(_report())
    positions = [markdown.find(f"## {title}") for title in _SECTION_ORDER]
    assert all(position >= 0 for position in positions), positions
    assert positions == sorted(positions)
    assert TEMPLATE_ID in markdown
    assert "# Management Report — 2026-11" in markdown
    assert "> **Verification status." in markdown


def _numbers(report) -> list[str]:
    """Return every formatted financial value the human reports must share."""
    exponent = report.metadata.currency_exponent
    values: list[str] = []
    for row in report.variance_rows:
        for value in (row.actual, row.budget, row.variance):
            values.append(format_money(value, exponent))
        values.append(format_percentage(row.variance_pct))
    for row in report.pnl_rows:
        values.append(format_money(row.actual, exponent))
        values.append(format_money(row.budget, exponent))
    for row in report.margin_rows:
        values.append(format_percentage(row.actual))
        values.append(format_percentage(row.budget))
        values.append(format_percentage(row.difference))
    for row in report.decompositions:
        for value in (row.total, row.rate, row.volume, row.unexplained, row.residual):
            values.append(format_money(value, exponent))
    for row in report.residuals:
        values.append("n/a" if row.value is None else str(row.value))
    return values


def test_html_and_markdown_carry_identical_financial_values() -> None:
    report = _report()
    html = render_html(report)
    markdown = render_markdown(report)
    for value in _numbers(report):
        assert value in html, value
        assert value in markdown, value
    # Negative values and an exact zero residual are present in both.
    assert "-100.00" in html and "-100.00" in markdown
    assert "0" in html and "0" in markdown


def test_zero_budget_comparison_is_n_a_in_both_formats() -> None:
    report = _report(make_snapshot(revenue_budget_minor=0))
    html = render_html(report)
    markdown = render_markdown(report)
    for text in (html, markdown):
        assert "zero_budget" in text
    assert "n/a" in html and "n/a" in markdown
    for value in _numbers(report):
        assert value in html and value in markdown


def test_markdown_escapes_links_images_and_table_breakers() -> None:
    malicious = "Revenue [click](http://evil.example) ![img](http://evil.example/x.png) | 200.00"
    from finagentos.verify import (
        ClaimType,
        ComparisonBasis,
        ComparisonIdentity,
        Direction,
        Evidence,
        FinancialClaim,
        Unit,
        UnitKind,
    )

    claim = FinancialClaim(
        claim_id="md-xss",
        claim_type=ClaimType.RECOMMENDATION,
        text=malicious + "\n=CMD|' /C calc'!A0\x00",
        value=Decimal("0"),
        identity=ComparisonIdentity(
            metric_identity=f"pnl:leaf:REV-001:{PERIOD}",
            account_id="REV-001",
            period=PERIOD,
            currency="EUR",
            unit=Unit(UnitKind.CURRENCY),
            comparison_basis=ComparisonBasis.BUDGET_VS_ACTUAL,
            direction=Direction.FAVOURABLE,
        ),
        evidence=Evidence(cell_ids=()),
    )
    report = _report(claims=[claim])
    markdown = render_markdown(report)
    assert "](http" not in markdown
    assert "![img]" not in markdown
    assert "\\[click\\]" in markdown
    assert "\\| 200.00" in markdown
    assert "\x00" not in markdown
    row = next(line for line in markdown.splitlines() if "md-xss" in line)
    assert row.count("|") >= 4
    html = render_html(report)
    assert "<script" not in html
    assert "&lt;script" not in html  # markup is escaped, not reproduced
    assert "\x00" not in html


def test_markdown_has_no_external_asset_or_script_reference() -> None:
    markdown = render_markdown(_report())
    assert "![" not in markdown
    assert "](http" not in markdown
    assert "<script" not in markdown
    assert "src=" not in markdown
    assert not re.search(r"\]\([^)]*\)", markdown)
