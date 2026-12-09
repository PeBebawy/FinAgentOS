"""The eight documented financial tools (B10.2).

Each handler is a thin adapter: it validates nothing itself (the registry
does that), calls one method on the bound, read-only financial context and
returns already-canonical data.  No handler computes a financial value, and
none can write, open a file or reach the network.  ``verify_claim`` delegates
to the independent verifier with the authenticated fact pack; a model-supplied
claim, value or digest never becomes trusted by being submitted.
"""

from __future__ import annotations

from collections.abc import Mapping

from finagentos.agent.context import FinancialContext
from finagentos.agent.errors import ToolExecutionError
from finagentos.agent.registry import ToolServices, ToolSpec
from finagentos.verify.claims import parse_claim
from finagentos.verify.errors import ClaimSchemaError, VerificationError
from finagentos.verify.verifier import verify_claim_authenticated

__all__ = ["build_specs"]

_PERIOD_PATTERN = r"^\d{4}-(0[1-9]|1[0-2])$"
_IDENTIFIER_PATTERN = r"^[A-Za-z0-9_.:-]{1,120}$"

_PERIOD = {
    "type": "string",
    "pattern": _PERIOD_PATTERN,
    "maxLength": 7,
    "description": "Reporting period as YYYY-MM; defaults to the bound period.",
}


def _period(arguments: Mapping[str, object], context: FinancialContext) -> str:
    """Return the requested period or the session's bound period."""
    value = arguments.get("period")
    if value is None:
        return context.period
    return str(value)


def _get_pnl(arguments: Mapping[str, object], services: ToolServices) -> dict[str, object]:
    """Return authoritative P&L lines, preserving unavailable values."""
    section = arguments.get("section")
    return services.context.pnl(
        _period(arguments, services.context),
        section=None if section is None else str(section),
    )


def _get_budget_variance(
    arguments: Mapping[str, object], services: ToolServices
) -> dict[str, object]:
    """Return exact actual-vs-budget variance lines."""
    account = arguments.get("account")
    threshold = arguments.get("min_abs")
    return services.context.budget_variance(
        _period(arguments, services.context),
        account=None if account is None else str(account),
        min_abs=None if threshold is None else str(threshold),
    )


def _get_cost_drivers(arguments: Mapping[str, object], services: ToolServices) -> dict[str, object]:
    """Return the deterministic contribution ranking."""
    account = arguments.get("account")
    threshold = arguments.get("threshold")
    top_n = arguments.get("top_n")
    return services.context.cost_drivers(
        _period(arguments, services.context),
        account=None if account is None else str(account),
        threshold=None if threshold is None else str(threshold),
        top_n=None if top_n is None else int(str(top_n)),
    )


def _get_variance_decomposition(
    arguments: Mapping[str, object], services: ToolServices
) -> dict[str, object]:
    """Return rate/volume decomposition for one account."""
    return services.context.decomposition(
        _period(arguments, services.context), account=str(arguments["account"])
    )


def _compare_periods(arguments: Mapping[str, object], services: ToolServices) -> dict[str, object]:
    """Return an explicit, identity-checked period comparison."""
    return services.context.compare_periods(
        metric=str(arguments["metric"]),
        period=_period(arguments, services.context),
        basis=str(arguments["basis"]),
        prior_period=str(arguments["prior_period"]),
    )


def _get_data_quality(arguments: Mapping[str, object], services: ToolServices) -> dict[str, object]:
    """Return recorded data-quality counts, warnings and limitations."""
    return services.context.data_quality(_period(arguments, services.context))


def _get_source_evidence(
    arguments: Mapping[str, object], services: ToolServices
) -> dict[str, object]:
    """Return bounded lineage and source-row evidence for one fact."""
    cell_key = arguments.get("cell_key")
    contribution_id = arguments.get("contribution_id")
    if (cell_key is None) == (contribution_id is None):
        raise ToolExecutionError(
            "provide exactly one of cell_key or contribution_id",
            code="E_TOOL_INVALID_ARGUMENTS",
        )
    return services.context.source_evidence(
        cell_key=None if cell_key is None else str(cell_key),
        contribution_id=None if contribution_id is None else str(contribution_id),
    )


def _window_summary(arguments: Mapping[str, object], services: ToolServices) -> dict[str, object]:
    """Return one authenticated multi-period result of the bound period."""
    return services.context.window_summary(
        metric=str(arguments["metric"]), window=str(arguments["window"])
    )


def _verify_claim(arguments: Mapping[str, object], services: ToolServices) -> dict[str, object]:
    """Verify one typed claim against the authenticated fact pack.

    A malformed claim is refused as data, never coerced into a financial
    value and never marked verified.
    """
    raw = arguments.get("claim")
    if not isinstance(raw, Mapping):
        raise ToolExecutionError("claim must be an object", code="E_TOOL_INVALID_ARGUMENTS")
    payload = dict(raw)
    if len(str(payload)) > 16 * 1024:
        raise ToolExecutionError("claim payload is too large", code="E_TOOL_INVALID_ARGUMENTS")
    try:
        claim = parse_claim(payload)
        verdict = verify_claim_authenticated(
            claim, services.fact_pack, registry_version=services.verification_version
        )
    except ClaimSchemaError as error:
        return {
            "claim_id": str(payload.get("claim_id", ""))[:120],
            "status": "rejected",
            "verified": False,
            "independent": True,
            "reasons": [error.reason.value],
            "message": str(error)[:300],
        }
    except VerificationError as error:
        return {
            "claim_id": str(payload.get("claim_id", ""))[:120],
            "status": "rejected",
            "verified": False,
            "independent": True,
            "reasons": ["verification_refused"],
            "message": str(error)[:300],
        }
    return {
        "claim_id": verdict.claim_id,
        "status": verdict.status.value,
        "verified": verdict.is_verified,
        "independent": True,
        "reasons": [reason.value for reason in verdict.reasons],
        "snapshot_id": verdict.snapshot_id,
        "fact_pack_digest": verdict.fact_pack_digest,
        "verification_version": verdict.registry_version,
    }


def build_specs() -> tuple[ToolSpec, ...]:
    """Return the eight documented tool specifications."""
    return (
        ToolSpec(
            name="get_pnl",
            version="1.0.0",
            description=(
                "Authoritative monthly P&L: actual and budget values per line, "
                "unavailable values preserved with their reason. Read-only."
            ),
            input_schema={
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "period": _PERIOD,
                    "section": {
                        "type": "string",
                        "enum": [
                            "all",
                            "revenue",
                            "cogs",
                            "gross_profit",
                            "opex",
                            "operating_result",
                        ],
                        "maxLength": 20,
                    },
                },
                "required": [],
            },
            output_schema="finagentos.pnl.v1",
            handler=_get_pnl,
        ),
        ToolSpec(
            name="get_budget_variance",
            version="1.0.0",
            description=(
                "Exact actual-versus-budget variance lines with favourability, "
                "percentage (or an explicit missing reason) and lineage."
            ),
            input_schema={
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "period": _PERIOD,
                    "account": {
                        "type": "string",
                        "pattern": _IDENTIFIER_PATTERN,
                        "maxLength": 120,
                    },
                    "min_abs": {
                        "type": "decimal",
                        "description": "Optional absolute threshold in currency units.",
                    },
                },
                "required": [],
            },
            output_schema="finagentos.budget_variance.v1",
            handler=_get_budget_variance,
        ),
        ToolSpec(
            name="get_cost_drivers",
            version="1.0.0",
            description=(
                "Deterministic contribution ranking with signed impact, "
                "materiality threshold, reconciled other row and total variance. "
                "Contributions are account variances, not proven causes."
            ),
            input_schema={
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "period": _PERIOD,
                    "account": {
                        "type": "string",
                        "pattern": _IDENTIFIER_PATTERN,
                        "maxLength": 120,
                    },
                    "threshold": {
                        "type": "decimal",
                        "description": "Optional explicit materiality threshold.",
                    },
                    "top_n": {"type": "integer", "minimum": 1, "maximum": 50},
                },
                "required": [],
            },
            output_schema="finagentos.cost_drivers.v1",
            handler=_get_cost_drivers,
        ),
        ToolSpec(
            name="get_variance_decomposition",
            version="1.0.0",
            description=(
                "Supported rate/volume decomposition for one account, with "
                "unexplained variance, rounding residual and driver identity."
            ),
            input_schema={
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "period": _PERIOD,
                    "account": {
                        "type": "string",
                        "pattern": _IDENTIFIER_PATTERN,
                        "maxLength": 120,
                    },
                },
                "required": ["account"],
            },
            output_schema="finagentos.variance_decomposition.v1",
            handler=_get_variance_decomposition,
        ),
        ToolSpec(
            name="compare_periods",
            version="1.0.0",
            description=(
                "Compare one metric across two explicit periods and a documented "
                "basis. Incompatible currencies, mappings or metrics are refused."
            ),
            input_schema={
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "metric": {
                        "type": "string",
                        "pattern": _IDENTIFIER_PATTERN,
                        "maxLength": 120,
                    },
                    "period": _PERIOD,
                    "prior_period": _PERIOD,
                    "basis": {
                        "type": "string",
                        "enum": ["budget_vs_actual", "prior_vs_actual", "actual_vs_actual"],
                        "maxLength": 30,
                    },
                },
                "required": ["metric", "period", "prior_period", "basis"],
            },
            output_schema="finagentos.period_comparison.v1",
            handler=_compare_periods,
        ),
        ToolSpec(
            name="get_data_quality",
            version="1.0.0",
            description=(
                "Recorded data-quality counts, finding reasons and unavailable "
                "financial values for one period. A measured zero is distinct "
                "from unavailable information."
            ),
            input_schema={
                "type": "object",
                "additionalProperties": False,
                "properties": {"period": _PERIOD},
                "required": [],
            },
            output_schema="finagentos.data_quality.v1",
            handler=_get_data_quality,
        ),
        ToolSpec(
            name="get_source_evidence",
            version="1.0.0",
            description=(
                "Bounded lineage and source rows behind one authorised fact: "
                "row ids, account, period, batch, exact amount, source digest and "
                "dimensions. No file contents or database paths."
            ),
            input_schema={
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "cell_key": {
                        "type": "string",
                        "pattern": r"^[A-Za-z0-9_.:-]{1,160}$",
                        "maxLength": 160,
                    },
                    "contribution_id": {
                        "type": "string",
                        "pattern": r"^[A-Za-z0-9_.:-]{1,160}$",
                        "maxLength": 160,
                    },
                },
                "required": [],
            },
            output_schema="finagentos.source_evidence.v1",
            max_payload_bytes=128 * 1024,
            handler=_get_source_evidence,
        ),
        ToolSpec(
            name="get_window_summary",
            version="1.0.0",
            description=(
                "Authenticated multi-period result of the bound period: year to "
                "date, quarter to date or a rolling 3/6/12-month window. Returns "
                "the exact metric identity and fact cells a claim must cite; an "
                "unsupported window returns no value."
            ),
            input_schema={
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "metric": {
                        "type": "string",
                        "enum": [
                            "revenue",
                            "gross_profit",
                            "operating_result",
                            "gross_margin",
                            "operating_margin",
                        ],
                        "maxLength": 30,
                    },
                    "window": {
                        "type": "string",
                        "enum": ["ytd", "qtd", "rolling_3", "rolling_6", "rolling_12"],
                        "maxLength": 15,
                    },
                },
                "required": ["metric", "window"],
            },
            output_schema="finagentos.window_summary.v1",
            handler=_window_summary,
        ),
        ToolSpec(
            name="verify_claim",
            version="1.0.0",
            description=(
                "Independently verify one typed financial claim against the "
                "authenticated fact pack. Only the verifier decides status."
            ),
            input_schema={
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "claim": {
                        "type": "claim",
                        "description": "Documented typed claim payload.",
                    }
                },
                "required": ["claim"],
            },
            output_schema="finagentos.claim_verdict.v1",
            handler=_verify_claim,
        ),
    )
