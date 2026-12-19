"""Conservative financial-answer coverage for supported task types.

A verified claim is not the same as an answered question.  A two-part question
("what was revenue, and how did it compare with budget?") needs at least the
actual and the variance facts before a run may claim complete coverage.

This module is deliberately conservative:

* it recognises a small, documented vocabulary of *aggregate* metric
  questions plus two explicitly named families: a contribution-ranking
  question and a rate/volume-decomposition question;
* a question that names a leaf account, a period comparison or an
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
from decimal import Decimal, InvalidOperation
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
#: 1.1.0 adds driver-ranking and rate/volume-decomposition families.
#: 1.2.0 binds every family to account, period and target identity, and
#: requires authoritative ranking evidence before ranking coverage is complete.
COVERAGE_VERSION: Final[str] = "1.3.0"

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
    # A question covering more than one month is a window task, not a single
    # monthly aggregate.  Recognising the phrase prevents the runtime from
    # finalising after the first month's evidence as if the answer were
    # complete; the model must use get_window_summary for the span.
    "two months",
    "three months",
    "four months",
    "six months",
    "months to",
    "month to date",
    "month-to-date",
    "last two months",
    "last three months",
    "last six months",
    "past months",
    "previous months",
    "trailing",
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

    ``family`` extends the same discipline to two more recognised task types:
    ``"contribution"`` (a ranked signed-impact fact) and ``"decomposition"`` (a
    rate/volume/unexplained component).  For those families ``metric`` is empty
    because the question does not name a resolved account code; the verifier
    still has to seal a fact of that family before coverage is complete.
    """

    metric: str
    comparison: bool = False
    percentage: bool = False
    budget: bool = False
    family: str = "aggregate"
    roles: tuple[str, ...] = ()
    target: str | None = None
    account: str | None = None
    period: str | None = None
    direction: str | None = None
    selection: str | None = None

    def to_json(self) -> dict[str, object]:
        """Return the requirement as a canonical JSON object."""
        return {
            "metric": self.metric,
            "family": self.family,
            "comparison": self.comparison,
            "percentage": self.percentage,
            "budget": self.budget,
            "roles": list(self.roles),
            "target": self.target,
            "account": self.account,
            "period": self.period,
            "direction": self.direction,
            "selection": self.selection,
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


_MONTHS: Final[dict[str, int]] = {
    "january": 1,
    "february": 2,
    "march": 3,
    "april": 4,
    "may": 5,
    "june": 6,
    "july": 7,
    "august": 8,
    "september": 9,
    "october": 10,
    "november": 11,
    "december": 12,
}

_FAVOURABLE_MARKERS: Final[tuple[str, ...]] = (
    "most favourably",
    "most favorably",
    "largest favourable",
    "largest favorable",
    "most favourable",
    "most favorable",
)
_UNFAVOURABLE_MARKERS: Final[tuple[str, ...]] = (
    "most unfavourably",
    "most unfavorably",
    "largest unfavourable",
    "largest unfavorable",
    "largest adverse",
    "most adverse",
    "biggest unfavourable",
    "biggest unfavorable",
)


def _period_from_text(text: str) -> str | None:
    """Return the ``YYYY-MM`` period a question names, or ``None``."""
    lower = text.lower()
    for month, index in _MONTHS.items():
        match = re.search(rf"\b{month}\s+(?P<year>\d{{4}})\b", lower)
        if match is not None:
            return f"{match.group('year')}-{index:02d}"
    return None


def _metrics_in_text(text: str) -> list[str]:
    """Return the documented metric names a question mentions, in order."""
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
    return list(dict.fromkeys(metrics))


def expected_requirements(question: str) -> tuple[CoverageRequirement, ...]:
    """Return the metrics a supported question asks for.

    Returns an empty tuple when the question is not one of the documented
    task types, or when the account/target/direction it asks about cannot be
    determined conservatively.  The caller must then report coverage as
    undetermined rather than complete.
    """
    text = " " + re.sub(r"\s+", " ", question.lower()).strip() + " "
    period = _period_from_text(text)
    decomposition_roles: list[str] = []
    if "rate effect" in text or "rate variance" in text:
        decomposition_roles.append("rate")
    if "volume effect" in text or "volume variance" in text:
        decomposition_roles.append("volume")
    if "unexplained" in text or "residual" in text:
        decomposition_roles.append("unexplained")
    if decomposition_roles or "decomposition" in text:
        targets = _metrics_in_text(text)
        if len(targets) != 1:
            # Without one unambiguous target metric the components cannot be
            # bound to an authoritative account; do not guess.
            return ()
        return (
            CoverageRequirement(
                metric="",
                family="decomposition",
                roles=tuple(decomposition_roles or ["rate", "volume", "unexplained"]),
                target=targets[0],
                period=period,
            ),
        )
    driver_markers = (
        "contributed most",
        "contribution most",
        "most favourably",
        "most favorably",
        "largest driver",
        "largest unfavourable",
        "largest unfavorable",
        "largest favourable",
        "largest favorable",
        "biggest driver",
        "driver of the",
        "which account contributed",
    )
    if any(marker in text for marker in driver_markers):
        targets = _metrics_in_text(text)
        favourable = any(marker in text for marker in _FAVOURABLE_MARKERS)
        unfavourable = any(marker in text for marker in _UNFAVOURABLE_MARKERS)
        if len(targets) != 1 or favourable == unfavourable:
            # The requested selection or direction is ambiguous.  A verified
            # contribution would not prove the requested "largest" fact.
            return ()
        return (
            CoverageRequirement(
                metric="",
                family="contribution",
                roles=("impact",),
                target=targets[0],
                period=period,
                direction="favourable" if favourable else "unfavourable",
                selection="largest",
            ),
        )
    if any(marker in text for marker in _COMPLEX_MARKERS):
        return ()
    comparison = any(marker in text for marker in _COMPARISON_MARKERS)
    percentage = bool(re.search(r"\bpercent(?:age)?\b|%", text))
    # An explicit "actual ... budget" enumeration asks for the comparison
    # amount itself, which a variance claim does not supply.  A bare "compare
    # with budget" asks only how the two differ, so it does not set this flag.
    budget = "budget" in text and "actual" in text
    metrics = _metrics_in_text(text)
    if not metrics:
        return ()
    requirements: list[CoverageRequirement] = []
    for metric in metrics:
        requirements.append(
            CoverageRequirement(
                metric=metric,
                comparison=comparison and metric not in _MARGIN_METRICS,
                percentage=percentage and metric not in _MARGIN_METRICS,
                budget=budget,
                target=metric,
                period=period,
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


@dataclass(frozen=True, slots=True)
class _ClaimScope:
    """The identity a verified claim actually covers.

    Coverage never combines roles that belong to different accounts, periods
    or target metrics: two verified percentages are not interchangeable just
    because both are percentages.
    """

    family: str
    metric: str
    role: str
    account: str | None
    period: str | None
    currency: str
    target: str | None
    value: Decimal | None


def _claim_scope(claim: FinancialClaim) -> _ClaimScope | None:
    """Return the account/period/target scope of a verified claim identity."""
    metric_identity = claim.identity.metric_identity
    parts = metric_identity.split(":")
    if len(parts) < 3:
        return None
    value = claim.value
    if parts[0] == "aggregate" and parts[1] in {"pnl", "margin"} and parts[2] == "month":
        metric = parts[3]
        period = parts[4] if len(parts) >= 6 else None
        role = _COVERAGE_ROLES.get(parts[-1], parts[-1])
        return _ClaimScope(
            "aggregate", metric, role, None, period, claim.identity.currency, metric, value
        )
    if parts[0] == "contribution" and parts[-1] == "impact" and len(parts) >= 6:
        return _ClaimScope(
            "contribution",
            parts[4],
            "impact",
            parts[4],
            parts[1],
            claim.identity.currency,
            parts[3],
            value,
        )
    if parts[0] == "decomposition" and len(parts) >= 4:
        return _ClaimScope(
            "decomposition",
            parts[1],
            parts[-1],
            parts[1],
            parts[2],
            claim.identity.currency,
            None,
            value,
        )
    if parts[0] == "margin":
        return _ClaimScope(
            "aggregate",
            parts[1],
            _COVERAGE_ROLES.get(parts[-1], parts[-1]),
            None,
            None,
            claim.identity.currency,
            parts[1],
            value,
        )
    if parts[0] == "pnl":
        if parts[1] == "leaf" and len(parts) >= 4:
            account = parts[2]
            period = parts[3]
            role = _COVERAGE_ROLES.get(parts[-1], "variance") if len(parts) >= 5 else "variance"
            return _ClaimScope(
                "aggregate", account, role, account, period, claim.identity.currency, account, value
            )
        if parts[1] == "total" and len(parts) >= 3:
            return _ClaimScope(
                "aggregate",
                parts[2],
                "variance",
                None,
                None,
                claim.identity.currency,
                parts[2],
                value,
            )
    return None


def _required_roles(requirement: CoverageRequirement) -> set[str]:
    """Return the verified roles one requirement demands."""
    if requirement.roles:
        return set(requirement.roles)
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
    subject = requirement.metric or requirement.family
    ordered = [
        f"{subject}:{role}"
        for role in _REQUIRED_ROLE_ORDER
        if role in required and role not in roles
    ]
    ordered.extend(
        sorted(
            f"{subject}:{role}"
            for role in required - set(_REQUIRED_ROLE_ORDER)
            if role not in roles
        )
    )
    return ordered


def _is_satisfied(requirement: CoverageRequirement, roles: set[str]) -> bool:
    """Return whether a verified role set satisfies one requirement."""
    return _required_roles(requirement) <= roles


def _decimal_or_none(value: object) -> Decimal | None:
    """Return a canonical decimal field, or ``None``."""
    if not isinstance(value, str) or not value:
        return None
    try:
        return Decimal(value)
    except InvalidOperation:
        return None


def _is_ranking_payload(payload: dict[str, object]) -> bool:
    """Return whether a payload is a contribution ranking from the tool."""
    return (
        isinstance(payload.get("items"), list)
        and "selected_account" in payload
        and "status" in payload
    )


def _ranking_payload(
    observations: Sequence[dict[str, object]], requirement: CoverageRequirement
) -> dict[str, object] | None:
    """Return the authoritative ranking for the requested target and period."""
    for payload in observations:
        if not _is_ranking_payload(payload):
            continue
        if payload.get("status") != "ok":
            continue
        if requirement.target is not None and payload.get("selected_account") != requirement.target:
            continue
        if requirement.period is not None and payload.get("period") != requirement.period:
            continue
        return payload
    return None


def _top_contributor(items: object, direction: str) -> tuple[str, Decimal] | None:
    """Return the uniquely extreme ranked account and its signed impact.

    A tie at the extreme means no authored selection can be supported from the
    ranking, so ``None`` is returned instead of picking arbitrarily.
    """
    rows: list[tuple[str, Decimal]] = []
    if not isinstance(items, list):
        return None
    for item in items:
        if not isinstance(item, dict):
            continue
        if item.get("is_other") is True:
            # The reconciled "other" row is a remainder, not a ranked account.
            continue
        account = item.get("account_code") or item.get("account_id")
        signed = _decimal_or_none(item.get("signed_contribution"))
        if isinstance(account, str) and account and signed is not None:
            rows.append((account, signed))
    if not rows:
        return None
    if direction == "favourable":
        best = max(value for _, value in rows)
    else:
        best = min(value for _, value in rows)
    winners = [(account, value) for account, value in rows if value == best]
    if len(winners) != 1:
        return None
    return winners[0]


def _contribution_satisfied(
    requirement: CoverageRequirement,
    scopes: Sequence[_ClaimScope],
    observations: Sequence[dict[str, object]],
) -> bool:
    """Return whether authoritative ranking evidence supports the selection."""
    if requirement.direction not in {"favourable", "unfavourable"}:
        return False
    payload = _ranking_payload(observations, requirement)
    if payload is None:
        return False
    top = _top_contributor(payload.get("items"), requirement.direction)
    if top is None:
        return False
    account, signed = top
    period = payload.get("period")
    currency = payload.get("currency")
    for scope in scopes:
        if scope.family != "contribution" or scope.role != "impact":
            continue
        if scope.target != requirement.target or scope.account != account:
            continue
        if isinstance(period, str) and scope.period != period:
            continue
        if isinstance(currency, str) and scope.currency != currency:
            continue
        if scope.value == signed:
            return True
    return False


def _decomposition_payload(
    observations: Sequence[dict[str, object]], requirement: CoverageRequirement
) -> dict[str, object] | None:
    """Return the authoritative decomposition for the requested target."""
    target = (requirement.target or "").replace("_", " ")
    for payload in observations:
        if "has_drivers" not in payload or "account" not in payload:
            continue
        if payload.get("has_drivers") is not True:
            continue
        if requirement.period is not None and payload.get("period") != requirement.period:
            continue
        if requirement.account is not None and payload.get("account") != requirement.account:
            continue
        name = payload.get("account_name")
        if target and (not isinstance(name, str) or target not in name.lower()):
            continue
        return payload
    return None


def _decomposition_roles(
    requirement: CoverageRequirement,
    scopes: Sequence[_ClaimScope],
    observations: Sequence[dict[str, object]],
) -> set[str]:
    """Return the roles of one coherent decomposition identity."""
    payload = _decomposition_payload(observations, requirement)
    if payload is None:
        return set()
    account = payload.get("account")
    period = payload.get("period")
    return {
        scope.role
        for scope in scopes
        if scope.family == "decomposition" and scope.account == account and scope.period == period
    }


def _decomposition_satisfied(
    requirement: CoverageRequirement,
    scopes: Sequence[_ClaimScope],
    observations: Sequence[dict[str, object]],
) -> bool:
    """Return whether one account's components cover the requested roles."""
    return _is_satisfied(requirement, _decomposition_roles(requirement, scopes, observations))


def _aggregate_roles(requirement: CoverageRequirement, scopes: Sequence[_ClaimScope]) -> set[str]:
    """Return the roles of one coherent aggregate identity.

    Roles from different accounts or periods are never merged: the best single
    group is returned, so missing labels describe a real, consistent scope.
    """
    groups: dict[tuple[str | None, str | None, str], set[str]] = {}
    for scope in scopes:
        if scope.family != "aggregate" or scope.metric != requirement.metric:
            continue
        if requirement.account is not None and scope.account != requirement.account:
            continue
        if requirement.period is not None and scope.period != requirement.period:
            continue
        key = (scope.account, scope.period, scope.currency)
        groups.setdefault(key, set()).add(scope.role)
    if not groups:
        return set()
    return max(groups.values(), key=len)


def evaluate_coverage(
    requirements: Sequence[CoverageRequirement],
    claims: Sequence[FinancialClaim],
    verification: VerificationResult | None,
    observations: Sequence[dict[str, object]] = (),
) -> CoverageReport:
    """Evaluate conservative coverage from verified claims only.

    ``observations`` are authoritative tool payloads.  They are used only to
    bind a ranking or decomposition requirement to the account/period the
    kernel actually reported; they never verify a claim or supply a value.
    """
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
    scopes: list[_ClaimScope] = []
    for claim in claims:
        if claim.claim_id not in verified_ids:
            continue
        scope = _claim_scope(claim)
        if scope is not None:
            scopes.append(scope)
    covered: list[str] = []
    missing: list[str] = []
    for requirement in requirements:
        if requirement.family == "contribution":
            if _contribution_satisfied(requirement, scopes, observations):
                covered.append(requirement.family)
            else:
                missing.append(f"{requirement.family}:{requirement.selection or 'ranking'}")
            continue
        if requirement.family == "decomposition":
            if _decomposition_satisfied(requirement, scopes, observations):
                covered.append(requirement.family)
            else:
                missing.extend(
                    _missing_roles(
                        requirement,
                        _decomposition_roles(requirement, scopes, observations),
                    )
                )
            continue
        roles = _aggregate_roles(requirement, scopes)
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
    coverage object counts for an aggregate metric.  A contribution ranking
    counts only when the tool reports a reconciled ranking; a decomposition
    counts only for the component roles the question asked about.  A refusal,
    a broad P&L dump or a model statement never does.  The caller may use this
    to stop offering tools and ask for a final structured answer; it does not
    verify or promote anything.
    """
    if not requirements:
        return False
    seen: dict[str, dict[str, object]] = {}
    family_coverage: dict[str, dict[str, bool]] = {}
    for payload in tool_payloads:
        parsed = _tool_coverage(payload)
        if parsed is not None:
            seen[parsed[0]] = parsed[1]
        coverage = payload.get("coverage")
        if isinstance(coverage, dict):
            flags = {str(key): value is True for key, value in coverage.items()}
            if "contribution_ranking" in flags:
                family_coverage.setdefault("contribution", {}).update(flags)
            if flags.keys() & {"rate", "volume", "unexplained"}:
                family_coverage.setdefault("decomposition", {}).update(flags)
    for requirement in requirements:
        if requirement.family == "contribution":
            coverage = family_coverage.get("contribution", {})
            if coverage.get("contribution_ranking") is not True:
                return False
            continue
        if requirement.family == "decomposition":
            coverage = family_coverage.get("decomposition", {})
            if any(coverage.get(role) is not True for role in requirement.roles):
                return False
            continue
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
