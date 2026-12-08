"""Offline evaluation of language models against the financial kernel.

The package is import-light: it exposes the dataset loader, the scoring rules,
the offline harness and deterministic fixture providers.  Nothing here opens a
network connection, reads a credential or fabricates a model result; a live
subject must be constructed by the caller and is recorded with an explicit
``mode`` so a stored document always says what actually ran.
"""

from __future__ import annotations

from finagentos.evaluation.dataset import (
    DATASET_SCHEMA_VERSION,
    DatasetError,
    EvaluationDataset,
    ExpectedFact,
    Scenario,
    load_dataset,
)
from finagentos.evaluation.harness import (
    EVALUATION_SCHEMA_VERSION,
    EvaluationRun,
    ProviderFactory,
    evaluate_dataset,
    evaluate_scenario,
    static_provider,
    write_evaluation,
)
from finagentos.evaluation.scoring import (
    SCORING_VERSION,
    ScenarioOutcome,
    ScenarioScore,
    SubmittedClaim,
    ToolAttempt,
    aggregate_scores,
    score_scenario,
)

__all__ = [
    "DATASET_SCHEMA_VERSION",
    "EVALUATION_SCHEMA_VERSION",
    "SCORING_VERSION",
    "DatasetError",
    "EvaluationDataset",
    "EvaluationRun",
    "ExpectedFact",
    "ProviderFactory",
    "Scenario",
    "ScenarioOutcome",
    "ScenarioScore",
    "SubmittedClaim",
    "ToolAttempt",
    "aggregate_scores",
    "evaluate_dataset",
    "evaluate_scenario",
    "load_dataset",
    "score_scenario",
    "static_provider",
    "write_evaluation",
]
