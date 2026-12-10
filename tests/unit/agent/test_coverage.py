"""Conservative requirement detection for the coverage classifier."""

from __future__ import annotations

from decimal import Decimal

from finagentos.agent.coverage import (
    CoverageRequirement,
    evaluate_coverage,
    expected_requirements,
    observed_coverage,
)
from finagentos.verify.claims import FinancialClaim, parse_claim
from finagentos.verify.verifier import ClaimStatus, Verdict, VerificationResult


def test_simple_total_revenue_budget_question_is_recognised() -> None:
    requirements = expected_requirements(
        "What was total revenue in November 2026, and how did it compare with budget?"
    )
    assert requirements == (
        CoverageRequirement(metric="revenue", comparison=True, target="revenue", period="2026-11"),
    )


def test_single_metric_actual_question_needs_no_comparison() -> None:
    assert expected_requirements("What was gross profit in November 2026?") == (
        CoverageRequirement(metric="gross_profit", target="gross_profit", period="2026-11"),
    )


def test_multi_metric_question_requires_every_named_metric() -> None:
    requirements = expected_requirements(
        "What were gross profit and operating result in November 2026?"
    )
    assert {item.metric for item in requirements} == {"gross_profit", "operating_result"}
    assert all(item.period == "2026-11" and item.target == item.metric for item in requirements)


def test_leaf_account_question_is_not_an_aggregate_requirement() -> None:
    assert (
        expected_requirements(
            "How did subscription revenue perform against budget in November 2026?"
        )
        == ()
    )


def test_driver_question_requires_a_target_and_direction() -> None:
    # Coverage 1.2.0 binds a ranking requirement to the target metric and the
    # requested direction.  Without both, the requirement is undetermined.
    assert expected_requirements("Which account was the largest unfavourable driver?") == ()
    requirement = expected_requirements(
        "Which account contributed most favourably to the operating result variance?"
    )
    assert requirement == (
        CoverageRequirement(
            metric="",
            family="contribution",
            roles=("impact",),
            target="operating_result",
            direction="favourable",
            selection="largest",
        ),
    )
    # A period comparison still has no account-code resolution from text alone.
    assert (
        expected_requirements(
            "Compare partner marketplace revenue in November 2026 with October 2026."
        )
        == ()
    )


def test_decomposition_question_requires_the_requested_components() -> None:
    requirements = expected_requirements(
        "What were the volume effect and the unexplained residual of the subscription "
        "revenue variance?"
    )
    assert requirements == (
        CoverageRequirement(
            metric="",
            family="decomposition",
            roles=("volume", "unexplained"),
            target="revenue",
        ),
    )
    rate = expected_requirements(
        "What was the revenue rate effect on the subscription revenue variance?"
    )
    assert rate == (
        CoverageRequirement(metric="", family="decomposition", roles=("rate",), target="revenue"),
    )
    assert expected_requirements("What were the volume and rate effects?") == ()


def test_observed_coverage_recognises_a_reconciled_contribution_ranking() -> None:
    requirement = CoverageRequirement(metric="", family="contribution", roles=("impact",))
    assert observed_coverage((requirement,), [{"coverage": {"contribution_ranking": True}}]) is True
    assert (
        observed_coverage((requirement,), [{"coverage": {"contribution_ranking": False}}]) is False
    )


def test_ambiguous_question_has_no_requirement() -> None:
    assert expected_requirements("What should we do about the numbers this month?") == ()


def test_percentage_request_adds_the_percentage_role() -> None:
    requirements = expected_requirements(
        "How did gross profit compare with budget, in euros and in percent?"
    )
    assert requirements == (
        CoverageRequirement(
            metric="gross_profit",
            comparison=True,
            percentage=True,
            target="gross_profit",
        ),
    )


def test_observed_coverage_requires_successful_metric_observations() -> None:
    requirements = (CoverageRequirement(metric="revenue", comparison=True),)
    payload: dict[str, object] = {
        "metric": "revenue",
        "coverage": {
            "metric": "revenue",
            "actual": True,
            "comparison": True,
            "variance": True,
            "percentage": True,
        },
    }
    assert observed_coverage(requirements, [payload]) is True
    assert observed_coverage(requirements, []) is False
    assert observed_coverage(requirements, [{"metric": "revenue", "coverage": {}}]) is False


def test_undetermined_question_is_never_complete() -> None:
    report = evaluate_coverage((), (), None)
    assert report.status == "undetermined"
    assert report.complete is False
    assert report.determined is False


def test_explicit_four_value_question_requires_budget_and_percentage() -> None:
    requirements_four = expected_requirements(
        "What was total revenue in November 2026? Show actual revenue, budget "
        "revenue, absolute variance and percentage variance."
    )
    assert requirements_four == (
        CoverageRequirement(
            metric="revenue",
            comparison=True,
            percentage=True,
            budget=True,
            target="revenue",
            period="2026-11",
        ),
    )


def test_observed_coverage_requires_the_budget_value_when_requested() -> None:
    requirement = CoverageRequirement(metric="revenue", comparison=True, budget=True)
    without_budget: dict[str, object] = {
        "metric": "revenue",
        "coverage": {
            "metric": "revenue",
            "actual": True,
            "comparison": False,
            "variance": True,
            "percentage": True,
        },
    }
    assert observed_coverage((requirement,), [without_budget]) is False
    complete = dict(without_budget)
    complete["coverage"] = {
        "metric": "revenue",
        "actual": True,
        "comparison": True,
        "variance": True,
        "percentage": True,
    }
    assert observed_coverage((requirement,), [complete]) is True


def _claim(
    claim_id: str,
    identity: str,
    value: str,
    *,
    account: str | None,
    period: str = "2026-11",
    direction: str = "favourable",
) -> FinancialClaim:
    """Build one synthetic verified-claim candidate for coverage tests."""
    return parse_claim(
        {
            "claim_id": claim_id,
            "claim_type": "fact",
            "text": "verified",
            "value": value,
            "metric_identity": identity,
            "account": account,
            "period": period,
            "currency": "EUR",
            "unit": {"kind": "currency", "scale": 0},
            "comparison_basis": "budget_vs_actual",
            "direction": direction,
            "evidence": {"cell_ids": [f"cell-{claim_id}"], "row_ids": []},
        }
    )


def _verified(claims: tuple[FinancialClaim, ...]) -> VerificationResult:
    """Seal the given claims as verified for the coverage evaluator."""
    return VerificationResult(
        verdicts=tuple(
            Verdict(
                claim_id=claim.claim_id,
                claim_type=claim.claim_type,
                status=ClaimStatus.VERIFIED,
                reasons=(),
                snapshot_id="snap",
                fact_pack_digest="digest",
                registry_version="test",
            )
            for claim in claims
        ),
        snapshot_id="snap",
        fact_pack_digest="digest",
        registry_version="test",
    )


def _ranking() -> dict[str, object]:
    return {
        "period": "2026-11",
        "selected_account": "operating_result",
        "currency": "EUR",
        "status": "ok",
        "items": [
            {"account_code": "REV-SUB", "signed_contribution": "4100"},
            {"account_code": "OPX-PEOPLE", "signed_contribution": "-2000"},
        ],
        "coverage": {"contribution_ranking": True},
    }


def _ranking_requirement(direction: str = "favourable") -> CoverageRequirement:
    return CoverageRequirement(
        metric="",
        family="contribution",
        roles=("impact",),
        target="operating_result",
        direction=direction,
        selection="largest",
    )


def test_ranking_coverage_requires_the_authoritative_top_account() -> None:
    top = _claim(
        "c-sub",
        "contribution:2026-11:contribution:operating_result:REV-SUB:impact",
        "4100",
        account="REV-SUB",
    )
    report = evaluate_coverage((_ranking_requirement(),), (top,), _verified((top,)), (_ranking(),))
    assert report.complete is True

    wrong_account = _claim(
        "c-people",
        "contribution:2026-11:contribution:operating_result:OPX-PEOPLE:impact",
        "-2000",
        account="OPX-PEOPLE",
        direction="unfavourable",
    )
    report = evaluate_coverage(
        (_ranking_requirement(),), (wrong_account,), _verified((wrong_account,)), (_ranking(),)
    )
    assert report.complete is False
    assert "contribution:largest" in report.missing


def test_ranking_coverage_rejects_the_opposite_direction() -> None:
    favourable_top = _claim(
        "c-sub",
        "contribution:2026-11:contribution:operating_result:REV-SUB:impact",
        "4100",
        account="REV-SUB",
    )
    report = evaluate_coverage(
        (_ranking_requirement("unfavourable"),),
        (favourable_top,),
        _verified((favourable_top,)),
        (_ranking(),),
    )
    assert report.complete is False

    adverse_top = _claim(
        "c-people",
        "contribution:2026-11:contribution:operating_result:OPX-PEOPLE:impact",
        "-2000",
        account="OPX-PEOPLE",
        direction="unfavourable",
    )
    report = evaluate_coverage(
        (_ranking_requirement("unfavourable"),),
        (adverse_top,),
        _verified((adverse_top,)),
        (_ranking(),),
    )
    assert report.complete is True


def test_ranking_coverage_needs_ranking_evidence() -> None:
    top = _claim(
        "c-sub",
        "contribution:2026-11:contribution:operating_result:REV-SUB:impact",
        "4100",
        account="REV-SUB",
    )
    report = evaluate_coverage((_ranking_requirement(),), (top,), _verified((top,)), ())
    assert report.complete is False


def test_decomposition_coverage_rejects_mixed_accounts() -> None:
    requirement = CoverageRequirement(
        metric="", family="decomposition", roles=("volume", "unexplained"), target="revenue"
    )
    observation = {
        "period": "2026-11",
        "account": "REV-SUB",
        "account_name": "Subscription revenue",
        "has_drivers": True,
        "coverage": {"rate": True, "volume": True, "unexplained": True},
    }
    volume = _claim("d-volume", "decomposition:REV-SUB:2026-11:volume", "100", account="REV-SUB")
    other_unexplained = _claim(
        "d-other", "decomposition:REV-SVC:2026-11:unexplained", "50", account="REV-SVC"
    )
    report = evaluate_coverage(
        (requirement,),
        (volume, other_unexplained),
        _verified((volume, other_unexplained)),
        (observation,),
    )
    assert report.complete is False
    assert "decomposition:unexplained" in report.missing

    same_unexplained = _claim(
        "d-ok", "decomposition:REV-SUB:2026-11:unexplained", "50", account="REV-SUB"
    )
    report = evaluate_coverage(
        (requirement,),
        (volume, same_unexplained),
        _verified((volume, same_unexplained)),
        (observation,),
    )
    assert report.complete is True


def test_aggregate_coverage_does_not_merge_across_periods() -> None:
    requirement = CoverageRequirement(
        metric="revenue", comparison=True, target="revenue", period="2026-11"
    )
    actual = _claim(
        "a",
        "aggregate:pnl:month:revenue:2026-11:actual_vs_budget:actual",
        "48100",
        account=None,
        period="2026-11",
    )
    stale_variance = _claim(
        "v",
        "aggregate:pnl:month:revenue:2026-10:actual_vs_budget:variance",
        "4100",
        account=None,
        period="2026-10",
    )
    report = evaluate_coverage(
        (requirement,), (actual, stale_variance), _verified((actual, stale_variance))
    )
    assert report.complete is False
    assert Decimal("4100") == stale_variance.value
