from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Protocol, Sequence

from .artifacts import Artifact

if TYPE_CHECKING:
    from .archive import TrialArchive
    from .memory import MemoryStore


@dataclass(slots=True)
class ValidationResult:
    is_valid: bool
    violations: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class EvaluationResult:
    score: float
    feedback: str = ""
    metrics: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class Proposal:
    artifact: Artifact
    parent_ids: list[str] = field(default_factory=list)
    rationale: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class TrialRecord:
    trial_id: str
    iteration: int
    artifact: Artifact
    parent_ids: list[str] = field(default_factory=list)
    score: float | None = None
    feedback: str = ""
    metrics: dict[str, Any] = field(default_factory=dict)
    is_valid: bool = True
    violations: list[str] = field(default_factory=list)
    proposer_note: str = ""
    delta_summary: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)

    def summary(self, max_chars: int = 160) -> str:
        score = "n/a" if self.score is None else f"{self.score:.2f}"
        status = "valid" if self.is_valid else "invalid"
        text = f"{self.trial_id} score={score} {status} {self.delta_summary or self.artifact.pretty(96)}"
        if len(text) <= max_chars:
            return text
        return text[: max_chars - 3] + "..."


@dataclass(slots=True)
class Lesson:
    lesson_id: str
    kind: str
    text: str
    tags: list[str] = field(default_factory=list)
    confidence: float = 0.5
    source_trial_ids: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class ContextPacket:
    objective: str
    constraints: list[str]
    artifact_kind: str
    best_trials: list[TrialRecord] = field(default_factory=list)
    recent_trials: list[TrialRecord] = field(default_factory=list)
    lessons: list[Lesson] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def to_brief(self) -> str:
        lines = [
            f"Objective: {self.objective}",
            f"Artifact kind: {self.artifact_kind}",
        ]
        if self.constraints:
            lines.append("Constraints: " + " | ".join(self.constraints))
        if self.notes:
            lines.append("Notes: " + " | ".join(self.notes))
        if self.best_trials:
            lines.append("Best trials:")
            lines.extend(f"- {trial.summary()}" for trial in self.best_trials)
        if self.recent_trials:
            lines.append("Recent trials:")
            lines.extend(f"- {trial.summary()}" for trial in self.recent_trials)
        if self.lessons:
            lines.append("Distilled lessons:")
            lines.extend(
                f"- [{lesson.kind}] {lesson.text} (confidence={lesson.confidence:.2f})"
                for lesson in self.lessons
            )
        return "\n".join(lines)


@dataclass(slots=True)
class OptimizationProblem:
    objective: str
    seed: Artifact
    constraints: list[str] = field(default_factory=list)
    artifact_kind: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class OptimizationResult:
    best_trial: TrialRecord
    archive: TrialArchive
    memory: MemoryStore
    history: list[TrialRecord]
    iterations: int
    metadata: dict[str, Any] = field(default_factory=dict)


class Proposer(Protocol):
    def propose(
        self,
        *,
        problem: OptimizationProblem,
        archive: TrialArchive,
        memory: MemoryStore,
        context: ContextPacket,
        iteration: int,
        n: int,
    ) -> Sequence[Proposal | Artifact | Any]:
        ...


class Evaluator(Protocol):
    def evaluate(
        self,
        artifact: Artifact,
        *,
        problem: OptimizationProblem,
        context: ContextPacket | None = None,
    ) -> EvaluationResult:
        ...


class Validator(Protocol):
    def validate(
        self,
        artifact: Artifact,
        *,
        problem: OptimizationProblem,
    ) -> ValidationResult:
        ...


class Distiller(Protocol):
    def distill(
        self,
        trial: TrialRecord,
        *,
        problem: OptimizationProblem,
        archive: TrialArchive,
        memory: MemoryStore,
    ) -> Sequence[Lesson]:
        ...


class Retriever(Protocol):
    def build_context(
        self,
        *,
        problem: OptimizationProblem,
        archive: TrialArchive,
        memory: MemoryStore,
        iteration: int,
    ) -> ContextPacket:
        ...
