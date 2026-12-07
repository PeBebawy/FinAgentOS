"""The durable, append-only claim verification ledger.

The ledger persists the *original* machine verification result and records
reviewer actions as separate append-only rows.  It never updates a claim's
status: ``claim.status`` is always the verifier's output (``verified``,
``unsupported`` or ``unverifiable``), while a reviewer can only append an
annotation or rejection to ``claim_review``.  The effective status is derived
by replaying those rows through :func:`~finagentos.verify.review.apply_review`,
so reviewer input can never manufacture ``verified`` (AC-6.11, AC-18.6).

Storage uses the existing workspace architecture: the claim row and its
change-log entry are written in one transaction, and the schema refuses
updates and deletes on both ledger tables.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass

from finagentos.data.reader import WorkspaceReader
from finagentos.data.records import ClaimRecord, ClaimReviewRecord
from finagentos.data.workspace import Workspace
from finagentos.data.writer import WorkspaceWriter
from finagentos.verify.claims import ClaimType, FinancialClaim, parse_claim
from finagentos.verify.errors import ClaimSchemaError, LedgerError, ReviewError
from finagentos.verify.reasons import ReasonCode
from finagentos.verify.review import ReviewDecision, apply_review
from finagentos.verify.verifier import (
    ClaimStatus,
    Verdict,
    VerificationResult,
    claim_digest,
    verify_claims_authenticated,
)

__all__ = ["ClaimLedger", "LedgerEntry", "ReviewAction"]

#: Statuses the verifier may persist.  Reviewer statuses belong to
#: ``claim_review`` and are never an original verification result.
_VERIFIER_STATUSES: frozenset[ClaimStatus] = frozenset(
    {ClaimStatus.VERIFIED, ClaimStatus.UNSUPPORTED, ClaimStatus.UNVERIFIABLE}
)


@dataclass(frozen=True, slots=True)
class ReviewAction:
    """One recorded reviewer action."""

    review_id: str
    reviewer: str
    decision: ReviewDecision
    reason: str
    created_at: str


@dataclass(frozen=True, slots=True)
class LedgerEntry:
    """A durable claim with its original verdict and reviewer history."""

    claim: FinancialClaim
    original_verdict: Verdict
    reviews: tuple[ReviewAction, ...]
    effective_verdict: Verdict
    created_at: str = ""
    model_id: str | None = None
    prompt_version: str | None = None

    @property
    def effective_status(self) -> ClaimStatus:
        """Return the status after replaying every reviewer action."""
        return self.effective_verdict.status


def _typed_payload(claim: FinancialClaim) -> dict[str, object]:
    """Return the canonical typed-claim payload persisted in ``typed_json``."""
    return {
        "claim_id": claim.claim_id,
        "claim_type": claim.claim_type.value,
        "text": claim.text,
        "value": claim.canonical_value,
        "metric_identity": claim.identity.metric_identity,
        "account": claim.identity.account_id,
        "period": claim.identity.period,
        "currency": claim.identity.currency,
        "unit": {"kind": claim.identity.unit.kind.value, "scale": claim.identity.unit.scale},
        "comparison_basis": claim.identity.comparison_basis.value,
        "direction": claim.identity.direction.value,
        "evidence": _evidence_payload(claim),
    }


def _evidence_payload(claim: FinancialClaim) -> dict[str, object]:
    """Return the canonical evidence payload persisted in ``evidence_json``."""
    return {
        "cell_ids": list(claim.evidence.cell_ids),
        "row_ids": list(claim.evidence.row_ids),
    }


def _reasons_of(record: ClaimRecord) -> tuple[ReasonCode, ...]:
    """Return every stored reason code, falling back to ``reason_code``."""
    try:
        raw = json.loads(record.reasons_json)
    except json.JSONDecodeError as error:
        raise LedgerError(f"claim {record.id!r} has malformed reasons_json") from error
    if not isinstance(raw, list) or any(not isinstance(item, str) for item in raw):
        raise LedgerError(f"claim {record.id!r} reasons_json is not a string list")
    try:
        reasons = tuple(ReasonCode(item) for item in raw)
    except ValueError as error:
        raise LedgerError(f"claim {record.id!r} carries an unknown reason code") from error
    if reasons:
        return reasons
    if record.reason_code is None:
        return ()
    try:
        return (ReasonCode(record.reason_code),)
    except ValueError as error:
        raise LedgerError(f"claim {record.id!r} carries an unknown reason code") from error


def _load_claim(record: ClaimRecord) -> FinancialClaim:
    """Reconstruct the typed claim from its canonical stored payload."""
    try:
        raw = json.loads(record.typed_json)
    except json.JSONDecodeError as error:
        raise LedgerError(f"claim {record.id!r} has malformed typed_json") from error
    if not isinstance(raw, dict):
        raise LedgerError(f"claim {record.id!r} typed_json is not an object")
    try:
        return parse_claim(raw)
    except ClaimSchemaError as error:
        raise LedgerError(
            f"claim {record.id!r} typed_json is not a valid claim: {error}"
        ) from error


def _original_verdict(record: ClaimRecord) -> Verdict:
    """Reconstruct the original machine verification result."""
    try:
        status = ClaimStatus(record.status)
    except ValueError as error:
        raise LedgerError(f"claim {record.id!r} has an unknown status") from error
    if status not in _VERIFIER_STATUSES:
        raise LedgerError(
            f"claim {record.id!r} stores reviewer status {status.value!r} as its "
            "original verification result"
        )
    try:
        claim_type = ClaimType(record.claim_type)
    except ValueError as error:
        raise LedgerError(f"claim {record.id!r} has an unknown claim type") from error
    version = record.verification_version or record.tool_registry_version
    if not version:
        raise LedgerError(f"claim {record.id!r} has no verification version")
    if record.fact_pack_digest is None or not record.fact_pack_digest:
        raise LedgerError(f"claim {record.id!r} has no fact-pack digest")
    return Verdict(
        claim_id=record.id,
        claim_type=claim_type,
        status=status,
        reasons=_reasons_of(record),
        snapshot_id=record.snapshot_id,
        fact_pack_digest=record.fact_pack_digest,
        registry_version=version,
    )


def _review_action(record: ClaimReviewRecord) -> ReviewAction:
    """Convert a stored review row into a review action."""
    try:
        decision = ReviewDecision(record.decision)
    except ValueError as error:
        raise LedgerError(
            f"review {record.id!r} carries an unknown decision {record.decision!r}"
        ) from error
    return ReviewAction(
        review_id=record.id,
        reviewer=record.reviewer,
        decision=decision,
        reason=record.reason,
        created_at=record.created_at,
    )


def _entry_from_records(
    claim_record: ClaimRecord, review_records: Sequence[ClaimReviewRecord]
) -> LedgerEntry:
    """Replay reviewer actions over the immutable original verdict."""
    claim = _load_claim(claim_record)
    original = _original_verdict(claim_record)
    current = original
    actions: list[ReviewAction] = []
    for review_record in review_records:
        action = _review_action(review_record)
        try:
            current = apply_review(current, action.decision, action.reason).verdict
        except ReviewError as error:
            raise LedgerError(
                f"review {action.review_id!r} cannot be applied to claim "
                f"{claim_record.id!r}: {error}"
            ) from error
        actions.append(action)
    return LedgerEntry(
        claim=claim,
        original_verdict=original,
        reviews=tuple(actions),
        effective_verdict=current,
        created_at=claim_record.created_at,
        model_id=claim_record.model_id,
        prompt_version=claim_record.prompt_version,
    )


class ClaimLedger:
    """Append-only persistence for claim verification and reviewer actions."""

    def __init__(self, workspace: Workspace) -> None:
        """Bind the ledger to one open workspace."""
        self._reader = WorkspaceReader(workspace)
        self._writer = WorkspaceWriter(workspace)

    def record_verified_run(
        self,
        claims: Sequence[FinancialClaim],
        fact_pack: object,
        *,
        registry_version: str,
        actor: str,
        now: str,
        model_id: str | None = None,
        prompt_version: str | None = None,
    ) -> tuple[LedgerEntry, ...]:
        """Verify claims against a trusted pack and persist the result.

        This is the production ledger entry point: the verification result is
        produced here from the authenticated pack rather than accepted from a
        caller.  A caller-built pack is refused by the verifier.
        """
        from finagentos.verify.fact_pack import FactPack

        if not isinstance(fact_pack, FactPack):
            raise LedgerError("a verified run requires a FactPack")
        result = verify_claims_authenticated(claims, fact_pack, registry_version=registry_version)
        return self.record_verification(
            claims,
            result,
            actor=actor,
            now=now,
            model_id=model_id,
            prompt_version=prompt_version,
        )

    def record_verification(
        self,
        claims: Sequence[FinancialClaim],
        result: VerificationResult,
        *,
        actor: str,
        now: str,
        model_id: str | None = None,
        prompt_version: str | None = None,
    ) -> tuple[LedgerEntry, ...]:
        """Persist claims and their original verdicts atomically.

        All claims of one verification run are written in a single
        transaction: a failure leaves neither a claim nor a change-log entry
        behind.  The verifier status is stored verbatim; reviewer statuses
        are refused here.  The result must have been sealed by the verifier
        and produced against an authenticated fact pack.
        """
        if not isinstance(result, VerificationResult) or not result.is_authenticated:
            raise LedgerError(
                "a verification result must be produced by the verifier against an "
                "authenticated fact pack; a caller-manufactured verified result is refused"
            )
        if len(claims) != len(result.verdicts):
            raise LedgerError("verification result does not cover every claim")
        claim_ids = [claim.claim_id for claim in claims]
        if len(set(claim_ids)) != len(claim_ids):
            raise LedgerError("a verification run cannot persist duplicate claim ids")
        verdicts = {verdict.claim_id: verdict for verdict in result.verdicts}
        if set(verdicts) != set(claim_ids):
            raise LedgerError("verification result claim ids do not match the claims")

        with self._writer.transaction():
            for claim in claims:
                verdict = verdicts[claim.claim_id]
                self._validate_verdict(claim, verdict, result)
                self._writer.append_claim(
                    claim_id=claim.claim_id,
                    snapshot_id=verdict.snapshot_id,
                    claim_type=claim.claim_type.value,
                    text=claim.text,
                    typed=_typed_payload(claim),
                    evidence=_evidence_payload(claim),
                    status=verdict.status.value,
                    reasons=[reason.value for reason in verdict.reasons],
                    fact_pack_digest=verdict.fact_pack_digest,
                    verification_version=verdict.registry_version,
                    actor=actor,
                    now=now,
                    model_id=model_id,
                    prompt_version=prompt_version,
                )
        return tuple(self.entry(claim.claim_id) for claim in claims)

    def record_review(
        self,
        claim_id: str,
        decision: ReviewDecision,
        reason: str,
        *,
        review_id: str,
        reviewer: str,
        actor: str,
        now: str,
    ) -> LedgerEntry:
        """Append one reviewer action and return the replayed ledger entry.

        The original verification row is never updated.  ``apply_review`` is
        the only transition function, so the action can produce only
        ``human-annotated`` or ``rejected`` — never ``verified``.
        """
        entry = self.entry(claim_id)
        try:
            apply_review(entry.effective_verdict, decision, reason)
        except ReviewError as error:
            raise LedgerError(f"review cannot be applied to claim {claim_id!r}: {error}") from error
        self._writer.append_claim_review(
            review_id=review_id,
            claim_id=claim_id,
            reviewer=reviewer,
            decision=decision.value,
            reason=reason,
            actor=actor,
            now=now,
        )
        return self.entry(claim_id)

    def entries(self) -> tuple[LedgerEntry, ...]:
        """Return every durable claim in append order."""
        return tuple(self._entry(record) for record in self._reader.claims())

    def entry(self, claim_id: str) -> LedgerEntry:
        """Return one durable ledger entry.

        Raises:
            LedgerError: the claim does not exist or its stored data is
                internally inconsistent.
        """
        record = self._reader.claim(claim_id)
        if record is None:
            raise LedgerError(f"unknown claim {claim_id!r}")
        return self._entry(record)

    def _entry(self, record: ClaimRecord) -> LedgerEntry:
        """Build one entry from its storage rows."""
        return _entry_from_records(record, self._reader.claim_reviews(record.id))

    def _validate_verdict(
        self, claim: FinancialClaim, verdict: Verdict, result: VerificationResult
    ) -> None:
        """Refuse a verdict that does not match its claim or verification run."""
        if verdict.claim_id != claim.claim_id:
            raise LedgerError(
                f"verdict {verdict.claim_id!r} does not describe claim {claim.claim_id!r}"
            )
        if verdict.status not in _VERIFIER_STATUSES:
            raise LedgerError(
                f"claim {claim.claim_id!r} cannot persist reviewer status "
                f"{verdict.status.value!r} as an original verification result"
            )
        if verdict.snapshot_id != result.snapshot_id:
            raise LedgerError("verdict snapshot id differs from the verification run")
        if verdict.fact_pack_digest != result.fact_pack_digest:
            raise LedgerError("verdict fact-pack digest differs from the verification run")
        if verdict.registry_version != result.registry_version:
            raise LedgerError("verdict verification version differs from the run")
        digests = dict(result.claim_digests)
        if digests.get(claim.claim_id) != claim_digest(claim):
            raise LedgerError(
                f"claim {claim.claim_id!r} differs from the payload this verification "
                "result was produced for"
            )
