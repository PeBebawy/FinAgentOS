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
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Final

from finagentos.agent.commentary import (
    build_financial_commentary,
    format_money,
    format_percentage_points,
    format_ratio_percent,
    period_label,
)
from finagentos.agent.coverage import CoverageReport
from finagentos.agent.errors import StopReason
from finagentos.agent.response_types import MODEL_RESPONSE_KINDS, AnswerKind, VerifiedFact
from finagentos.agent.types import ToolResult
from finagentos.domain.canonical import canonical_decimal
from finagentos.verify.claims import ClaimType, FinancialClaim, NarrativeClaim, UnitKind
from finagentos.verify.verifier import ClaimStatus, VerificationResult

__all__ = [
    "ClaimView",
    "SafeResponse",
    "VerifiedFact",
    "build_safe_response",
    "classify_answer",
    "render_verified_fact",
]

_PRESENTATION: Final[decimal.Context] = decimal.Context(prec=28, rounding=decimal.ROUND_HALF_UP)

_BASIS_LABELS: Final[dict[str, str]] = {
    "budget_vs_actual": "budget vs actual",
    "prior_vs_actual": "prior vs actual",
    "actual_vs_actual": "actual vs actual",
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
    financial_commentary: tuple[str, ...] = ()
    answer_kind: AnswerKind = AnswerKind.ANSWER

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
            "answer_kind": self.answer_kind.value,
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
            "financial_commentary": list(self.financial_commentary),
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
    narratives: tuple[NarrativeClaim, ...] = (),
    question_text: str = "",
    model_response_kind: str = "answer",
) -> SafeResponse:
    """Assemble the final answer from verified verdicts and tool output.

    ``answer_text`` is model-authored connective prose.  It may be included
    only in the non-fact sections, never in ``verified_facts``.
    ``narratives`` are explicitly labelled interpretations, hypotheses and
    recommendations; they are never verified and never rendered as facts.

    ``model_response_kind`` is the optional kind the model asked for.  It is
    advisory: :func:`classify_answer` combines it with the deterministic stop
    reason, the sealed verdicts and the coverage verdict, and a failure never
    becomes a success because a model said so.
    """
    facts: list[VerifiedFact] = []
    unsupported: list[ClaimView] = []
    unverifiable: list[ClaimView] = []
    interpretations: list[str] = []
    hypotheses: list[str] = []
    recommendations: list[str] = []
    account_names = _account_names(tool_results)

    for narrative in narratives:
        if narrative.claim_type is ClaimType.INTERPRETATION:
            interpretations.append(narrative.text)
        elif narrative.claim_type is ClaimType.HYPOTHESIS:
            hypotheses.append(narrative.text)
        elif narrative.claim_type is ClaimType.RECOMMENDATION:
            recommendations.append(narrative.text)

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
    commentary = build_financial_commentary(tuple(facts))
    premise = _premise_observation(question_text, tuple(facts))
    if premise:
        commentary = (premise, *commentary)
    summary = _summary(status, facts, unsupported, unverifiable, verification, coverage, rejected)
    if answer_text:
        # The model's connective text is never a verified fact.  Financial
        # numeric prose is rendered only by the deterministic commentary layer
        # from a typed, independently verified claim identity; a value match is
        # not a semantic identity.  Numeric sentences are therefore dropped,
        # while qualitative sentences survive as a labelled interpretation.
        kept: list[str] = []
        dropped = False
        for sentence in re.split(r"(?<=[.!?])\s+", answer_text.strip()):
            if not sentence:
                continue
            if _has_financial_number(sentence):
                dropped = True
                continue
            kept.append(sentence)
        if dropped:
            limitations.append(
                "model narrative sentences containing financial figures were omitted; "
                "numeric statements are rendered only from independently verified "
                "claim identities"
            )
        if kept:
            interpretations.insert(0, " ".join(kept))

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
        financial_commentary=commentary,
        answer_kind=classify_answer(
            status=status,
            verified_count=len(facts),
            coverage=coverage,
            model_response_kind=model_response_kind,
            claims_submitted=len(claims),
        ),
    )


def classify_answer(
    *,
    status: StopReason,
    verified_count: int,
    coverage: CoverageReport | None,
    model_response_kind: str = "answer",
    claims_submitted: int = 0,
) -> AnswerKind:
    """Return the conservative, typed outcome of one run.

    Safety always outranks completion:

    * an exhausted budget is ``RESOURCE_EXHAUSTED`` and a provider failure is
      ``PROVIDER_FAILURE``, even if a few facts happened to verify first;
    * a clarification or unsupported request is honoured only when the run is
      otherwise ``COMPLETED`` and no financial fact was verified — a model can
      never downgrade a verified answer to hide missing coverage, and a
      failure can never be relabelled as a clarification;
    * a completed run with a fully covered recognised question is ``ANSWER``,
      with partial coverage ``PARTIAL_ANSWER``;
    * a completed run with no verified fact and no recognised coverage keeps
      the model's advisory kind when it is a legitimate non-answer, otherwise
      it is ``UNAVAILABLE_VALUE`` (never a financial success).
    """
    if status is StopReason.BUDGET_EXHAUSTED:
        return AnswerKind.RESOURCE_EXHAUSTED
    if status is StopReason.PROVIDER_ERROR or status is StopReason.PROVIDER_TIMEOUT:
        return AnswerKind.PROVIDER_FAILURE
    if status is StopReason.CANCELLED:
        return AnswerKind.PARTIAL_ANSWER if verified_count else AnswerKind.UNAVAILABLE_VALUE
    if status is not StopReason.COMPLETED:
        return AnswerKind.PARTIAL_ANSWER if verified_count else AnswerKind.UNAVAILABLE_VALUE

    advisory = MODEL_RESPONSE_KINDS.get(model_response_kind, AnswerKind.ANSWER)
    if (
        verified_count == 0
        and claims_submitted == 0
        and advisory
        in {
            AnswerKind.CLARIFICATION_REQUIRED,
            AnswerKind.UNSUPPORTED_REQUEST,
            AnswerKind.UNAVAILABLE_VALUE,
        }
    ):
        return advisory
    if coverage is not None and coverage.complete:
        return AnswerKind.ANSWER
    if verified_count:
        return AnswerKind.PARTIAL_ANSWER
    if claims_submitted:
        # Claims were proposed but none survived the independent verifier.
        return AnswerKind.UNAVAILABLE_VALUE
    return (
        AnswerKind.PARTIAL_ANSWER
        if advisory is AnswerKind.PARTIAL_ANSWER
        else (AnswerKind.UNAVAILABLE_VALUE)
    )


_NUMBER_BODY: Final[str] = r"-?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?"
_NUMBER_TOKEN: Final[re.Pattern[str]] = re.compile(rf"(?<![\w.-]){_NUMBER_BODY}(?![\w-]|\.\d)")

_MONTH_NAMES: Final[dict[str, int]] = {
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

#: Currency codes/symbols recognised in a question figure.  A token is only
#: attributed to a currency when the text says so explicitly.
_CURRENCY_SYMBOLS: Final[dict[str, str]] = {"€": "EUR", "$": "USD", "£": "GBP"}
_SYMBOL_PREFIX: Final[re.Pattern[str]] = re.compile(
    rf"(?P<symbol>[€$£])\s?(?P<num>{_NUMBER_BODY})(?![\w-]|\.\d)"
)
_CODE_PREFIX: Final[re.Pattern[str]] = re.compile(
    rf"(?<![A-Za-z])(?P<code>EUR|USD|GBP|SEK|NOK|DKK|CHF)\s?(?P<num>{_NUMBER_BODY})"
    r"(?![\w-]|\.\d)"
)
_CODE_SUFFIX: Final[re.Pattern[str]] = re.compile(
    rf"(?<![\w.-])(?P<num>{_NUMBER_BODY})\s?(?P<code>EUR|USD|GBP|SEK|NOK|DKK|CHF)\b"
)
_PERCENT_TOKEN: Final[re.Pattern[str]] = re.compile(
    rf"(?<![\w.-])(?P<num>{_NUMBER_BODY})\s?(?:%|percent\b|per\s+cent\b)",
    re.IGNORECASE,
)
_COMPARISON_CUE: Final[re.Pattern[str]] = re.compile(
    r"variance|above budget|below budget|over budget|under budget|"
    r"against budget|compared (?:with|to) budget|difference",
    re.IGNORECASE,
)
#: A question that is not asserting a fact (hypothesis, forecast, threshold or
#: limit) must never be "corrected" from a verified value.
_NON_ASSERTIVE_CUE: Final[re.Pattern[str]] = re.compile(
    r"\b(?:if|would|could|suppose|assuming|assume|hypothetical|scenario|forecast|"
    r"projected|budgeted|threshold|materiality|minimum|maximum|at\s+least|"
    r"at\s+most|up\s+to|limit|cut[\s-]?off)\b",
    re.IGNORECASE,
)
_CORRECTION_NOTE: Final[str] = (
    "The figure stated for {subject} does not match the independently verified "
    "value for {period}; the verified value {value} is authoritative and the "
    "stated figure should not be relied on."
)
_UNCERTAINTY_NOTE: Final[str] = (
    "The question contains a figure that cannot be conservatively matched to an "
    "independently verified fact; it may be a hypothetical, a threshold, an "
    "assumption or an incorrect premise. No correction is asserted here, and the "
    "verified facts below are the authoritative values."
)


@dataclass(frozen=True, slots=True)
class _QuestionFigure:
    """One financial-looking figure stated in the user's question."""

    value: Decimal
    currency: str | None = None
    percent: bool = False


def _is_temporal_reference(raw: str, text: str, start: int, end: int) -> bool:
    """Return whether a bare integer is a date reference, not money.

    Only a four-digit integer in the 1900-2100 range, written without a
    thousands separator, can be a year.  It is accepted as temporal only when
    a month name or an explicit year cue is adjacent; every other case is
    treated as a financial amount, because a false exemption is worse than a
    suppressed sentence.
    """
    if "," in raw or "." in raw:
        return False
    try:
        value = int(raw)
    except ValueError:
        return False
    if not 1900 <= value <= 2100:
        return False
    before = text[max(0, start - 24) : start].lower()
    after = text[end : end + 16].lower()
    if any(month in before or month in after for month in _MONTH_NAMES):
        return True
    return bool(re.search(r"\b(?:in|during|since|fy|fiscal|year)\s*$", before))


def _numeric_tokens(text: str) -> tuple[Decimal, ...]:
    """Return the financial numeric tokens of prose.

    A genuine calendar reference (``November 2026``) is not a financial
    assertion.  ``EUR 2,000``, ``$1,950`` and ``2,026 above budget`` are
    financial amounts: the separator or the surrounding context disqualifies a
    year reading.
    """
    tokens: list[Decimal] = []
    for match in _NUMBER_TOKEN.finditer(text):
        raw = match.group(0)
        if _is_temporal_reference(raw, text, *match.span()):
            continue
        try:
            value = Decimal(raw.replace(",", ""))
        except decimal.InvalidOperation:
            continue
        tokens.append(value)
    return tuple(tokens)


def _has_financial_number(text: str) -> bool:
    """Return whether prose asserts a financial figure."""
    return bool(_numeric_tokens(text))


def _question_figures(text: str) -> tuple[_QuestionFigure, ...]:
    """Return the financial figures stated in a question, with their unit."""
    figures: list[_QuestionFigure] = []
    spans: list[tuple[int, int]] = []

    def _add(value: Decimal, *, currency: str | None, percent: bool, span: tuple[int, int]) -> None:
        figures.append(_QuestionFigure(value=value, currency=currency, percent=percent))
        spans.append(span)

    for match in _PERCENT_TOKEN.finditer(text):
        try:
            value = Decimal(match.group("num").replace(",", ""))
        except decimal.InvalidOperation:
            continue
        _add(value, currency=None, percent=True, span=match.span())
    for pattern, code_group in (
        (_SYMBOL_PREFIX, "symbol"),
        (_CODE_PREFIX, "code"),
        (_CODE_SUFFIX, "code"),
    ):
        for match in pattern.finditer(text):
            span = match.span()
            if any(
                other_start < span[1] and span[0] < other_end for other_start, other_end in spans
            ):
                continue
            try:
                value = Decimal(match.group("num").replace(",", ""))
            except decimal.InvalidOperation:
                continue
            raw_code = match.group(code_group)
            currency = _CURRENCY_SYMBOLS[raw_code] if code_group == "symbol" else raw_code.upper()
            _add(value, currency=currency, percent=False, span=span)
    for match in _NUMBER_TOKEN.finditer(text):
        span = match.span()
        if any(other_start < span[1] and span[0] < other_end for other_start, other_end in spans):
            continue
        raw = match.group(0)
        if _is_temporal_reference(raw, text, *span):
            continue
        try:
            value = Decimal(raw.replace(",", ""))
        except decimal.InvalidOperation:
            continue
        _add(value, currency=None, percent=False, span=span)
    return tuple(figures)


def _period_in_text(text: str) -> str | None:
    """Return the ``YYYY-MM`` period a question names, or ``None``."""
    lower = text.lower()
    for month, index in _MONTH_NAMES.items():
        for match in re.finditer(rf"\b{month}\s+(?P<year>\d{{4}})\b", lower):
            return f"{match.group('year')}-{index:02d}"
    return None


def _metric_keyword(fact: VerifiedFact) -> str:
    """Return the documented words that name a verified fact's metric."""
    if fact.account_name:
        return fact.account_name
    parts = fact.metric_identity.split(":")
    if len(parts) >= 4 and parts[0] == "aggregate" and parts[1] == "pnl":
        return {
            "revenue": "total revenue",
            "cogs": "cost of goods sold",
            "gross_profit": "gross profit",
            "opex": "operating expenses",
            "operating_result": "operating result",
        }.get(parts[3], "")
    if len(parts) >= 4 and parts[0] == "aggregate" and parts[1] == "margin":
        return parts[3].replace("_", " ")
    if parts[0] == "margin":
        return parts[1].replace("_", " ")
    if parts[0] == "pnl" and len(parts) >= 3:
        return _humanise(parts[2])
    return fact.metric_label.replace("_", " ").lower()


_FACT_ROLES: Final[dict[str, str]] = {
    "actual": "actual",
    "comparison": "budget",
    "budget": "budget",
    "variance": "variance",
    "variance_pct": "variance_pct",
    "pct": "variance_pct",
    "percentage": "variance_pct",
    "difference": "difference",
}


def _fact_role(fact: VerifiedFact) -> str:
    """Return the comparison role a verified fact identity carries."""
    parts = fact.metric_identity.split(":")
    last = parts[-1]
    if last in _FACT_ROLES:
        return _FACT_ROLES[last]
    if parts[0] == "pnl" and parts[1] == "leaf" and len(parts) == 4:
        # The absolute variance cell uses the line's base identity.
        return "variance"
    return ""


def _fact_matches_figure(
    fact: VerifiedFact,
    figure: _QuestionFigure,
    question_lower: str,
    period: str | None,
) -> bool:
    """Return whether a question figure makes a claim about this fact's identity.

    This is deliberately narrow.  The metric, unit, comparison role, period and
    currency all have to line up.  A numeric coincidence alone never binds a
    question figure to a verified fact.
    """
    keyword = _metric_keyword(fact).lower()
    if not keyword or keyword not in question_lower:
        return False
    role = _fact_role(fact)
    comparison = bool(_COMPARISON_CUE.search(question_lower))
    if role in {"variance", "difference", "variance_pct"}:
        if not comparison:
            return False
    elif role == "actual":
        if comparison:
            return False
    else:
        return False
    ratio_fact = fact.unit.startswith("ratio") or fact.metric_identity.startswith(
        ("aggregate:margin:", "margin:")
    )
    if figure.percent != ratio_fact:
        return False
    if figure.currency is not None and figure.currency != fact.currency:
        return False
    return not (period is not None and fact.period != period)


def _figure_equals_fact(figure: _QuestionFigure, fact: VerifiedFact) -> bool:
    """Return whether a question figure restates the verified value."""
    try:
        payload = Decimal(fact.value)
    except decimal.InvalidOperation:
        return False
    candidates = {payload}
    if fact.unit.startswith("ratio") or fact.metric_identity.startswith(
        ("aggregate:margin:", "margin:")
    ):
        with decimal.localcontext(_PRESENTATION):
            presented = payload * Decimal(100)
        candidates.add(presented)
        candidates.add(presented.quantize(Decimal("0.01")))
    return any(figure.value == candidate for candidate in candidates)


def _premise_observation(question_text: str, facts: Sequence[VerifiedFact]) -> str | None:
    """Describe an untrusted figure in the question without inventing a verdict.

    A figure is only declared incorrect when its financial identity (metric,
    comparison role, period and currency) conservatively matches one verified
    fact and its value differs.  Hypotheticals, thresholds, assumptions and
    coincidentally equal values of another metric are reported as uncertainty,
    never as a correction.  The note never repeats the untrusted amount.
    """
    figures = _question_figures(question_text)
    if not figures or not facts:
        return None
    if _NON_ASSERTIVE_CUE.search(question_text):
        # A hypothetical, forecast, threshold or limit is not a false premise.
        return _UNCERTAINTY_NOTE
    lower = question_text.lower()
    period = _period_in_text(question_text)
    corrections: list[str] = []
    ambiguous = False
    for figure in figures:
        matches = [fact for fact in facts if _fact_matches_figure(fact, figure, lower, period)]
        if not matches:
            ambiguous = True
            continue
        if any(_figure_equals_fact(figure, fact) for fact in matches):
            continue
        if len(matches) == 1:
            fact = matches[0]
            subject = fact.account_name or fact.metric_label or "the stated metric"
            corrections.append(
                _CORRECTION_NOTE.format(
                    subject=subject,
                    period=period_label(fact.period),
                    value=fact.formatted_value or fact.value,
                )
            )
        else:
            ambiguous = True
    if corrections and not ambiguous:
        return corrections[0]
    if corrections or ambiguous:
        return _UNCERTAINTY_NOTE
    return None


def _verified_fact(claim: FinancialClaim, account_names: dict[str, str]) -> VerifiedFact:
    """Render one verified claim from its typed fields (no model prose)."""
    identity = claim.identity
    account_name = (
        None
        if identity.account_id is None
        else account_names.get(identity.account_id, identity.account_id)
    )
    metric_label, measure = _metric_parts(identity.metric_identity, account_name)
    is_margin_difference = identity.metric_identity.startswith(
        "aggregate:margin:"
    ) and identity.metric_identity.endswith(":difference")
    formatted = (
        format_percentage_points(claim.value)
        if is_margin_difference
        else _format_value(
            claim.value, identity.unit.kind, identity.metric_identity, identity.currency
        )
    )
    period_text = period_label(identity.period)
    basis_label = _BASIS_LABELS.get(identity.comparison_basis.value)
    direction = identity.direction.value.replace("_", " ")
    evidence_note = _evidence_note(claim)
    subject = account_name or metric_label or _humanise(identity.metric_identity)
    if measure:
        subject = f"{subject}: {measure}"
    parts = [f"{subject} for {period_text}"]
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
        unit=("percentage_points" if is_margin_difference else f"{identity.unit.kind}")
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
            return label, {
                "actual": "actual",
                "comparison": "comparison",
                "difference": "difference",
            }.get(role, "")
    if parts[0] == "pnl" and len(parts) >= 3:
        if parts[1] == "leaf":
            account = account_name or parts[2]
            role = {
                "actual": "actual",
                "budget": "comparison",
                "pct": "relative variance",
            }.get(parts[-1], "budget variance")
            return account, role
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
        return format_ratio_percent(value)
    if kind is UnitKind.CURRENCY:
        return format_money(value, currency)
    return canonical_decimal(value)


def _format_currency(value: Decimal, currency: str = "") -> str:
    """Format an exact decimal amount with grouping and a currency prefix."""
    return format_money(value, currency)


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
    """Collect data-quality limitations actually reported by the tools.

    A limitation the kernel already stated must reach the user: a numeric
    answer whose only support is the model's prose is suppressed, so a
    disclosure that exists only in a tool payload would otherwise be lost.
    Nothing is computed here — the sentences are copied from the tool output.
    """
    limitations: list[str] = []
    for result in tool_results:
        if result.status.value != "ok":
            continue
        if result.name == "get_data_quality":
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
            continue
        reported = result.payload.get("limitations")
        if isinstance(reported, list):
            for item in reported:
                if isinstance(item, str) and item:
                    limitations.append(item[:300])
        items = result.payload.get("items")
        if isinstance(items, list):
            for item in items:
                if not isinstance(item, Mapping):
                    continue
                if item.get("zero_budget") is True and item.get("variance_pct") is None:
                    limitations.append(
                        "The comparison amount is zero, so the relative variance is "
                        "undefined; it is not zero percent."
                    )
                    break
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
