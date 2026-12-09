"""Conservative financial-answer coverage for supported task types.

A verified claim is not the same as an answered question.  A two-part question
("what was revenue, and how did it compare with budget?") needs at least the
actual and the variance facts before a run may claim complete coverage.

This module is deliberately conservative:

* it recognises only a small, documented vocabulary of *aggregate* metric
  questions;
* a question that names a leaf account, a driver, a period comparison or an
  open-ended investigation returns no expectation at all, so coverage is
  reported as ``undetermined`` rather than guessed;
* completeness is decided only from claims the independent verifier sealed.

The heuristics live here, not in the kernel and not in a model.  They never
produce a financial value and never promote an unverified claim.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Final

from finagentos.verify.claims import FinancialClaim
from finagentos.verify.verifier import ClaimStatus, VerificationResult

__all__ = [
    "COVERAGE_VERSION",
    "CoverageReport",
    "CoverageRequirement",
    "evaluate_coverage",
    "expected_requirements",
    "observed_coverage",
]

#: Version of the coverage heuristics, recorded with a run.
COVERAGE_VERSION: Final[str] = "1.0.0"

_AMOUNT_METRICS: Final[tuple[str, ...]] = (
    "gross_profit",
    "operating_result",
    "cogs",
    "opex",
    "revenue",
)
_MARGIN_METRICS: Final[tuple[str, ...]] = ("gross_margin", "operating_margin")

#: A question that names one of these is not a single-metric aggregate task.
#: Coverage is reported as undetermined instead of forcing a partial verdict.
_COMPLEX_MARKERS: Final[tuple[str, ...]] = (
    "which account",
    "which line",
    "which cost",
    "largest",
    "smallest",
    "biggest",
    "driver",
    "drivers",
    "breakdown",
    "decompos",
    "rate effect",
    "volume effect",
    "mix",
    "forecast",
    "scenario",
    "why ",
    "cause",
    "caused",
    "explain",
    "investigate",
    "account",
    "segment",
    "subscription",
    "professional services",
    "licence",
    "license",
    "partner",
    "hosting",
    "personnel",
    "marketing",
    "prior period",
    "previous month",
    "last month",
    "year to date",
    "year-to-date",
    "ytd",
    "quarter to date",
    "quarter-to-date",
    "qtd",
    "rolling",
)

_COMPARISON_MARKERS: Final[tuple[str, ...]] = (
    "budget",
    "variance",
    "compare",
    "compared",
    "comparison",
    "against",
    "versus",
    " vs ",
    " vs.",
    "favour",
    "favor",
    "better than",
    "worse than",
)


@dataclass(frozen=True, slots=True)
class CoverageRequirement:
    """One aggregate metric a supported question asks for.

    ``budget`` means the comparison amount itself was explicitly requested
    ("actual revenue, budget revenue, ..."), which is a separate fact from the
    variance.  ``comparison`` means the question asks how the actual compared
    with budget, so a verified variance is required.
    """

    metric: str
    comparison: bool = False
    percentage: bool = False
    budget: bool = False

    def to_json(self) -> dict[str, object]:
        """Return the requirement as a canonical JSON object."""
        return {
            "metric": self.metric,
            "comparison": self.comparison,
            "percentage": self.percentage,
            "budget": self.budget,
        }


@dataclass(frozen=True, slots=True)
class CoverageReport:
    """The conservative coverage verdict of one run.

    ``status`` is one of:

    * ``complete`` — every recognised requirement has a verified claim;
    * ``partial`` — at least one requirement is missing a verified claim;
    * ``undetermined`` — the question is outside the recognised task types.

    ``verified_count`` never counts a claim that the verifier did not seal.
    """

    status: str
    requirements: tuple[CoverageRequirement, ...]
    covered: tuple[str, ...]
    missing: tuple[str, ...]
    verified_count: int

    @property
    def complete(self) -> bool:
        """Return whether coverage is known to be complete."""
        return self.status == "complete"

    @property
    def determined(self) -> bool:
        """Return whether the task type was recognised."""
        return self.status != "undetermined"

    def to_json(self) -> dict[str, object]:
        """Return the report as a canonical JSON object."""
        return {
            "coverage_version": COVERAGE_VERSION,
            "status": self.status,
            "requirements": [item.to_json() for item in self.requirements],
            "covered": list(self.covered),
            "missing": list(self.missing),
            "verified_count": self.verified_count,
        }


def expected_requirements(question: str) -> tuple[CoverageRequirement, ...]:
    """Return the aggregate metrics a supported question asks for.

    Returns an empty tuple when the question is not one of the documented
    single-metric aggregate task types.  The caller must then report coverage
    as undetermined rather than complete.
    """
    text = " " + re.sub(r"\s+", " ", question.lower()).strip() + " "
    if any(marker in text for marker in _COMPLEX_MARKERS):
        return ()
    comparison = any(marker in text for marker in _COMPARISON_MARKERS)
    percentage = bool(re.search(r"\bpercent(?:age)?\b|%", text))
    # An explicit "actual ... budget" enumeration asks for the comparison
    # amount itself, which a variance claim does not supply.  A bare "compare
    # with budget" asks only how the two differ, so it does not set this flag.
    budget = "budget" in text and "actual" in text
    metrics: list[str] = []
    if "gross margin" in text:
        metrics.append("gross_margin")
    if "operating margin" in text:
        metrics.append("operating_margin")
    if "gross profit" in text:
        metrics.append("gross_profit")
    if "operating result" in text or "operating profit" in text or "operating income" in text:
        metrics.append("operating_result")
    if "cost of goods" in text or "cost of sales" in text or "cogs" in text:
        metrics.append("cogs")
    if "operating expenses" in text or "operating expense" in text or "opex" in text:
        metrics.append("opex")
    if "revenue" in text:
        metrics.append("revenue")
    if not metrics:
        return ()
    requirements: list[CoverageRequirement] = []
    for metric in dict.fromkeys(metrics):
        requirements.append(
            CoverageRequirement(
                metric=metric,
                comparison=comparison and metric not in _MARGIN_METRICS,
                percentage=percentage and metric not in _MARGIN_METRICS,
                budget=budget,
            )
        )
    return tuple(requirements)


#: Cell role -> coverage role.  The authenticated budget cell is named
#: ``comparison`` in the metric identity; coverage reports it as ``budget``.
_COVERAGE_ROLES: Final[dict[str, str]] = {
    "actual": "actual",
    "comparison": "budget",
    "budget": "budget",
    "variance": "variance",
    "variance_pct": "percentage",
    "pct": "percentage",
    "difference": "difference",
}

#: Missing-role labels in the order a reader expects them.
_REQUIRED_ROLE_ORDER: Final[tuple[str, ...]] = (
    "actual",
    "budget",
    "variance",
    "percentage",
    "difference",
)


def _claim_metric_role(metric_identity: str) -> tuple[str, str] | None:
    """Return ``(canonical metric, coverage role)`` for a verified claim."""
    parts = metric_identity.split(":")
    if len(parts) < 4:
        return None
    if parts[0] == "aggregate" and parts[1] == "pnl" and parts[2] == "month":
        return parts[3], _COVERAGE_ROLES.get(parts[-1], parts[-1])
    if parts[0] == "aggregate" and parts[1] == "margin" and parts[2] == "month":
        return parts[3], _COVERAGE_ROLES.get(parts[-1], parts[-1])
    if parts[0] == "margin":
        return parts[1], _COVERAGE_ROLES.get(parts[-1], parts[-1])
    if parts[0] == "pnl":
        metric = parts[1]
        last = parts[-1]
        if last in {"actual", "budget", "pct", "comparison"}:
            return metric, _COVERAGE_ROLES[last]
        if len(parts) == 4:
            # The absolute variance cell uses the line's base identity.
            return metric, "variance"
    return None


def _required_roles(requirement: CoverageRequirement) -> set[str]:
    """Return the verified roles one requirement demands."""
    required = {"actual"}
    if requirement.budget:
        required.add("budget")
    if requirement.metric in _MARGIN_METRICS:
        if requirement.comparison:
            required.add("difference")
        return required
    if requirement.comparison:
        required.add("variance")
    if requirement.percentage:
        required.add("percentage")
    return required


def _missing_roles(requirement: CoverageRequirement, roles: set[str]) -> list[str]:
    """Return the ordered ``metric:role`` labels still missing."""
    required = _required_roles(requirement)
    return [
        f"{requirement.metric}:{role}"
        for role in _REQUIRED_ROLE_ORDER
        if role in required and role not in roles
    ]


def _is_satisfied(requirement: CoverageRequirement, roles: set[str]) -> bool:
    """Return whether a verified role set satisfies one requirement."""
    return _required_roles(requirement) <= roles


def evaluate_coverage(
    requirements: Sequence[CoverageRequirement],
    claims: Sequence[FinancialClaim],
    verification: VerificationResult | None,
) -> CoverageReport:
    """Evaluate conservative coverage from verified claims only."""
    if not requirements:
        verified = 0 if verification is None else verification.verified_count
        return CoverageReport(
            status="undetermined",
            requirements=(),
            covered=(),
            missing=(),
            verified_count=verified,
        )
    if verification is None:
        return CoverageReport(
            status="partial",
            requirements=tuple(requirements),
            covered=(),
            missing=tuple(label for item in requirements for label in _missing_roles(item, set())),
            verified_count=0,
        )
    verified_ids = {
        verdict.claim_id
        for verdict in verification.verdicts
        if verdict.status is ClaimStatus.VERIFIED
    }
    roles_by_metric: dict[str, set[str]] = {}
    for claim in claims:
        if claim.claim_id not in verified_ids:
            continue
        parsed = _claim_metric_role(claim.identity.metric_identity)
        if parsed is None:
            continue
        metric, role = parsed
        roles_by_metric.setdefault(metric, set()).add(role)
    covered: list[str] = []
    missing: list[str] = []
    for requirement in requirements:
        roles = roles_by_metric.get(requirement.metric, set())
        if _is_satisfied(requirement, roles):
            covered.append(requirement.metric)
            continue
        missing.extend(_missing_roles(requirement, roles))
    status = "complete" if not missing else "partial"
    return CoverageReport(
        status=status,
        requirements=tuple(requirements),
        covered=tuple(covered),
        missing=tuple(missing),
        verified_count=len(verified_ids),
    )


def _tool_coverage(payload: dict[str, object]) -> tuple[str, dict[str, object]] | None:
    """Return ``(metric, coverage)`` from a get_financial_metric payload."""
    metric = payload.get("metric")
    coverage = payload.get("coverage")
    if isinstance(metric, str) and isinstance(coverage, dict):
        return metric, coverage
    return None


def observed_coverage(
    requirements: Sequence[CoverageRequirement],
    tool_payloads: Iterable[dict[str, object]],
) -> bool:
    """Return whether tool observations already cover every requirement.

    Only a ``get_financial_metric`` payload that carries an explicit, complete
    coverage object counts.  A refusal, a broad P&L dump or a model statement
    never does.  The caller may use this to stop offering tools and ask for a
    final structured answer; it does not verify or promote anything.
    """
    if not requirements:
        return False
    seen: dict[str, dict[str, object]] = {}
    for payload in tool_payloads:
        parsed = _tool_coverage(payload)
        if parsed is not None:
            seen[parsed[0]] = parsed[1]
    for requirement in requirements:
        coverage = seen.get(requirement.metric)
        if coverage is None:
            return False
        if coverage.get("actual") is not True:
            return False
        if requirement.budget and coverage.get("comparison") is not True:
            return False
        if requirement.metric in _MARGIN_METRICS:
            if requirement.comparison and coverage.get("difference") is not True:
                return False
        else:
            if requirement.comparison and coverage.get("variance") is not True:
                return False
            if requirement.percentage and coverage.get("percentage") is not True:
                return False
    return True
