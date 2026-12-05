from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Sequence

from .archive import TrialArchive
from .artifacts import Artifact, summarize_delta
from .core import (
    ContextPacket,
    EvaluationResult,
    OptimizationProblem,
    OptimizationResult,
    Proposal,
    TrialRecord,
)
from .distill import HeuristicDistiller
from .memory import CompactRetriever, MemoryStore
from .validators import NoOpValidator
from .failure_feedback import enrich_evaluation_with_failure_feedback

@dataclass(slots=True)
class OptimizerConfig:
    iterations: int = 6
    proposals_per_iteration: int = 3
    invalid_score: float = -1_000_000_000.0
    deduplicate: bool = True
    stop_on_stall_rounds: int | None = 2


class Optimizer:
    def __init__(
        self,
        *,
        proposer,
        evaluator,
        validator=None,
        distiller=None,
        archive: TrialArchive | None = None,
        memory: MemoryStore | None = None,
        retriever=None,
        tracker=None,
        config: OptimizerConfig | None = None,
    ) -> None:
        self.proposer = proposer
        self.evaluator = evaluator
        self.validator = validator or NoOpValidator()
        self.distiller = distiller or HeuristicDistiller()
        self.archive = archive or TrialArchive()
        self.memory = memory or MemoryStore()
        self.retriever = retriever or CompactRetriever()
        self.tracker = tracker
        self.config = config or OptimizerConfig()

    def optimize(self, problem: OptimizationProblem) -> OptimizationResult:
        if problem.artifact_kind is None:
            problem.artifact_kind = problem.seed.kind

        if self.tracker is not None:
            self.tracker.record_problem(problem)

        should_run_seed = not (self.config.deduplicate and self.archive.has_duplicate(problem.seed))
        if should_run_seed:
            seed_context = self.retriever.build_context(
                problem=problem,
                archive=self.archive,
                memory=self.memory,
                iteration=0,
            )
            self._run_proposal(
                Proposal(artifact=problem.seed, rationale="seed artifact"),
                problem=problem,
                context=seed_context,
                iteration=0,
            )

        stall_rounds = 0
        completed_iterations = 0
        for iteration in range(1, self.config.iterations + 1):
            completed_iterations = iteration
            best_before = self.archive.best_score(valid_only=True)
            if best_before is None:
                best_before = self.config.invalid_score

            context = self.retriever.build_context(
                problem=problem,
                archive=self.archive,
                memory=self.memory,
                iteration=iteration,
            )
            current_best = self.archive.best_trial(valid_only=True) or self.archive.best_trial(valid_only=False)
            default_parent_ids = [current_best.trial_id] if current_best is not None else []
            raw_proposals = self.proposer.propose(
                problem=problem,
                archive=self.archive,
                memory=self.memory,
                context=context,
                iteration=iteration,
                n=self.config.proposals_per_iteration,
            )
            proposals = self._normalize_proposals(raw_proposals, problem=problem, default_parent_ids=default_parent_ids)
            if not proposals:
                completed_iterations = iteration - 1
                break

            accepted = 0
            for proposal in proposals[: self.config.proposals_per_iteration]:
                if self.config.deduplicate and self.archive.has_duplicate(proposal.artifact):
                    continue
                self._run_proposal(
                    proposal,
                    problem=problem,
                    context=context,
                    iteration=iteration,
                )
                accepted += 1

            best_after = self.archive.best_score(valid_only=True)
            if best_after is None:
                best_after = self.config.invalid_score

            if accepted == 0 or best_after <= best_before:
                stall_rounds += 1
            else:
                stall_rounds = 0
            if self.config.stop_on_stall_rounds is not None and stall_rounds >= self.config.stop_on_stall_rounds:
                break

        best_trial = self.archive.best_trial(valid_only=True) or self.archive.best_trial(valid_only=False)
        if best_trial is None:
            raise RuntimeError("optimizer produced no trials")
        result = OptimizationResult(
            best_trial=best_trial,
            archive=self.archive,
            memory=self.memory,
            history=self.archive.trials,
            iterations=completed_iterations,
            metadata={
                "total_trials": len(self.archive),
                "memory_items": len(self.memory.lessons),
            },
        )
        if self.tracker is not None:
            self.tracker.record_summary(result)
        return result

    def _run_proposal(
        self,
        proposal: Proposal,
        *,
        problem: OptimizationProblem,
        context: ContextPacket,
        iteration: int,
    ) -> TrialRecord:
        parent = self.archive.get(proposal.parent_ids[0]) if proposal.parent_ids else None
        validation = self.validator.validate(proposal.artifact, problem=problem)
        if validation.is_valid:
            evaluation = self.evaluator.evaluate(proposal.artifact, problem=problem, context=context)
            evaluation = enrich_evaluation_with_failure_feedback(evaluation)
        else:
            evaluation = EvaluationResult(
                score=self.config.invalid_score,
                feedback="Validation failed: " + "; ".join(validation.violations),
                metrics={"validated": False},
            )
        trial = TrialRecord(
            trial_id=self.archive.new_trial_id(),
            iteration=iteration,
            artifact=proposal.artifact,
            parent_ids=list(proposal.parent_ids),
            score=evaluation.score,
            feedback=evaluation.feedback,
            metrics=dict(evaluation.metrics),
            is_valid=validation.is_valid,
            violations=list(validation.violations),
            proposer_note=proposal.rationale,
            delta_summary=summarize_delta(parent.artifact if parent else None, proposal.artifact),
            metadata=dict(proposal.metadata),
        )
        self.archive.add(trial)
        if self.tracker is not None:
            self.tracker.record_trial(trial)
        lessons = list(
            self.distiller.distill(
                trial,
                problem=problem,
                archive=self.archive,
                memory=self.memory,
            )
        )
        self.memory.add_many(lessons)
        if self.tracker is not None:
            self.tracker.record_lessons(lessons)
        return trial

    def _normalize_proposals(
        self,
        raw_proposals: Sequence[Proposal | Artifact | Any] | None,
        *,
        problem: OptimizationProblem,
        default_parent_ids: list[str],
    ) -> list[Proposal]:
        if not raw_proposals:
            return []
        proposals: list[Proposal] = []
        artifact_kind = problem.artifact_kind or problem.seed.kind
        for item in raw_proposals:
            if isinstance(item, Proposal):
                proposal = item
            elif isinstance(item, Artifact):
                proposal = Proposal(artifact=item)
            else:
                proposal = Proposal(artifact=Artifact(kind=artifact_kind, value=item))
            if not proposal.parent_ids:
                proposal.parent_ids = list(default_parent_ids)
            proposals.append(proposal)
        return proposals


ClosedLoopOptimizer = Optimizer
