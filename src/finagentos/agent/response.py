"""Construction of the safe final answer (B10.6).

Only the independent verifier decides whether a numeric claim is true.  This
module renders *verified* facts from the typed claim fields and the trusted
fact-pack cells; it never promotes model prose into the verified section.

Model-authored text appears only in clearly labelled non-fact sections
(interpretations, hypotheses, recommendations) and in the unsupported or
unverifiable claim lists with their reason codes.  When no claim is verified
the answer is still useful: it reports the authoritative kernel observations
the tools returned, explicitly marked as not model-verified.
"""

from __future__ import annotations

import decimal
import re
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Final

from finagentos.agent.coverage import CoverageReport
from finagentos.agent.errors import StopReason
from finagentos.agent.types import ToolResult
from finagentos.domain.canonical import canonical_decimal
from finagentos.verify.claims import ClaimType, FinancialClaim, UnitKind
from finagentos.verify.verifier import ClaimStatus, VerificationResult

__all__ = [
    "ClaimView",
    "SafeResponse",
    "VerifiedFact",
    "build_safe_response",
    "render_verified_fact",
]

_PRESENTATION: Final[decimal.Context] = decimal.Context(prec=28, rounding=decimal.ROUND_HALF_UP)

_MONTHS: Final[tuple[str, ...]] = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)

_BASIS_LABELS: Final[dict[str, str]] = {
    "budget_vs_actual": "budget vs actual",
    "prior_vs_actual": "prior vs actual",
    "actual_vs_actual": "actual vs actual",
}


@dataclass(frozen=True, slots=True)
class VerifiedFact:
    """A machine-verified numeric statement rendered from typed data."""

    claim_id: str
    metric_identity: str
    account_id: str | None
    period: str
    currency: str
    comparison_basis: str
    direction: str
    value: str
    unit: str
    text: str
    cell_ids: tuple[str, ...]
    account_name: str | None = None
    metric_label: str = ""
    formatted_value: str = ""
    evidence_note: str = ""

    def to_json(self) -> dict[str, object]:
        """Return the fact as a canonical JSON object."""
        return {
            "claim_id": self.claim_id,
            "metric_identity": self.metric_identity,
            "account": self.account_id,
            "account_name": self.account_name,
            "metric_label": self.metric_label,
            "period": self.period,
            "currency": self.currency,
            "comparison_basis": self.comparison_basis,
            "direction": self.direction,
            "value": self.value,
            "formatted_value": self.formatted_value,
            "unit": self.unit,
            "text": self.text,
            "cell_ids": list(self.cell_ids),
            "evidence_note": self.evidence_note,
        }


@dataclass(frozen=True, slots=True)
class ClaimView:
    """A claim that did not become a verified fact."""

    claim_id: str
    claim_type: str
    status: str
    text: str
    reasons: tuple[str, ...]

    def to_json(self) -> dict[str, object]:
        """Return the claim view as a canonical JSON object."""
        return {
            "claim_id": self.claim_id,
            "claim_type": self.claim_type,
            "status": self.status,
            "text": self.text,
            "reasons": list(self.reasons),
        }


@dataclass(frozen=True, slots=True)
class SafeResponse:
    """The final, trust-labelled answer."""

    request_id: str
    status: StopReason
    summary: str
    verified_facts: tuple[VerifiedFact, ...]
    unsupported_claims: tuple[ClaimView, ...]
    unverifiable_claims: tuple[ClaimView, ...]
    rejected_claims: tuple[ClaimView, ...]
    interpretations: tuple[str, ...]
    hypotheses: tuple[str, ...]
    recommendations: tuple[str, ...]
    kernel_observations: tuple[str, ...]
    data_quality_limitations: tuple[str, ...]
    verification: VerificationResult | None
    coverage: CoverageReport | None = None

    @property
    def verified_count(self) -> int:
        """Return the number of independently verified facts."""
        return len(self.verified_facts)

    @property
    def financially_answered(self) -> bool:
        """Return whether at least one financial fact was verified.

        Technical completion is not financial success: a run that ends
        ``completed`` without one independently verified financial claim has
        not answered a financial question.  A legitimate refusal or
        clarification can still be technically complete and is reported as
        such, but never as a successful financial answer.

        This flag is kept for API compatibility.  Use
        :attr:`financially_complete` when the question's required metric set
        must be covered, not merely one fact.
        """
        return self.status is StopReason.COMPLETED and bool(self.verified_facts)

    @property
    def financially_complete(self) -> bool:
        """Return whether every recognised requested fact was verified.

        ``False`` when the task type was not recognised: an undetermined
        question is never reported as complete.
        """
        return (
            self.status is StopReason.COMPLETED
            and self.coverage is not None
            and self.coverage.complete
        )

    @property
    def answer_status(self) -> str:
        """Return the conservative financial-completion classification."""
        if self.status is StopReason.BUDGET_EXHAUSTED:
            return "resource_exhausted"
        if self.status is StopReason.CANCELLED:
            return "cancelled"
        if self.status is not StopReason.COMPLETED:
            return "not_answered"
        if self.coverage is not None and self.coverage.complete:
            return "complete_verified"
        if self.verified_facts:
            return (
                "partial_verified"
                if self.coverage is not None and self.coverage.determined
                else "verified_unscoped"
            )
        if self.kernel_observations:
            return "evidence_retrieved"
        return "no_verified_claims"

    def to_json(self) -> dict[str, object]:
        """Return the response as a canonical JSON object."""
        return {
            "request_id": self.request_id,
            "status": self.status.value,
            "financially_answered": self.financially_answered,
            "financially_complete": self.financially_complete,
            "answer_status": self.answer_status,
            "summary": self.summary,
            "verified_facts": [fact.to_json() for fact in self.verified_facts],
            "unsupported_claims": [view.to_json() for view in self.unsupported_claims],
            "unverifiable_claims": [view.to_json() for view in self.unverifiable_claims],
            "rejected_claims": [view.to_json() for view in self.rejected_claims],
            "interpretations": list(self.interpretations),
            "hypotheses": list(self.hypotheses),
            "recommendations": list(self.recommendations),
            "kernel_observations": list(self.kernel_observations),
            "data_quality_limitations": list(self.data_quality_limitations),
            "counts": {
                "verified": len(self.verified_facts),
                "unsupported": len(self.unsupported_claims),
                "unverifiable": len(self.unverifiable_claims),
                "rejected": len(self.rejected_claims),
            },
            "verification": (
                None
                if self.verification is None
                else {
                    "snapshot_id": self.verification.snapshot_id,
                    "fact_pack_digest": self.verification.fact_pack_digest,
                    "verification_version": self.verification.registry_version,
                    "authenticated": self.verification.is_authenticated,
                    "verified_count": self.verification.verified_count,
                }
            ),
            "coverage": None if self.coverage is None else self.coverage.to_json(),
        }


def build_safe_response(
    *,
    request_id: str,
    status: StopReason,
    claims: tuple[FinancialClaim, ...],
    verification: VerificationResult | None,
    rejected: tuple[ClaimView, ...],
    tool_results: tuple[ToolResult, ...],
    answer_text: str,
    coverage: CoverageReport | None = None,
) -> SafeResponse:
    """Assemble the final answer from verified verdicts and tool output.

    ``answer_text`` is model-authored connective prose.  It may be included
    only in the non-fact sections, never in ``verified_facts``.
    """
    facts: list[VerifiedFact] = []
    unsupported: list[ClaimView] = []
    unverifiable: list[ClaimView] = []
    interpretations: list[str] = []
    hypotheses: list[str] = []
    recommendations: list[str] = []
    account_names = _account_names(tool_results)

    verdicts = (
        {}
        if verification is None
        else {verdict.claim_id: verdict for verdict in verification.verdicts}
    )
    for claim in claims:
        verdict = verdicts.get(claim.claim_id)
        if claim.claim_type is ClaimType.INTERPRETATION:
            interpretations.append(claim.text)
            continue
        if claim.claim_type is ClaimType.HYPOTHESIS:
            hypotheses.append(claim.text)
            continue
        if claim.claim_type is ClaimType.RECOMMENDATION:
            recommendations.append(claim.text)
            continue
        if verdict is None:
            unverifiable.append(
                ClaimView(
                    claim_id=claim.claim_id,
                    claim_type=claim.claim_type.value,
                    status=ClaimStatus.UNVERIFIABLE.value,
                    text=claim.text,
                    reasons=("not_verified",),
                )
            )
            continue
        if verdict.status is ClaimStatus.VERIFIED:
            facts.append(_verified_fact(claim, account_names))
        elif verdict.status is ClaimStatus.UNSUPPORTED:
            unsupported.append(_view(claim, verdict.status, verdict.reasons))
        else:
            unverifiable.append(_view(claim, verdict.status, verdict.reasons))

    observations = _observations(tool_results)
    limitations = list(_limitations(tool_results))
    if status is StopReason.COMPLETED and not facts:
        limitations.append(
            "no financial claim was independently verified, so the financial "
            "question is not answered by this response"
        )
    summary = _summary(status, facts, unsupported, unverifiable, verification, coverage, rejected)
    if answer_text:
        # The model's connective text is never a verified fact. It is kept as
        # an interpretation only when it adds no numeric assertion; a numeric
        # assertion has to travel as a typed claim and pass verification.
        if _has_unverified_number(answer_text):
            limitations.append(
                "model narrative was omitted because it contained a numeric figure "
                "that was not submitted as a typed, independently verified claim"
            )
        else:
            interpretations.insert(0, answer_text)

    return SafeResponse(
        request_id=request_id,
        status=status,
        summary=summary,
        verified_facts=tuple(facts),
        unsupported_claims=tuple(unsupported),
        unverifiable_claims=tuple(unverifiable),
        rejected_claims=rejected,
        interpretations=tuple(interpretations),
        hypotheses=tuple(hypotheses),
        recommendations=tuple(recommendations),
        kernel_observations=observations,
        data_quality_limitations=tuple(limitations),
        verification=verification,
        coverage=coverage,
    )


def _has_unverified_number(text: str) -> bool:
    """Return whether prose carries a monetary or percentage figure."""
    return bool(
        re.search(
            r"[$€£¥]\s?-?\d|\b\d[\d,]*(?:\.\d+)?\s*(?:%|percent\b)"
            r"|\b[A-Z]{3}\s?-?\d",
            text,
            re.IGNORECASE,
        )
    )


def _verified_fact(claim: FinancialClaim, account_names: dict[str, str]) -> VerifiedFact:
    """Render one verified claim from its typed fields (no model prose)."""
    identity = claim.identity
    account_name = (
        None
        if identity.account_id is None
        else account_names.get(identity.account_id, identity.account_id)
    )
    metric_label, measure = _metric_parts(identity.metric_identity, account_name)
    formatted = _format_value(
        claim.value, identity.unit.kind, identity.metric_identity, identity.currency
    )
    period_label = _period_label(identity.period)
    basis_label = _BASIS_LABELS.get(identity.comparison_basis.value)
    direction = identity.direction.value.replace("_", " ")
    evidence_note = _evidence_note(claim)
    subject = account_name or metric_label or _humanise(identity.metric_identity)
    if measure:
        subject = f"{subject}: {measure}"
    parts = [f"{subject} for {period_label}"]
    if basis_label:
        parts.append(f"({basis_label})")
    text = f"{' '.join(parts)} was {formatted}"
    if direction and direction not in {"n a", ""}:
        text += f" ({direction})"
    if evidence_note:
        text += f" [{evidence_note}]"
    return VerifiedFact(
        claim_id=claim.claim_id,
        metric_identity=identity.metric_identity,
        account_id=identity.account_id,
        period=identity.period,
        currency=identity.currency,
        comparison_basis=identity.comparison_basis.value,
        direction=identity.direction.value,
        value=claim.canonical_value,
        unit=f"{identity.unit.kind}"
        + (f" x10^{identity.unit.scale}" if identity.unit.scale else ""),
        text=" ".join(text.split()),
        cell_ids=claim.evidence.cell_ids,
        account_name=account_name,
        metric_label=metric_label,
        formatted_value=formatted,
        evidence_note=evidence_note,
    )


def render_verified_fact(
    claim: FinancialClaim, account_names: dict[str, str] | None = None
) -> VerifiedFact:
    """Render one already-verified claim for presentation (public API)."""
    return _verified_fact(claim, account_names or {})


def _account_names(tool_results: tuple[ToolResult, ...]) -> dict[str, str]:
    """Collect account code->name pairs from authoritative tool output."""
    names: dict[str, str] = {}
    for result in tool_results:
        payload = result.payload
        items = payload.get("items")
        if isinstance(items, list):
            for item in items:
                if not isinstance(item, dict):
                    continue
                code = item.get("account_code") or item.get("account")
                name = item.get("account_name")
                if isinstance(code, str) and isinstance(name, str) and name:
                    names.setdefault(code, name)
        code = payload.get("account")
        name = payload.get("account_name")
        if isinstance(code, str) and isinstance(name, str) and name:
            names.setdefault(code, name)
    return names


def _metric_parts(metric_identity: str, account_name: str | None) -> tuple[str, str]:
    """Return a human metric label and the measured quantity for an identity."""
    parts = metric_identity.split(":")
    if parts[0] == "aggregate" and len(parts) >= 5:
        # aggregate:pnl:<window>:<metric>:<token>:<labels>[:<role>]
        # aggregate:margin:<window>:<kind>:<token>:<labels>[:<role>]
        family = parts[1]
        name = parts[3]
        role = (
            parts[-1]
            if parts[-1]
            in {
                "actual",
                "comparison",
                "variance",
                "variance_pct",
                "difference",
            }
            else ""
        )
        if family == "pnl":
            label = {
                "revenue": "Total revenue",
                "cogs": "Cost of goods sold",
                "gross_profit": "Gross profit",
                "opex": "Operating expenses",
                "operating_result": "Operating result",
            }.get(name, _humanise(name))
            measure = {
                "actual": "actual",
                "comparison": "budget",
                "variance": "absolute variance",
                "variance_pct": "relative variance",
            }.get(role, "")
            return label, measure
        if family == "margin":
            label = _humanise(name).capitalize()
            return label, {"difference": "difference"}.get(role, "")
    if parts[0] == "pnl" and len(parts) >= 3:
        if parts[1] == "leaf":
            return account_name or parts[2], "budget variance"
        if parts[1] == "total":
            return _humanise(parts[2]), "variance"
    if parts[0] == "margin":
        return _humanise(parts[1]).capitalize(), ""
    if parts[0] == "decomposition" and len(parts) >= 4:
        component = parts[-1]
        subject = account_name or parts[1]
        return subject, f"{component} effect"
    if parts[0] == "contribution" and len(parts) >= 5:
        selected = _humanise(parts[3])
        return account_name or parts[4], f"contribution to {selected}"
    if parts[0] == "period_compare" and len(parts) >= 3:
        return _humanise(parts[2]).capitalize(), "period difference"
    return _humanise(metric_identity), ""


def _humanise(token: str) -> str:
    """Render an identifier as readable words without inventing meaning."""
    cleaned = token.replace(":", " ").replace("_", " ").replace("-", " ").strip()
    return " ".join(cleaned.split())


def _period_label(period: str) -> str:
    """Render ``YYYY-MM`` as a readable month, leaving other shapes intact."""
    try:
        year, month = period.split("-", 1)
        index = int(month)
    except (ValueError, AttributeError):
        return period
    if year.isdigit() and 1 <= index <= 12:
        return f"{_MONTHS[index - 1]} {year}"
    return period


def _evidence_note(claim: FinancialClaim) -> str:
    """Describe the cited evidence without exposing it as the primary answer."""
    cells = len(claim.evidence.cell_ids)
    rows = len(claim.evidence.row_ids)
    parts: list[str] = []
    if cells:
        parts.append(f"{cells} model cell{'s' if cells != 1 else ''}")
    if rows:
        parts.append(f"{rows} source row{'s' if rows != 1 else ''}")
    if not parts:
        return ""
    return "evidence: " + ", ".join(parts)


def _format_value(
    value: Decimal, kind: UnitKind, metric_identity: str = "", currency: str = ""
) -> str:
    """Format a verified value for presentation only (rounded at the boundary)."""
    if (
        kind is UnitKind.PERCENT
        or metric_identity.startswith("margin:")
        or metric_identity.startswith("aggregate:margin:")
    ):
        with decimal.localcontext(_PRESENTATION):
            presented = value * Decimal(100)
            return f"{presented.quantize(Decimal('0.01'))}%"
    if kind is UnitKind.CURRENCY:
        return _format_currency(value, currency)
    return canonical_decimal(value)


def _format_currency(value: Decimal, currency: str = "") -> str:
    """Format an exact decimal amount with grouping and a currency prefix."""
    with decimal.localcontext(_PRESENTATION):
        quantized = value.quantize(Decimal("0.01"))
    rendered = f"{quantized:,}"
    return f"{currency} {rendered}".strip()


def _view(claim: FinancialClaim, status: ClaimStatus, reasons: tuple[object, ...]) -> ClaimView:
    """Build a non-fact claim view."""
    return ClaimView(
        claim_id=claim.claim_id,
        claim_type=claim.claim_type.value,
        status=status.value,
        text=claim.text,
        reasons=tuple(str(reason) for reason in reasons),
    )


def _observations(tool_results: tuple[ToolResult, ...]) -> tuple[str, ...]:
    """Summarise executed tool output deterministically, never as verified fact."""
    lines: list[str] = []
    for result in tool_results:
        if result.status.value != "ok":
            lines.append(f"{result.name}: refused ({result.error_code})")
            continue
        lines.append(_summarise_tool(result))
    return tuple(line for line in lines if line)


def _summarise_tool(result: ToolResult) -> str:
    """Render one authoritative tool result as a bounded human-readable line."""
    payload = result.payload
    name = result.name
    if name == "get_financial_metric":
        if payload.get("duplicate_of_call_id"):
            return "get_financial_metric: identical request; earlier result reused"
        label = _str(payload.get("label")) or _str(payload.get("metric"))
        period = _str(payload.get("period"))
        currency = _str(payload.get("currency"))
        actual = _money_value(payload.get("actual"), currency)
        budget = _money_value(payload.get("budget"), currency)
        variance = _money_value(payload.get("variance"), currency)
        if payload.get("kind") == "ratio":
            actual = _percent_value(payload.get("actual"))
            budget = _percent_value(payload.get("budget"))
            variance = _percent_value(payload.get("difference"))
        direction = _str(payload.get("favourability"))
        parts = [f"{label} {period}: actual {actual or 'unavailable'}"]
        if budget:
            parts.append(f"budget {budget}")
        if variance:
            parts.append(f"variance {variance}")
        if direction:
            parts.append(direction)
        return "; ".join(parts)
    if name == "get_pnl":
        period = _str(payload.get("period"))
        items = _dicts(payload.get("items"))
        details: list[str] = []
        for item in items:
            if item.get("kind") in {"gross_profit", "operating_result"}:
                label = _str(item.get("account_name")) or _humanise(
                    _str(item.get("kind")) or "total"
                )
                actual = _money_field(item, "actual")
                if actual:
                    details.append(f"{label} actual {actual}")
        suffix = "; " + "; ".join(details) if details else ""
        return f"P&L {period}: {len(items)} lines{suffix}"
    if name == "get_budget_variance":
        period = _str(payload.get("period"))
        items = _dicts(payload.get("items"))
        biggest = _largest_variance(items)
        suffix = f"; largest: {biggest}" if biggest else ""
        return f"Budget variance {period}: {len(items)} lines{suffix}"
    if name == "get_cost_drivers":
        period = _str(payload.get("period"))
        subject = _str(payload.get("selected_account_name")) or _str(
            payload.get("selected_account")
        )
        items = _dicts(payload.get("items"))
        top = items[0] if items else None
        suffix = ""
        if top is not None:
            label = _str(top.get("account_name")) or _str(top.get("account_code"))
            impact = _money_value(top.get("signed_contribution"), _str(payload.get("currency")))
            if label and impact:
                suffix = f"; largest: {label} {impact}"
        return f"Contribution ranking {period} ({subject}): {len(items)} rows{suffix}"
    if name == "get_variance_decomposition":
        period = _str(payload.get("period"))
        subject = _str(payload.get("account_name")) or _str(payload.get("account"))
        if payload.get("has_drivers") is not True:
            reason = _str(payload.get("missing_reason")) or "driver assumptions unavailable"
            return f"Decomposition {period} for {subject}: not available ({reason})"
        currency = _str(payload.get("currency"))
        pieces = [
            f"{label} {_money_value(payload.get(key), currency)}"
            for key, label in (
                ("rate_variance", "rate"),
                ("volume_variance", "volume"),
                ("unexplained", "unexplained"),
            )
            if _money_value(payload.get(key), currency)
        ]
        return f"Decomposition {period} for {subject}: " + ", ".join(pieces)
    if name == "compare_periods":
        currency = _str(payload.get("currency"))
        current = _money_value(payload.get("current"), currency)
        prior = _money_value(payload.get("prior"), currency)
        difference = _money_value(payload.get("difference"), currency)
        return (
            f"{_str(payload.get('metric'))} "
            f"{_str(payload.get('prior_period'))} -> {_str(payload.get('period'))}: "
            f"{current} vs {prior}, difference {difference}"
        )
    if name == "get_data_quality":
        counts = payload.get("counts")
        counts = counts if isinstance(counts, dict) else {}
        parts = [
            f"{counts.get('rows_read', 0)} rows read",
            f"{counts.get('accepted', 0)} accepted",
            f"{counts.get('warning', 0)} warning",
            f"{counts.get('blocked', 0)} blocked",
        ]
        reasons = payload.get("reason_counts")
        if isinstance(reasons, dict) and reasons:
            rendered = ", ".join(f"{code} x{count}" for code, count in sorted(reasons.items()))
            parts.append(f"findings: {rendered}")
        unavailable = payload.get("unavailable_count")
        if isinstance(unavailable, int) and unavailable:
            parts.append(f"{unavailable} unavailable values with reasons")
        return f"Data quality {_str(payload.get('period'))}: " + "; ".join(parts)
    if name == "get_source_evidence":
        return _summarise_evidence(payload)
    count = payload.get("total_count")
    suffix = f"; {count} records" if isinstance(count, int) else ""
    if not result.complete:
        suffix += f"; {result.omitted_records} omitted"
    return f"{name} v{result.version}: ok{suffix}"


def _summarise_evidence(payload: dict[str, object]) -> str:
    """Render source-evidence tool output as a bounded narrative."""
    kind = _str(payload.get("kind")) or "evidence"
    subject = _str(payload.get("account_name")) or _str(payload.get("account")) or ""
    period = _str(payload.get("period")) or ""
    currency = _str(payload.get("currency"))
    if kind == "cell":
        label = subject or _humanise(_str(payload.get("metric_identity")) or "cell")
        value = _money_value(payload.get("value"), currency)
        if payload.get("value") is None:
            reason = _str(payload.get("value_reason")) or "missing_value"
            value_text = f"unavailable ({reason})"
        else:
            value_text = f"value {value}"
        rows = payload.get("rows")
        row_count = len(rows) if isinstance(rows, list) else 0
        lineage = payload.get("lineage")
        batches = 0
        if isinstance(lineage, dict):
            batch_ids = lineage.get("batch_ids")
            batches = len(batch_ids) if isinstance(batch_ids, list) else 0
        return (
            f"Source evidence for {label} {period}: {value_text}; "
            f"{row_count} source rows across {batches} import batch"
            f"{'es' if batches != 1 else ''}"
        )
    label = subject or _humanise(_str(payload.get("contribution_id")) or "contribution")
    signed = _money_value(payload.get("signed_contribution"), currency)
    rows = payload.get("rows")
    row_count = len(rows) if isinstance(rows, list) else 0
    status = _str(payload.get("evidence_status")) or "unknown"
    return (
        f"Contribution evidence for {label} {period}: signed impact {signed}; "
        f"{row_count} source rows; evidence {status}"
    )


def _dicts(value: object) -> list[dict[str, object]]:
    """Return only the object members of a JSON list."""
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict)]


def _str(value: object) -> str:
    """Return a string field or an empty string."""
    return value if isinstance(value, str) else ""


def _percent_value(value: object) -> str:
    """Format a canonical ratio as a display percentage."""
    if not isinstance(value, str) or not value:
        return ""
    try:
        amount = Decimal(value)
    except decimal.InvalidOperation:
        return ""
    return _format_value(amount, UnitKind.RATIO, "margin:")


def _money_value(value: object, currency: str) -> str:
    """Format a canonical decimal string with its currency, or empty."""
    if not isinstance(value, str) or not value:
        return ""
    try:
        amount = Decimal(value)
    except decimal.InvalidOperation:
        return ""
    return _format_currency(amount, currency)


def _money_field(item: dict[str, object], key: str) -> str:
    """Format a money field of one item using its own currency."""
    return _money_value(item.get(key), _str(item.get("currency")))


def _largest_variance(items: list[dict[str, object]]) -> str:
    """Describe the largest absolute variance line, deterministically."""
    best: tuple[Decimal, dict[str, object]] | None = None
    for item in items:
        raw = item.get("variance")
        if not isinstance(raw, str) or not raw:
            continue
        try:
            magnitude = abs(Decimal(raw))
        except decimal.InvalidOperation:
            continue
        if best is None or magnitude > best[0]:
            best = (magnitude, item)
    if best is None:
        return ""
    item = best[1]
    label = _str(item.get("account_name")) or _str(item.get("account_code"))
    value = _money_field(item, "variance")
    direction = _str(item.get("favourability"))
    return f"{label} {value}" + (f" ({direction})" if direction else "")


def _limitations(tool_results: tuple[ToolResult, ...]) -> tuple[str, ...]:
    """Collect data-quality limitations actually reported by the tools."""
    limitations: list[str] = []
    for result in tool_results:
        if result.name != "get_data_quality" or result.status.value != "ok":
            continue
        reported = result.payload.get("limitations")
        if isinstance(reported, list):
            for item in reported:
                if isinstance(item, str) and item:
                    limitations.append(item[:300])
        unavailable = result.payload.get("unavailable_values")
        if isinstance(unavailable, list) and unavailable:
            limitations.append(
                f"{len(unavailable)} financial values are unavailable in this "
                "snapshot; see the tool output for their reasons"
            )
    if not any(result.name == "get_data_quality" for result in tool_results):
        limitations.append(
            "data-quality findings were not queried by the model; treat coverage as unverified"
        )
    return tuple(dict.fromkeys(limitations))


def _summary(
    status: StopReason,
    facts: list[VerifiedFact],
    unsupported: list[ClaimView],
    unverifiable: list[ClaimView],
    verification: VerificationResult | None,
    coverage: CoverageReport | None,
    rejected: Sequence[ClaimView],
) -> str:
    """Return a trust-labelled summary that asserts no unverified number."""
    if verification is None:
        return f"The run ended {status.value} before independent verification."
    total = len(facts) + len(unsupported) + len(unverifiable)
    if total == 0:
        if rejected:
            count = len(rejected)
            subject = (
                "proposed financial claim was" if count == 1 else ("proposed financial claims were")
            )
            return (
                f"The run ended {status.value}. {count} {subject} rejected before "
                "verification (unsupported claim type, missing or malformed field, "
                "or a forbidden verification status), so no claim-level verification "
                "was performed and no claim was verified. The authoritative kernel "
                "observations are reported without a verified claim."
            )
        return (
            f"The run ended {status.value}. No machine-checkable financial claim was "
            "proposed, so no claim-level verification was performed; the authoritative "
            "kernel observations are reported without a verified claim."
        )
    text = (
        f"The run ended {status.value}. {len(facts)} of {total} machine-checkable "
        f"claim{'s' if total != 1 else ''} {'were' if total != 1 else 'was'} independently "
        f"verified; {len(unsupported)} unsupported and {len(unverifiable)} unverifiable."
    )
    if rejected:
        count = len(rejected)
        text += (
            f" {count} further proposed claim{'s were' if count != 1 else ' was'} "
            "rejected before verification."
        )
    if coverage is not None and coverage.determined and status is StopReason.COMPLETED:
        if coverage.complete:
            text += " Coverage of the recognised requested metrics is complete and verified."
        else:
            missing = ", ".join(coverage.missing)
            text += f" Coverage is partial; missing verified facts: {missing}."
    return text
