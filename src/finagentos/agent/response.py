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
from dataclasses import dataclass
from decimal import Decimal
from typing import Final

from finagentos.agent.errors import StopReason
from finagentos.agent.types import ToolResult
from finagentos.domain.canonical import canonical_decimal
from finagentos.verify.claims import ClaimType, FinancialClaim, UnitKind
from finagentos.verify.verifier import ClaimStatus, VerificationResult

__all__ = ["ClaimView", "SafeResponse", "VerifiedFact", "build_safe_response"]

_PRESENTATION: Final[decimal.Context] = decimal.Context(prec=28, rounding=decimal.ROUND_HALF_UP)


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

    def to_json(self) -> dict[str, object]:
        """Return the fact as a canonical JSON object."""
        return {
            "claim_id": self.claim_id,
            "metric_identity": self.metric_identity,
            "account": self.account_id,
            "period": self.period,
            "currency": self.currency,
            "comparison_basis": self.comparison_basis,
            "direction": self.direction,
            "value": self.value,
            "unit": self.unit,
            "text": self.text,
            "cell_ids": list(self.cell_ids),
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

    @property
    def verified_count(self) -> int:
        """Return the number of independently verified facts."""
        return len(self.verified_facts)

    def to_json(self) -> dict[str, object]:
        """Return the response as a canonical JSON object."""
        return {
            "request_id": self.request_id,
            "status": self.status.value,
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
            facts.append(_verified_fact(claim))
        elif verdict.status is ClaimStatus.UNSUPPORTED:
            unsupported.append(_view(claim, verdict.status, verdict.reasons))
        else:
            unverifiable.append(_view(claim, verdict.status, verdict.reasons))

    observations = _observations(tool_results)
    limitations = list(_limitations(tool_results))
    summary = _summary(status, facts, unsupported, unverifiable, verification)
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


def _verified_fact(claim: FinancialClaim) -> VerifiedFact:
    """Render one verified claim from its typed fields (no model prose)."""
    identity = claim.identity
    value = _format_value(claim.value, identity.unit.kind)
    unit_label = f"{identity.unit.kind}"
    if identity.unit.scale:
        unit_label = f"{unit_label} x10^{identity.unit.scale}"
    currency_suffix = f" {identity.currency}" if identity.unit.kind is UnitKind.CURRENCY else ""
    text = (
        f"{identity.metric_identity} for {identity.period} "
        f"({identity.comparison_basis.replace('_', ' ')}): {value}{currency_suffix}"
        f" [{unit_label}; {identity.direction.value.replace('_', ' ')}]"
    )
    return VerifiedFact(
        claim_id=claim.claim_id,
        metric_identity=identity.metric_identity,
        account_id=identity.account_id,
        period=identity.period,
        currency=identity.currency,
        comparison_basis=identity.comparison_basis.value,
        direction=identity.direction.value,
        value=claim.canonical_value,
        unit=unit_label,
        text=" ".join(text.split()),
        cell_ids=claim.evidence.cell_ids,
    )


def _format_value(value: Decimal, kind: UnitKind) -> str:
    """Format a verified value for presentation only (rounded at the boundary)."""
    if kind is UnitKind.PERCENT:
        with decimal.localcontext(_PRESENTATION):
            presented = value * Decimal(100)
            return f"{presented.quantize(Decimal('0.01'))}%"
    if kind is UnitKind.CURRENCY:
        with decimal.localcontext(_PRESENTATION):
            return f"{value.quantize(Decimal('0.01'))}"
    return canonical_decimal(value)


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
    """Summarise executed tool output, never as verified financial fact."""
    lines: list[str] = []
    for result in tool_results:
        if result.status.value != "ok":
            lines.append(f"{result.name}: refused ({result.error_code})")
            continue
        count = result.payload.get("total_count")
        suffix = ""
        if isinstance(count, int):
            suffix = f"; {count} records"
        if not result.complete:
            suffix += f"; {result.omitted_records} omitted"
        lines.append(f"{result.name} v{result.version}: ok{suffix}")
    return tuple(lines)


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
) -> str:
    """Return a trust-labelled summary that asserts no unverified number."""
    if verification is None:
        return f"The run ended {status.value} before independent verification."
    total = len(facts) + len(unsupported) + len(unverifiable)
    return (
        f"The run ended {status.value}. {len(facts)} of {total} machine-checkable "
        f"claims {'was' if total == 1 else 'were'} independently verified; "
        f"{len(unsupported)} unsupported and {len(unverifiable)} unverifiable."
    )
