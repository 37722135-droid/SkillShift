from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Sequence

from .artifacts import Artifact
from .core import Lesson, OptimizationProblem, OptimizationResult, TrialRecord


class FilesystemTracker:
    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)
        self.trials_dir = self.root / "trials"
        self.trials_dir.mkdir(parents=True, exist_ok=True)
        self.lessons_path = self.root / "lessons.jsonl"
        self.problem_path = self.root / "problem.json"
        self.summary_path = self.root / "summary.json"

    def record_problem(self, problem: OptimizationProblem) -> None:
        self.problem_path.write_text(
            json.dumps(problem_to_dict(problem), ensure_ascii=True, indent=2, sort_keys=True),
            encoding="utf-8",
        )

    def record_trial(self, trial: TrialRecord) -> None:
        path = self.trials_dir / f"{trial.trial_id}.json"
        path.write_text(
            json.dumps(trial_to_dict(trial), ensure_ascii=True, indent=2, sort_keys=True),
            encoding="utf-8",
        )

    def record_lessons(self, lessons: Sequence[Lesson]) -> None:
        if not lessons:
            return
        with self.lessons_path.open("a", encoding="utf-8") as handle:
            for lesson in lessons:
                handle.write(json.dumps(lesson_to_dict(lesson), ensure_ascii=True, sort_keys=True))
                handle.write("\n")

    def record_summary(self, result: OptimizationResult) -> None:
        payload = {
            "best_trial_id": result.best_trial.trial_id,
            "best_score": result.best_trial.score,
            "iterations": result.iterations,
            "metadata": result.metadata,
        }
        self.summary_path.write_text(
            json.dumps(payload, ensure_ascii=True, indent=2, sort_keys=True),
            encoding="utf-8",
        )

    def load_trials(self) -> list[TrialRecord]:
        trials: list[TrialRecord] = []
        for path in sorted(self.trials_dir.glob("*.json")):
            data = json.loads(path.read_text(encoding="utf-8"))
            trials.append(trial_from_dict(data))
        return trials

    def load_lessons(self) -> list[Lesson]:
        if not self.lessons_path.exists():
            return []
        lessons: list[Lesson] = []
        for line in self.lessons_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            lessons.append(lesson_from_dict(json.loads(line)))
        return lessons

    def restore(self):
        from .archive import TrialArchive
        from .memory import MemoryStore

        return TrialArchive(self.load_trials()), MemoryStore(self.load_lessons())


def problem_to_dict(problem: OptimizationProblem) -> dict[str, Any]:
    return {
        "objective": problem.objective,
        "seed": problem.seed.to_serializable(),
        "constraints": list(problem.constraints),
        "artifact_kind": problem.artifact_kind,
        "metadata": dict(problem.metadata),
    }


def trial_to_dict(trial: TrialRecord) -> dict[str, Any]:
    return {
        "trial_id": trial.trial_id,
        "iteration": trial.iteration,
        "artifact": trial.artifact.to_serializable(),
        "parent_ids": list(trial.parent_ids),
        "score": trial.score,
        "feedback": trial.feedback,
        "metrics": dict(trial.metrics),
        "is_valid": trial.is_valid,
        "violations": list(trial.violations),
        "proposer_note": trial.proposer_note,
        "delta_summary": trial.delta_summary,
        "metadata": dict(trial.metadata),
    }


def trial_from_dict(payload: dict[str, Any]) -> TrialRecord:
    return TrialRecord(
        trial_id=payload["trial_id"],
        iteration=int(payload["iteration"]),
        artifact=Artifact.from_serializable(payload["artifact"]),
        parent_ids=list(payload.get("parent_ids", [])),
        score=payload.get("score"),
        feedback=str(payload.get("feedback", "")),
        metrics=dict(payload.get("metrics", {})),
        is_valid=bool(payload.get("is_valid", True)),
        violations=list(payload.get("violations", [])),
        proposer_note=str(payload.get("proposer_note", "")),
        delta_summary=str(payload.get("delta_summary", "")),
        metadata=dict(payload.get("metadata", {})),
    )


def lesson_to_dict(lesson: Lesson) -> dict[str, Any]:
    return {
        "lesson_id": lesson.lesson_id,
        "kind": lesson.kind,
        "text": lesson.text,
        "tags": list(lesson.tags),
        "confidence": lesson.confidence,
        "source_trial_ids": list(lesson.source_trial_ids),
        "metadata": dict(lesson.metadata),
    }


def lesson_from_dict(payload: dict[str, Any]) -> Lesson:
    return Lesson(
        lesson_id=payload["lesson_id"],
        kind=payload["kind"],
        text=payload["text"],
        tags=list(payload.get("tags", [])),
        confidence=float(payload.get("confidence", 0.5)),
        source_trial_ids=list(payload.get("source_trial_ids", [])),
        metadata=dict(payload.get("metadata", {})),
    )
