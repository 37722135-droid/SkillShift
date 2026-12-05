from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Any, Callable

from .artifacts import Artifact, fingerprint_artifact
from .core import EvaluationResult, Proposal


class CallableEvaluator:
    def __init__(self, fn: Callable[..., Any], *, name: str | None = None) -> None:
        self.fn = fn
        self.name = name or getattr(fn, "__name__", "callable-evaluator")

    def evaluate(self, artifact, *, problem, context=None) -> EvaluationResult:
        outcome = self.fn(artifact, problem=problem, context=context)
        if isinstance(outcome, EvaluationResult):
            return outcome
        if isinstance(outcome, (int, float)):
            return EvaluationResult(score=float(outcome))
        if isinstance(outcome, tuple) and len(outcome) == 2:
            score, feedback = outcome
            return EvaluationResult(score=float(score), feedback=str(feedback))
        if isinstance(outcome, dict):
            if "score" not in outcome:
                raise ValueError(f"{self.name} must return a dict containing 'score'")
            return EvaluationResult(
                score=float(outcome["score"]),
                feedback=str(outcome.get("feedback", "")),
                metrics=dict(outcome.get("metrics", {})),
            )
        raise TypeError(f"unsupported evaluator result: {type(outcome)!r}")


class MutationProposer:
    def __init__(
        self,
        *mutators: Callable[..., Any],
        base_trial_limit: int = 2,
    ) -> None:
        self.mutators = list(mutators)
        self.base_trial_limit = base_trial_limit

    def propose(self, *, problem, archive, memory, context, iteration: int, n: int) -> list[Proposal]:
        del memory
        if not self.mutators:
            return []

        base_trials: list[Any] = []
        seen_trial_ids: set[str] = set()
        for trial in context.best_trials + context.recent_trials:
            if trial.trial_id in seen_trial_ids:
                continue
            base_trials.append(trial)
            seen_trial_ids.add(trial.trial_id)
            if len(base_trials) >= self.base_trial_limit:
                break
        if not base_trials:
            base_trials = [None]

        proposals: list[Proposal] = []
        seen_fingerprints: set[str] = set()
        artifact_kind = problem.artifact_kind or problem.seed.kind
        for base_trial in base_trials:
            base_artifact = problem.seed if base_trial is None else base_trial.artifact
            parent_ids = [] if base_trial is None else [base_trial.trial_id]
            for mutator in self.mutators:
                outputs = mutator(
                    base_artifact,
                    problem=problem,
                    context=context,
                    archive=archive,
                    iteration=iteration,
                )
                for proposal in _normalize_outputs(outputs, artifact_kind=artifact_kind, parent_ids=parent_ids):
                    fingerprint = fingerprint_artifact(proposal.artifact)
                    if fingerprint in seen_fingerprints:
                        continue
                    seen_fingerprints.add(fingerprint)
                    proposals.append(proposal)
                    if len(proposals) >= n:
                        return proposals
        return proposals


def _normalize_outputs(outputs: Any, *, artifact_kind: str, parent_ids: list[str]) -> list[Proposal]:
    if outputs is None:
        return []
    if isinstance(outputs, Proposal):
        proposal = outputs
        if not proposal.parent_ids:
            proposal.parent_ids = list(parent_ids)
        return [proposal]
    if isinstance(outputs, Artifact):
        return [Proposal(artifact=outputs, parent_ids=list(parent_ids))]
    if isinstance(outputs, (str, bytes)):
        return [Proposal(artifact=Artifact(kind=artifact_kind, value=outputs), parent_ids=list(parent_ids))]
    if isinstance(outputs, dict):
        return [Proposal(artifact=Artifact(kind=artifact_kind, value=outputs), parent_ids=list(parent_ids))]
    if isinstance(outputs, Sequence):
        proposals: list[Proposal] = []
        for item in outputs:
            proposals.extend(_normalize_outputs(item, artifact_kind=artifact_kind, parent_ids=parent_ids))
        return proposals
    if isinstance(outputs, Iterable):
        proposals: list[Proposal] = []
        for item in outputs:
            proposals.extend(_normalize_outputs(item, artifact_kind=artifact_kind, parent_ids=parent_ids))
        return proposals
    return [Proposal(artifact=Artifact(kind=artifact_kind, value=outputs), parent_ids=list(parent_ids))]
