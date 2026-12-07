"""Deterministic, independent claim verification (milestones B6.1-B6.2).

The package owns the typed claim schema, comparison identity, evidence
references, trusted fact-pack construction, verdicts, the durable claim
ledger and reviewer-status closure.  It imports ``domain`` and the read
model of ``data``/``kernel`` only to authenticate snapshots; it never
imports the agent (ARCHITECTURE.md rule R4).  It never calls a model; a
numeric verdict is a pure function of the claim, the authoritative fact
pack and the verification version (AC-6.4).
"""

from __future__ import annotations

from finagentos.verify.claims import (
    ClaimType,
    ComparisonBasis,
    ComparisonIdentity,
    Direction,
    Evidence,
    FinancialClaim,
    Unit,
    UnitKind,
    parse_claim,
)
from finagentos.verify.errors import (
    ClaimSchemaError,
    FactPackError,
    LedgerError,
    ReviewError,
    VerificationError,
)
from finagentos.verify.fact_pack import (
    PERCENTAGE_TOLERANCE,
    FactCell,
    FactPack,
    FactPackProvenance,
)
from finagentos.verify.fact_pack_builder import fact_pack_from_kernel, fact_pack_from_snapshot
from finagentos.verify.ledger import ClaimLedger, LedgerEntry, ReviewAction
from finagentos.verify.reasons import ReasonCode
from finagentos.verify.review import ReviewDecision, ReviewOutcome, apply_review
from finagentos.verify.verifier import (
    ClaimStatus,
    Verdict,
    VerificationResult,
    claim_digest,
    verify_claim,
    verify_claim_authenticated,
    verify_claim_payloads,
    verify_claims,
    verify_claims_authenticated,
)

__all__ = [
    "PERCENTAGE_TOLERANCE",
    "ClaimLedger",
    "ClaimSchemaError",
    "ClaimStatus",
    "ClaimType",
    "ComparisonBasis",
    "ComparisonIdentity",
    "Direction",
    "Evidence",
    "FactCell",
    "FactPack",
    "FactPackError",
    "FactPackProvenance",
    "FinancialClaim",
    "LedgerEntry",
    "LedgerError",
    "ReasonCode",
    "ReviewAction",
    "ReviewDecision",
    "ReviewError",
    "ReviewOutcome",
    "Unit",
    "UnitKind",
    "Verdict",
    "VerificationError",
    "VerificationResult",
    "apply_review",
    "claim_digest",
    "fact_pack_from_kernel",
    "fact_pack_from_snapshot",
    "parse_claim",
    "verify_claim",
    "verify_claim_authenticated",
    "verify_claim_payloads",
    "verify_claims",
    "verify_claims_authenticated",
]
