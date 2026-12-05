from __future__ import annotations

import re
from typing import Iterable, Sequence

from .core import ContextPacket, Lesson, OptimizationProblem


_WORD_RE = re.compile(r"[A-Za-z0-9_]+")


def _tokens(parts: Iterable[str]) -> set[str]:
    tokens: set[str] = set()
    for part in parts:
        for token in _WORD_RE.findall(part.lower()):
            if len(token) >= 3:
                tokens.add(token)
    return tokens


class MemoryStore:
    def __init__(self, lessons: Sequence[Lesson] | None = None) -> None:
        self._lessons: list[Lesson] = []
        self._index: dict[tuple[str, str], Lesson] = {}
        for lesson in lessons or ():
            self.add(lesson)

    @property
    def lessons(self) -> list[Lesson]:
        return list(self._lessons)

    def add(self, lesson: Lesson) -> Lesson:
        key = (lesson.kind, lesson.text.strip().lower())
        existing = self._index.get(key)
        if existing is None:
            self._lessons.append(lesson)
            self._index[key] = lesson
            return lesson
        existing.confidence = max(existing.confidence, lesson.confidence)
        existing.tags = sorted(set(existing.tags) | set(lesson.tags))
        existing.source_trial_ids = sorted(set(existing.source_trial_ids) | set(lesson.source_trial_ids))
        existing.metadata.update(lesson.metadata)
        return existing

    def add_many(self, lessons: Sequence[Lesson]) -> list[Lesson]:
        return [self.add(lesson) for lesson in lessons]

    def relevant_lessons(
        self,
        *,
        objective: str,
        constraints: Sequence[str],
        artifact_kind: str,
        limit: int = 6,
    ) -> list[Lesson]:
        query_tokens = _tokens([objective, artifact_kind, *constraints])
        scored: list[tuple[float, Lesson]] = []
        for lesson in self._lessons:
            lesson_tokens = _tokens([lesson.text, *lesson.tags])
            overlap = len(query_tokens & lesson_tokens)
            score = lesson.confidence + overlap * 0.25
            if artifact_kind in lesson.tags or lesson.metadata.get("artifact_kind") == artifact_kind:
                score += 0.35
            if lesson.kind == "anti_pattern":
                score += 0.1
            scored.append((score, lesson))
        ranked = sorted(scored, key=lambda item: (item[0], item[1].confidence), reverse=True)
        return [lesson for _, lesson in ranked[:limit]]


class CompactRetriever:
    def __init__(
        self,
        *,
        lesson_limit: int = 6,
        top_trial_limit: int = 2,
        recent_trial_limit: int = 3,
    ) -> None:
        self.lesson_limit = lesson_limit
        self.top_trial_limit = top_trial_limit
        self.recent_trial_limit = recent_trial_limit

    def build_context(
        self,
        *,
        problem: OptimizationProblem,
        archive,
        memory: MemoryStore,
        iteration: int,
    ) -> ContextPacket:
        artifact_kind = problem.artifact_kind or problem.seed.kind
        best_trials = archive.top_trials(limit=self.top_trial_limit, valid_only=True)
        if not best_trials:
            best_trials = archive.top_trials(limit=self.top_trial_limit, valid_only=False)
        recent_trials = archive.recent_trials(limit=self.recent_trial_limit, valid_only=None)
        lessons = memory.relevant_lessons(
            objective=problem.objective,
            constraints=problem.constraints,
            artifact_kind=artifact_kind,
            limit=self.lesson_limit,
        )
        notes: list[str] = [f"iteration={iteration}"]
        if best_trials and best_trials[0].score is not None:
            notes.append(f"best_score={best_trials[0].score:.2f}")
        if any(not trial.is_valid for trial in recent_trials):
            notes.append("recent invalid trials expose hard constraints")
        return ContextPacket(
            objective=problem.objective,
            constraints=list(problem.constraints),
            artifact_kind=artifact_kind,
            best_trials=best_trials,
            recent_trials=recent_trials,
            lessons=lessons,
            notes=notes,
        )
