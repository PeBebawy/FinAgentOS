"""B15 audit intelligence: deterministic controls, findings and evidence packs.

The package is read-only over an authoritative snapshot.  It contributes no
financial arithmetic of its own — every amount it cites comes from the kernel
— and it never writes to a workspace, a snapshot or a source row.
"""

from __future__ import annotations

from finagentos.audit.controls import (
    CONTROL_DEFINITIONS,
    AuditControlResult,
    AuditFinding,
    AuditReport,
    ControlDefinition,
    ControlStatus,
    FindingClass,
    run_controls,
)
from finagentos.audit.evidence import evidence_pack, evidence_pack_markdown

__all__ = [
    "CONTROL_DEFINITIONS",
    "AuditControlResult",
    "AuditFinding",
    "AuditReport",
    "ControlDefinition",
    "ControlStatus",
    "FindingClass",
    "evidence_pack",
    "evidence_pack_markdown",
    "run_controls",
]
