"""Conservative requirement detection for the coverage classifier."""

from __future__ import annotations

from finagentos.agent.coverage import (
    CoverageRequirement,
    evaluate_coverage,
    expected_requirements,
    observed_coverage,
)


def test_simple_total_revenue_budget_question_is_recognised() -> None:
    requirements = expected_requirements(
        "What was total revenue in November 2026, and how did it compare with budget?"
    )
    assert requirements == (CoverageRequirement(metric="revenue", comparison=True),)


def test_single_metric_actual_question_needs_no_comparison() -> None:
    assert expected_requirements("What was gross profit in November 2026?") == (
        CoverageRequirement(metric="gross_profit", comparison=False),
    )


def test_multi_metric_question_requires_every_named_metric() -> None:
    requirements = expected_requirements(
        "What were gross profit and operating result in November 2026?"
    )
    assert {item.metric for item in requirements} == {"gross_profit", "operating_result"}


def test_leaf_account_question_is_not_an_aggregate_requirement() -> None:
    assert (
        expected_requirements(
            "How did subscription revenue perform against budget in November 2026?"
        )
        == ()
    )


def test_driver_and_period_comparison_questions_are_undetermined() -> None:
    assert expected_requirements("Which account was the largest unfavourable driver?") == ()
    assert (
        expected_requirements(
            "Compare partner marketplace revenue in November 2026 with October 2026."
        )
        == ()
    )


def test_ambiguous_question_has_no_requirement() -> None:
    assert expected_requirements("What should we do about the numbers this month?") == ()


def test_percentage_request_adds_the_percentage_role() -> None:
    requirements = expected_requirements(
        "How did gross profit compare with budget, in euros and in percent?"
    )
    assert requirements == (
        CoverageRequirement(metric="gross_profit", comparison=True, percentage=True),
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
    requirements = expected_requirements(
        "What was total revenue in November 2026? Show actual revenue, budget "
        "revenue, absolute variance and percentage variance."
    )
    assert requirements == (
        CoverageRequirement(metric="revenue", comparison=True, percentage=True, budget=True),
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
