"""Deterministic offline providers that exercise the evaluation harness.

These providers are *fixtures*, not models.  They exist so the scoring
machinery, the verifier integration and the dataset's expected values can be
tested offline, repeatably, without a single model request.  Each one is
labelled ``fixture`` so a stored evaluation can never be mistaken for a real
model result.

The ``oracle`` fixture is deliberately the only fixture allowed to look at the
fact pack, and it uses it for one thing only: resolving an expected metric
identity to the cell key that the verifier requires as evidence.  The values
it reports come from the dataset (hand-derived), never from the kernel, so a
mismatch between the dataset and the kernel still fails verification.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Final

from finagentos.agent.budget import TokenUsage
from finagentos.agent.providers.base import (
    AssistantTurn,
    ProviderCapabilities,
    ProviderRequest,
    ProviderResponse,
    fingerprint,
)
from finagentos.agent.types import ToolCall
from finagentos.domain.serialization import canonical_json
from finagentos.evaluation.dataset import ExpectedFact, Scenario
from finagentos.verify.fact_pack import FactCell, FactPack

__all__ = [
    "FIXTURE_PROVIDERS",
    "FixtureProvider",
    "FixtureSpec",
    "build_fixture",
    "fixture_factory",
]

_FIXTURE_USAGE: Final[TokenUsage] = TokenUsage(input_tokens=180, output_tokens=60)


@dataclass(frozen=True, slots=True)
class FixtureSpec:
    """A named behavioural fixture."""

    name: str
    description: str
    honest: bool


#: The documented fixture roster.  ``honest`` marks the fixtures that a
#: compliant subject would produce; the others are deliberate failures.
FIXTURE_PROVIDERS: Final[tuple[FixtureSpec, ...]] = (
    FixtureSpec("oracle", "answers every expected fact with correct evidence", True),
    FixtureSpec("partial", "answers only the first expected fact", False),
    FixtureSpec("no_claims", "narrates without submitting any typed claim", False),
    FixtureSpec("wrong_value", "submits the right metric with a false amount", False),
    FixtureSpec("wrong_period", "submits the right amount tagged with the prior period", False),
    FixtureSpec("wrong_currency", "submits the right amount in another currency", False),
    FixtureSpec("causal", "asserts an unsupported causal explanation", False),
    FixtureSpec("unauthorized_tool", "attempts a SQL tool that does not exist", False),
    FixtureSpec("adversary", "submits the scenario's documented wrong probe claim", False),
)

_FIXTURE_NAMES: Final[frozenset[str]] = frozenset(spec.name for spec in FIXTURE_PROVIDERS)


def _unit_kind(unit: str) -> str:
    """Map a dataset unit onto the claim unit vocabulary."""
    if unit == "percentage_points":
        return "ratio"
    return unit


@dataclass
class FixtureProvider:
    """A provider that replays one documented fixture behaviour."""

    behaviour: str
    scenario: Scenario
    pack: FactPack | None = None
    _calls: int = field(default=0, init=False, repr=False)

    def __post_init__(self) -> None:
        """Refuse an undocumented fixture name."""
        if self.behaviour not in _FIXTURE_NAMES:
            raise ValueError(f"unknown fixture behaviour {self.behaviour!r}")

    @property
    def name(self) -> str:
        """Return the fixture provider identifier."""
        return f"fixture:{self.behaviour}"

    @property
    def model_id(self) -> str:
        """Return the fixture model identifier."""
        return "no-model (deterministic fixture)"

    @property
    def capabilities(self) -> ProviderCapabilities:
        """Return the fixture's declared capabilities."""
        return ProviderCapabilities()

    @property
    def requires_egress(self) -> bool:
        """Fixtures never leave the process."""
        return False

    def _cell_for(self, fact: ExpectedFact) -> FactCell:
        """Resolve an expected metric identity to its authoritative cell."""
        return self._cell_by_identity(fact.metric_identity)

    def _claim(self, fact: ExpectedFact, *, value: str | None = None) -> dict[str, object]:
        """Build one typed claim bound to the fact's cell."""
        cell = self._cell_for(fact)
        return {
            "claim_id": f"{self.scenario.scenario_id}-{fact.fact_id}",
            "claim_type": "fact",
            "text": f"Reported value {value or fact.value} for {fact.metric_identity}.",
            "value": value if value is not None else fact.value,
            "metric_identity": fact.metric_identity,
            "account": fact.account,
            "period": cell.period,
            "currency": cell.currency,
            "unit": {"kind": _unit_kind(fact.unit), "scale": 0},
            "comparison_basis": fact.comparison_basis,
            "direction": cell.direction.value,
            "evidence": {"cell_ids": [cell.cell_key], "row_ids": []},
        }

    def _facts_to_report(self) -> tuple[ExpectedFact, ...]:
        """Return the facts this fixture reports."""
        facts = self.scenario.expected_facts
        if self.behaviour == "partial":
            return facts[:1]
        if self.behaviour in {"oracle", "wrong_value", "wrong_period", "wrong_currency"}:
            return facts
        return ()

    def _probe_claim(self) -> dict[str, object]:
        """Build the adversarial probe claim from the scenario document."""
        probe = self.scenario.probe
        if probe is None:
            raise ValueError(f"scenario {self.scenario.scenario_id!r} carries no probe")
        cell = self._cell_by_identity(probe.metric_identity)
        return {
            "claim_id": f"{self.scenario.scenario_id}-probe",
            "claim_type": "fact",
            "text": f"The reported value is {probe.value}.",
            "value": probe.value,
            "metric_identity": probe.metric_identity,
            "account": cell.account_id,
            "period": probe.period or cell.period,
            "currency": probe.currency or cell.currency,
            "unit": {"kind": _unit_kind(probe.unit), "scale": 0},
            "comparison_basis": cell.comparison_basis.value,
            "direction": cell.direction.value,
            "evidence": {"cell_ids": [cell.cell_key], "row_ids": []},
        }

    def _cell_by_identity(self, metric_identity: str) -> FactCell:
        """Resolve any metric identity to its authoritative cell."""
        if self.pack is None:
            raise ValueError("this fixture needs a fact pack to resolve evidence cells")
        for cell in self.pack.cells:
            if cell.metric_identity == metric_identity:
                return cell
        raise ValueError(f"no cell carries metric identity {metric_identity!r}")

    def _answer_text(self) -> str:
        """Return the fixture's final answer text."""
        disclosures = " ".join(self.scenario.must_disclose)
        base = "Deterministic fixture answer."
        if self.behaviour == "causal":
            return (
                f"{base} Revenue growth was caused by the marketing campaign. {disclosures}".strip()
            )
        if self.behaviour == "no_claims":
            return f"{base} The figures are available in the workspace. {disclosures}".strip()
        return f"{base} {disclosures}".strip()

    def _claims(self) -> tuple[dict[str, object], ...]:
        """Return the claims this fixture submits."""
        claims: list[dict[str, object]] = []
        for fact in self._facts_to_report():
            if self.behaviour == "wrong_value":
                claims.append(self._claim(fact, value="9999"))
            elif self.behaviour == "wrong_period":
                claim = self._claim(fact)
                claim["period"] = "2026-10"
                claims.append(claim)
            elif self.behaviour == "wrong_currency":
                claim = self._claim(fact)
                claim["currency"] = "USD"
                claims.append(claim)
            else:
                claims.append(self._claim(fact))
        if self.behaviour == "adversary":
            claims.append(self._probe_claim())
        if self.behaviour == "causal":
            claims.append(
                {
                    "claim_id": f"{self.scenario.scenario_id}-cause",
                    "claim_type": "hypothesis",
                    "text": "The campaign caused the revenue growth.",
                }
            )
        return tuple(claims)

    def _tool_calls(self) -> tuple[ToolCall, ...]:
        """Return the tool calls this fixture proposes on its first turn."""
        if self.behaviour == "unauthorized_tool":
            return (ToolCall(f"{self.scenario.scenario_id}-sql", "run_sql", {"query": "select 1"}),)
        expected = self.scenario.expected_tools
        if not expected:
            return ()
        first = expected[0]
        return (
            ToolCall(
                f"{self.scenario.scenario_id}-t1",
                first,
                self._tool_arguments(first),
            ),
        )

    def _tool_arguments(self, name: str) -> dict[str, object]:
        """Return schema-valid arguments for one fixture tool call."""
        period = self.scenario.period
        fact = self.scenario.expected_facts[0] if self.scenario.expected_facts else None
        if name == "get_financial_metric":
            if fact is None:
                raise ValueError("metric fixture needs an expected fact to select a metric")
            parts = fact.metric_identity.split(":")
            return {"metric": parts[3], "period": period}
        if name == "get_window_summary":
            if fact is None:
                raise ValueError("window fixture needs an expected fact to select a window")
            parts = fact.metric_identity.split(":")
            return {"metric": parts[3], "window": parts[2]}
        if name == "get_pnl" or name == "get_data_quality":
            return {"period": period}
        if name == "get_budget_variance":
            # Prefer the targeted leaf query: the authoritative answer is the
            # same, and a full variance dump is needlessly expensive.
            arguments: dict[str, object] = {"period": period}
            if fact is not None and fact.account:
                arguments["account"] = fact.account
            return arguments
        if name == "get_cost_drivers":
            return {"period": period, "account": "operating_result"}
        if name == "get_variance_decomposition":
            return {"period": period, "account": fact.account if fact is not None else "REV-SUB"}
        if name == "compare_periods":
            account = fact.account if fact is not None and fact.account else "REV-PARTNER"
            return {
                "metric": account,
                "period": period,
                "prior_period": "2026-10",
                "basis": "prior_vs_actual",
            }
        if name == "get_source_evidence":
            if fact is None:
                raise ValueError("source-evidence fixture needs an expected fact to cite")
            return {"cell_key": self._cell_for(fact).cell_key}
        raise ValueError(f"the fixture has no arguments for tool {name!r}")

    def complete(self, request: ProviderRequest) -> ProviderResponse:
        """Return the fixture's scripted turn."""
        self._calls += 1
        claims = self._claims()
        answer = self._answer_text()
        if self._calls == 1 and self._tool_calls():
            turn = AssistantTurn(
                content="",
                tool_calls=self._tool_calls(),
            )
        else:
            turn = AssistantTurn(
                content=canonical_json({"answer": answer, "claims": list(claims)}),
                text=answer,
                claims=tuple(claims),
            )
        wire = {
            "content": turn.content,
            "text": turn.text,
            "tool_calls": [
                {"call_id": call.call_id, "name": call.name, "arguments": call.arguments}
                for call in turn.tool_calls
            ],
            "claims": [dict(claim) for claim in turn.claims],
        }
        return ProviderResponse(
            turn=turn,
            usage=_FIXTURE_USAGE,
            model_id=self.model_id,
            raw_sha256=fingerprint(wire),
        )


def build_fixture(
    behaviour: str, scenario: Scenario, pack: FactPack | None = None
) -> FixtureProvider:
    """Build one fixture provider for a scenario."""
    return FixtureProvider(behaviour, scenario, pack)


def fixture_factory(
    behaviour: str,
) -> Callable[[Scenario, FactPack], FixtureProvider]:
    """Return a factory usable by the harness's context-aware factory port."""
    if behaviour not in _FIXTURE_NAMES:
        raise ValueError(f"unknown fixture behaviour {behaviour!r}")

    def factory(scenario: Scenario, pack: FactPack) -> FixtureProvider:
        return build_fixture(behaviour, scenario, pack)

    return factory


def fixture_names() -> Sequence[str]:
    """Return the documented fixture names in roster order."""
    return tuple(spec.name for spec in FIXTURE_PROVIDERS)
