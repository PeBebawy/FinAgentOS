"""The deterministic claim verifier.

``verify_*`` is a pure function of (typed claims, fact pack, registry
version): it reads no clock, opens no socket and calls no model (AC-6.4).
The five documented statuses are assigned here and nowhere else:

* only a ``fact`` claim can become ``verified``;
* a value outside the single tolerance table, a field mismatch or an
  unresolved citation is ``unsupported``;
* a numerical claim the pack cannot check is ``unverifiable``;
* ``human-annotated`` and ``rejected`` are produced only by
  :func:`finagentos.verify.review.apply_review`.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from typing import Final

from finagentos.domain.canonical import canonical_decimal
from finagentos.domain.serialization import canonical_json_bytes, sha256_hexdigest
from finagentos.verify.claims import (
    ClaimType,
    ComparisonIdentity,
    FinancialClaim,
    UnitKind,
    parse_claim,
)
from finagentos.verify.errors import ClaimSchemaError, VerificationError
from finagentos.verify.fact_pack import PERCENTAGE_TOLERANCE, FactCell, FactPack, exact_difference
from finagentos.verify.reasons import ReasonCode

__all__ = [
    "ClaimStatus",
    "Verdict",
    "VerificationResult",
    "claim_digest",
    "verify_claim",
    "verify_claim_authenticated",
    "verify_claim_payloads",
    "verify_claim_payloads_authenticated",
    "verify_claims",
    "verify_claims_authenticated",
]


class ClaimStatus(StrEnum):
    """The closed verification status set (PRD §8.4, AC-6.11)."""

    VERIFIED = "verified"
    UNSUPPORTED = "unsupported"
    UNVERIFIABLE = "unverifiable"
    HUMAN_ANNOTATED = "human_annotated"
    REJECTED = "rejected"

    def __str__(self) -> str:
        """Return the wire value of the status."""
        return self.value


#: A monetary token: a currency symbol or ISO code followed by an amount.
#: The ISO-code form captures the code so the text scan can refuse a figure
#: attributed to a currency other than the claim's own currency.
_MONEY_TOKEN: Final[re.Pattern[str]] = re.compile(
    r"(?:[$€£¥]\s?-?\d[\d,]*(?:\.\d+)?)"
    r"|(?:\b(?P<code>[A-Z]{3})\s?-?\d[\d,]*(?:\.\d+)?)"
)
#: A percentage-point token.  This is a *difference* of two percentages, not
#: a percentage level, so it may only match a cited difference cell.
_PERCENT_POINT_TOKEN: Final[re.Pattern[str]] = re.compile(
    r"-?\d[\d,]*(?:\.\d+)?\s*(?:percentage\s+points?)\b",
    re.IGNORECASE,
)
#: A percentage token, including the word form used in narrative prose.
_PERCENT_TOKEN: Final[re.Pattern[str]] = re.compile(
    r"-?\d[\d,]*(?:\.\d+)?\s*(?:%|percent\b)",
    re.IGNORECASE,
)
#: The numeric part of a monetary or percentage token.
_NUMBER: Final[re.Pattern[str]] = re.compile(r"-?\d[\d,]*(?:\.\d+)?")

#: Module-private seal proving a verification result came from this verifier.
_RESULT_SEAL: Final[object] = object()


@dataclass(frozen=True, slots=True)
class _ScanToken:
    """One numeric figure found by the deterministic text scan.

    ``currency`` is the ISO code the prose attributed the figure to, when the
    token named one.  ``percentage_points`` marks a difference-of-percentages
    figure, which must not be mistaken for a percentage level.
    """

    value: Decimal
    kind: UnitKind
    currency: str | None = None
    percentage_points: bool = False


def _decimal_of(token: str) -> Decimal | None:
    """Parse the numeric part of a text token, or return ``None``."""
    match = _NUMBER.search(token)
    if match is None:
        return None
    try:
        value = Decimal(match.group(0).replace(",", ""))
    except InvalidOperation:
        return None
    if not value.is_finite():
        return None
    return value


def _overlaps(span: tuple[int, int], spans: Iterable[tuple[int, int]]) -> bool:
    """Return whether ``span`` overlaps any span in ``spans``."""
    start, end = span
    return any(other_start < end and start < other_end for other_start, other_end in spans)


def _numeric_tokens(text: str) -> tuple[_ScanToken, ...]:
    """Return every monetary and percentage token in ``text``.

    The scan is a deterministic lexical check, not a semantic reading of the
    sentence.  Percentage-point spans take precedence over percentage spans,
    and both take precedence over monetary spans, so one figure is classified
    exactly once.
    """
    tokens: list[_ScanToken] = []
    point_spans: list[tuple[int, int]] = []
    for match in _PERCENT_POINT_TOKEN.finditer(text):
        value = _decimal_of(match.group(0))
        if value is not None:
            tokens.append(_ScanToken(value, UnitKind.PERCENT, percentage_points=True))
            point_spans.append(match.span())
    percent_spans: list[tuple[int, int]] = []
    for match in _PERCENT_TOKEN.finditer(text):
        if _overlaps(match.span(), point_spans):
            continue
        value = _decimal_of(match.group(0))
        if value is not None:
            tokens.append(_ScanToken(value, UnitKind.PERCENT))
            percent_spans.append(match.span())
    for match in _MONEY_TOKEN.finditer(text):
        if _overlaps(match.span(), point_spans) or _overlaps(match.span(), percent_spans):
            continue
        value = _decimal_of(match.group(0))
        if value is not None:
            tokens.append(_ScanToken(value, UnitKind.CURRENCY, currency=match.group("code")))
    return tuple(tokens)


def _contains_money_or_percentage(text: str) -> bool:
    """Return whether the text contains a monetary or percentage figure."""
    return bool(_numeric_tokens(text))


@dataclass(frozen=True, slots=True)
class Verdict:
    """The verification outcome of one claim.

    ``reasons`` is ordered by the verification pipeline (evidence, identity,
    value, text) and contains every documented mismatch found; ``reason``
    is the first one, the code the ledger records.
    """

    claim_id: str
    claim_type: ClaimType | None
    status: ClaimStatus
    reasons: tuple[ReasonCode, ...]
    snapshot_id: str
    fact_pack_digest: str
    registry_version: str
    review_reason: str | None = None

    @property
    def reason(self) -> ReasonCode | None:
        """Return the first reason code, or ``None`` for a verified claim."""
        return self.reasons[0] if self.reasons else None

    @property
    def is_verified(self) -> bool:
        """Return whether the claim is machine-verified."""
        return self.status is ClaimStatus.VERIFIED


@dataclass(frozen=True, slots=True)
class VerificationResult:
    """All verdicts for one verification run, in input order."""

    verdicts: tuple[Verdict, ...]
    snapshot_id: str
    fact_pack_digest: str
    registry_version: str
    #: Digest of each verified claim payload, so the ledger can refuse a
    #: genuine verdict paired with a mutated claim of the same id.
    claim_digests: tuple[tuple[str, str], ...] = ()
    #: Whether the run was produced against an authenticated fact pack.
    fact_pack_authenticated: bool = False
    #: Capability seal set only by the verifier's result factory.
    _result_seal: object | None = field(default=None, repr=False, compare=False)

    @property
    def is_authenticated(self) -> bool:
        """Return whether the verifier produced this result for a trusted pack."""
        return self._result_seal is _RESULT_SEAL and self.fact_pack_authenticated

    @property
    def verified_count(self) -> int:
        """Return the number of claims whose status is exactly ``verified``."""
        return sum(1 for verdict in self.verdicts if verdict.status is ClaimStatus.VERIFIED)

    def by_claim(self, claim_id: str) -> Verdict | None:
        """Return the verdict of one claim, or ``None``."""
        for verdict in self.verdicts:
            if verdict.claim_id == claim_id:
                return verdict
        return None


def claim_digest(claim: FinancialClaim) -> str:
    """Return a deterministic digest of the complete typed claim payload.

    A verification result is bound to these digests, so a caller cannot pair
    a genuine verdict with a mutated claim of the same id.
    """
    return sha256_hexdigest(
        canonical_json_bytes(
            {
                "claim_id": claim.claim_id,
                "claim_type": claim.claim_type.value,
                "text": claim.text,
                "value": canonical_decimal(claim.value),
                "metric_identity": claim.identity.metric_identity,
                "account": claim.identity.account_id,
                "period": claim.identity.period,
                "currency": claim.identity.currency,
                "unit_kind": claim.identity.unit.kind.value,
                "unit_scale": claim.identity.unit.scale,
                "comparison_basis": claim.identity.comparison_basis.value,
                "direction": claim.identity.direction.value,
                "cell_ids": list(claim.evidence.cell_ids),
                "row_ids": list(claim.evidence.row_ids),
            }
        )
    )


def _claim_digest_map(
    claims: Sequence[FinancialClaim],
) -> tuple[tuple[str, str], ...]:
    """Return ``(claim_id, digest)`` pairs in input order."""
    return tuple((claim.claim_id, claim_digest(claim)) for claim in claims)


def _dedupe(reasons: Iterable[ReasonCode]) -> tuple[ReasonCode, ...]:
    """Return reason codes without duplicates, preserving pipeline order."""
    seen: set[ReasonCode] = set()
    result: list[ReasonCode] = []
    for reason in reasons:
        if reason not in seen:
            seen.add(reason)
            result.append(reason)
    return tuple(result)


def _text_reasons(claim: FinancialClaim, cells: Sequence[FactCell]) -> list[ReasonCode]:
    """Check every numeric token in the claim text against cited cells.

    AC-6.3 is a deterministic lexical scan.  A token is accepted only when it
    equals the claim's value or one of the cited cells' values under the same
    tolerance table.  A correct typed value accompanied by an extra,
    misleading figure is therefore unsupported, not silently verified.

    Three boundaries the lexical scan *can* enforce are enforced here:

    * a figure the prose attributes to another ISO currency is
      ``currency_mismatch`` even when the number matches;
    * a percentage-point figure is a difference, so it only matches a cited
      difference cell — otherwise ``unit_mismatch``;
    * a percentage level never matches a money cell and vice versa.

    The scan deliberately does not attempt to understand direction, period or
    causal prose.  Such text is never rendered as a verified statement; the
    report renders verified facts from the typed claim and its kernel cell.
    """
    tokens = _numeric_tokens(claim.text)
    if not tokens:
        return []
    allowed_money: list[Decimal] = [claim.value]
    allowed_percent: list[Decimal] = []
    difference_values: list[Decimal] = []
    for cell in cells:
        if cell.value is None:
            continue
        if cell.unit.kind is UnitKind.PERCENT or cell.unit.kind is UnitKind.RATIO:
            allowed_percent.append(cell.value)
        else:
            allowed_money.append(cell.value)
        if cell.metric_identity.endswith(":difference"):
            difference_values.append(cell.value)
    if claim.identity.unit.kind is UnitKind.PERCENT:
        allowed_percent.append(claim.value)
    else:
        allowed_money.append(claim.value)
    for token in tokens:
        if token.currency is not None and token.currency != claim.identity.currency:
            return [ReasonCode.CURRENCY_MISMATCH]
        if token.percentage_points:
            if not difference_values:
                return [ReasonCode.UNIT_MISMATCH]
            candidates = (token.value, token.value.scaleb(-2))
            if not any(
                abs(exact_difference(candidate, allowed)) <= PERCENTAGE_TOLERANCE
                for candidate in candidates
                for allowed in (*difference_values, claim.value)
            ):
                return [ReasonCode.UNCITED_NUMBER]
            continue
        if token.kind is UnitKind.PERCENT:
            # A prose percentage can be written either as a ratio (0.2) or
            # as percentage points (20).  Both denote the same ratio; no other
            # value is accepted.
            candidates = (token.value, token.value.scaleb(-2))
            if claim.identity.unit.kind is UnitKind.PERCENT and any(
                abs(exact_difference(candidate, claim.value)) <= PERCENTAGE_TOLERANCE
                for candidate in candidates
            ):
                continue
            if any(
                abs(exact_difference(candidate, allowed)) <= PERCENTAGE_TOLERANCE
                for candidate in candidates
                for allowed in allowed_percent
            ):
                continue
            return [ReasonCode.UNCITED_NUMBER]
        if not any(token.value == candidate for candidate in allowed_money):
            return [ReasonCode.UNCITED_NUMBER]
    return []


def _identity_reasons(claim: FinancialClaim, cell: FactCell) -> list[ReasonCode]:
    """Compare every identity field, in the documented order (AC-6.8)."""
    claim_identity: ComparisonIdentity = claim.identity
    cell_identity = cell.identity
    reasons: list[ReasonCode] = []
    if claim_identity.metric_identity != cell_identity.metric_identity:
        reasons.append(ReasonCode.METRIC_MISMATCH)
    if claim_identity.account_id != cell_identity.account_id:
        reasons.append(ReasonCode.ACCOUNT_MISMATCH)
    if claim_identity.period != cell_identity.period:
        reasons.append(ReasonCode.PERIOD_MISMATCH)
    if claim_identity.currency != cell_identity.currency:
        reasons.append(ReasonCode.CURRENCY_MISMATCH)
    if claim_identity.unit != cell_identity.unit:
        reasons.append(ReasonCode.UNIT_MISMATCH)
    if claim_identity.comparison_basis != cell_identity.comparison_basis:
        reasons.append(ReasonCode.BASIS_MISMATCH)
    if claim_identity.direction != cell_identity.direction:
        reasons.append(ReasonCode.DIRECTION_MISMATCH)
    return reasons


def _value_matches(claim: FinancialClaim, cell: FactCell) -> bool:
    """Apply the single tolerance table to a claim and a cell value.

    Money, ratio and count are exact.  A percentage is compared as an
    unrounded ratio with a tolerance of 0.1 percentage points.  The caller
    has already proved that the unit kinds are equal, so the claim's unit
    kind selects the rule for both sides (PRD §7.4).
    """
    if cell.value is None:
        return False
    if claim.identity.unit.kind is UnitKind.PERCENT:
        return abs(exact_difference(claim.value, cell.value)) <= PERCENTAGE_TOLERANCE
    return claim.value == cell.value


def _verdict(
    claim: FinancialClaim,
    status: ClaimStatus,
    reasons: Iterable[ReasonCode],
    fact_pack: FactPack,
    registry_version: str,
) -> Verdict:
    """Build one verdict from a status and an ordered reason set."""
    return Verdict(
        claim_id=claim.claim_id,
        claim_type=claim.claim_type,
        status=status,
        reasons=_dedupe(reasons),
        snapshot_id=fact_pack.snapshot_id,
        fact_pack_digest=fact_pack.digest,
        registry_version=registry_version,
    )


def verify_claim(
    claim: FinancialClaim,
    fact_pack: FactPack,
    *,
    registry_version: str,
) -> Verdict:
    """Verify one typed claim against an immutable fact pack (AC-6.1-6.9).

    The stages run in the documented order: statement class, evidence
    resolution, identity checks, value comparison, text scan.  A tolerance
    is applied only at the value stage and never across an identity
    mismatch.
    """
    if claim.claim_type is not ClaimType.FACT:
        return _verdict(
            claim,
            ClaimStatus.UNVERIFIABLE,
            (ReasonCode.NOT_MACHINE_VERIFIABLE,),
            fact_pack,
            registry_version,
        )

    if claim.evidence.is_empty:
        if _contains_money_or_percentage(claim.text):
            return _verdict(
                claim,
                ClaimStatus.UNSUPPORTED,
                (ReasonCode.UNCITED_NUMBER,),
                fact_pack,
                registry_version,
            )
        return _verdict(
            claim,
            ClaimStatus.UNVERIFIABLE,
            (ReasonCode.NOT_MACHINE_VERIFIABLE,),
            fact_pack,
            registry_version,
        )

    evidence_reasons: list[ReasonCode] = []
    cells: list[FactCell] = []
    seen_cells: set[str] = set()
    for cell_id in claim.evidence.cell_ids:
        cell = fact_pack.cell(cell_id)
        if cell is None:
            evidence_reasons.append(ReasonCode.UNKNOWN_CELL_ID)
            continue
        if cell_id not in seen_cells:
            seen_cells.add(cell_id)
            cells.append(cell)
    if fact_pack.has_bound_evidence and cells:
        # A source row is evidence for *this* fact only when the lineage of
        # one of the cited cells contains it.  A row that is merely present
        # somewhere in the pack (another cell, another account, an older
        # import) is unrelated and must not decorate the claim.
        allowed_rows: set[str] = set()
        for cell in cells:
            allowed_rows.update(fact_pack.rows_for_cell(cell.cell_key))
        for row_id in claim.evidence.row_ids:
            if row_id not in allowed_rows:
                evidence_reasons.append(ReasonCode.UNKNOWN_ROW_ID)
    else:
        for row_id in claim.evidence.row_ids:
            if not fact_pack.has_row(row_id):
                evidence_reasons.append(ReasonCode.UNKNOWN_ROW_ID)
    if evidence_reasons:
        return _verdict(
            claim,
            ClaimStatus.UNSUPPORTED,
            evidence_reasons,
            fact_pack,
            registry_version,
        )

    if not cells:
        # Row evidence proves provenance but cannot check a numeric value.
        return _verdict(
            claim,
            ClaimStatus.UNVERIFIABLE,
            (ReasonCode.NOT_MACHINE_VERIFIABLE,),
            fact_pack,
            registry_version,
        )

    identity_reasons: list[ReasonCode] = []
    for cell in cells:
        identity_reasons.extend(_identity_reasons(claim, cell))
    if identity_reasons:
        return _verdict(
            claim,
            ClaimStatus.UNSUPPORTED,
            identity_reasons,
            fact_pack,
            registry_version,
        )

    if not all(_value_matches(claim, cell) for cell in cells):
        if any(cell.value is not None for cell in cells):
            return _verdict(
                claim,
                ClaimStatus.UNSUPPORTED,
                (ReasonCode.VALUE_MISMATCH,),
                fact_pack,
                registry_version,
            )
        return _verdict(
            claim,
            ClaimStatus.UNVERIFIABLE,
            (ReasonCode.NOT_MACHINE_VERIFIABLE,),
            fact_pack,
            registry_version,
        )

    if any(cell.value is None for cell in cells):
        return _verdict(
            claim,
            ClaimStatus.UNVERIFIABLE,
            (ReasonCode.NOT_MACHINE_VERIFIABLE,),
            fact_pack,
            registry_version,
        )

    text_reasons = _text_reasons(claim, cells)
    if text_reasons:
        return _verdict(
            claim,
            ClaimStatus.UNSUPPORTED,
            text_reasons,
            fact_pack,
            registry_version,
        )

    return _verdict(claim, ClaimStatus.VERIFIED, (), fact_pack, registry_version)


def _require_authenticated_pack(fact_pack: FactPack) -> None:
    """Refuse an unauthenticated or legacy fact pack on the production path."""
    if not fact_pack.is_authenticated:
        raise VerificationError(
            "production verification requires a fact pack built by "
            "fact_pack_from_snapshot or fact_pack_from_kernel; a caller-built "
            "pack (or a caller-supplied digest) is not proof of authenticity"
        )
    if not fact_pack.has_bound_evidence:
        raise VerificationError(
            "production verification requires per-cell evidence lineage; a legacy "
            "shared-row-set pack is not an alternative verification route"
        )


def verify_claim_authenticated(
    claim: FinancialClaim,
    fact_pack: FactPack,
    *,
    registry_version: str,
) -> Verdict:
    """Verify one claim against a trusted pack (production entry point).

    Raises:
        VerificationError: the pack was built by a caller rather than by the
            trusted snapshot or kernel builder.
    """
    _require_authenticated_pack(fact_pack)
    return verify_claim(claim, fact_pack, registry_version=registry_version)


def _result(
    verdicts: tuple[Verdict, ...],
    fact_pack: FactPack,
    registry_version: str,
    claims: Sequence[FinancialClaim] = (),
) -> VerificationResult:
    """Seal a verification result produced by this module."""
    return VerificationResult(
        verdicts=verdicts,
        snapshot_id=fact_pack.snapshot_id,
        fact_pack_digest=fact_pack.digest,
        registry_version=registry_version,
        claim_digests=_claim_digest_map(claims),
        fact_pack_authenticated=fact_pack.is_authenticated,
        _result_seal=_RESULT_SEAL,
    )


def verify_claims(
    claims: Sequence[FinancialClaim],
    fact_pack: FactPack,
    *,
    registry_version: str,
) -> VerificationResult:
    """Verify typed claims, preserving input order (AC-6.4)."""
    verdicts = tuple(
        verify_claim(claim, fact_pack, registry_version=registry_version) for claim in claims
    )
    return _result(verdicts, fact_pack, registry_version, claims)


def verify_claims_authenticated(
    claims: Sequence[FinancialClaim],
    fact_pack: FactPack,
    *,
    registry_version: str,
) -> VerificationResult:
    """Verify claims against a trusted pack (production entry point).

    Raises:
        VerificationError: the pack is caller-built, unsealed or legacy.
    """
    _require_authenticated_pack(fact_pack)
    return verify_claims(claims, fact_pack, registry_version=registry_version)


def verify_claim_payloads(
    payloads: Sequence[Mapping[str, object] | FinancialClaim],
    fact_pack: FactPack,
    *,
    registry_version: str,
) -> VerificationResult:
    """Verify untrusted claim payloads, applying the schema gate first.

    A payload that fails the schema gate yields a verdict rather than an
    exception: ``incomplete_claim``/``unknown_claim_type`` are
    ``unsupported``; ``not_machine_verifiable`` is ``unverifiable``.  Such a
    claim never reaches narrative generation.
    """
    verdicts: list[Verdict] = []
    for payload in payloads:
        if isinstance(payload, FinancialClaim):
            verdicts.append(verify_claim(payload, fact_pack, registry_version=registry_version))
            continue
        claim_id = payload.get("claim_id")
        safe_id = claim_id if isinstance(claim_id, str) and claim_id else "<invalid>"
        try:
            claim = parse_claim(payload)
        except ClaimSchemaError as error:
            status = (
                ClaimStatus.UNVERIFIABLE
                if error.reason is ReasonCode.NOT_MACHINE_VERIFIABLE
                else ClaimStatus.UNSUPPORTED
            )
            verdicts.append(
                Verdict(
                    claim_id=safe_id,
                    claim_type=None,
                    status=status,
                    reasons=(error.reason,),
                    snapshot_id=fact_pack.snapshot_id,
                    fact_pack_digest=fact_pack.digest,
                    registry_version=registry_version,
                )
            )
            continue
        verdicts.append(verify_claim(claim, fact_pack, registry_version=registry_version))
    return _result(tuple(verdicts), fact_pack, registry_version)


def verify_claim_payloads_authenticated(
    payloads: Sequence[Mapping[str, object] | FinancialClaim],
    fact_pack: FactPack,
    *,
    registry_version: str,
) -> VerificationResult:
    """Verify untrusted payloads against a trusted pack (production entry point).

    Raises:
        VerificationError: the pack is caller-built, unsealed or legacy.
    """
    _require_authenticated_pack(fact_pack)
    return verify_claim_payloads(payloads, fact_pack, registry_version=registry_version)
