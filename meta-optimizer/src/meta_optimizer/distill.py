from __future__ import annotations

import json
import re

from .core import Lesson, OptimizationProblem, TrialRecord


_WORD_RE = re.compile(r"[A-Za-z0-9_]+")


class HeuristicDistiller:
    def __init__(self, *, improvement_margin: float = 0.5, max_lessons_per_trial: int = 3) -> None:
        self.improvement_margin = improvement_margin
        self.max_lessons_per_trial = max_lessons_per_trial

    def distill(self, trial: TrialRecord, *, problem: OptimizationProblem, archive, memory) -> list[Lesson]:
        del memory
        lessons: list[Lesson] = []
        tags = self._tags(problem, trial)

        if trial.violations:
            lessons.append(
                Lesson(
                    lesson_id=f"{trial.trial_id}-constraint",
                    kind="anti_pattern",
                    text="Avoid candidates that violate: " + "; ".join(trial.violations[:3]),
                    tags=tags + ["constraint"],
                    confidence=0.95,
                    source_trial_ids=[trial.trial_id],
                    metadata={"artifact_kind": problem.artifact_kind or problem.seed.kind},
                )
            )
            return lessons[: self.max_lessons_per_trial]

        parent = archive.get(trial.parent_ids[0]) if trial.parent_ids else None
        if (
            parent is not None
            and parent.is_valid
            and parent.score is not None
            and trial.score is not None
        ):
            delta = trial.score - parent.score
            if delta >= self.improvement_margin:
                lessons.append(
                    Lesson(
                        lesson_id=f"{trial.trial_id}-improvement",
                        kind="heuristic",
                        text=(trial.delta_summary or "Recent change") + f" correlated with a score gain of {delta:.2f}.",
                        tags=tags + ["improvement"],
                        confidence=min(0.95, 0.55 + delta / 20),
                        source_trial_ids=[parent.trial_id, trial.trial_id],
                        metadata={"artifact_kind": problem.artifact_kind or problem.seed.kind},
                    )
                )
            elif delta <= -self.improvement_margin:
                lessons.append(
                    Lesson(
                        lesson_id=f"{trial.trial_id}-regression",
                        kind="anti_pattern",
                        text=(trial.delta_summary or "Recent change") + f" correlated with a score drop of {abs(delta):.2f}.",
                        tags=tags + ["regression"],
                        confidence=min(0.95, 0.55 + abs(delta) / 20),
                        source_trial_ids=[parent.trial_id, trial.trial_id],
                        metadata={"artifact_kind": problem.artifact_kind or problem.seed.kind},
                    )
                )

        prior_best = archive.best_trial(valid_only=True, exclude_ids={trial.trial_id})
        if (
            prior_best is not None
            and prior_best.score is not None
            and trial.score is not None
            and trial.is_valid
            and trial.score > prior_best.score + self.improvement_margin
        ):
            lessons.append(
                Lesson(
                    lesson_id=f"{trial.trial_id}-best",
                    kind="strategy",
                    text=f"New best candidate scored {trial.score:.2f}. Reuse its pattern: {trial.artifact.pretty(140)}",
                    tags=tags + ["best"],
                    confidence=0.85,
                    source_trial_ids=[trial.trial_id],
                    metadata={"artifact_kind": problem.artifact_kind or problem.seed.kind},
                )
            )

        feedback = _summarize_feedback(trial.feedback)
        if feedback:
            lessons.append(
                Lesson(
                    lesson_id=f"{trial.trial_id}-feedback",
                    kind="observation",
                    text=feedback,
                    tags=tags + ["feedback"],
                    confidence=0.45,
                    source_trial_ids=[trial.trial_id],
                    metadata={"artifact_kind": problem.artifact_kind or problem.seed.kind},
                )
            )

        deduped: list[Lesson] = []
        seen: set[tuple[str, str]] = set()
        for lesson in lessons:
            key = (lesson.kind, lesson.text.lower())
            if key in seen:
                continue
            deduped.append(lesson)
            seen.add(key)
        return deduped[: self.max_lessons_per_trial]

    def _tags(self, problem: OptimizationProblem, trial: TrialRecord) -> list[str]:
        seed_kind = problem.artifact_kind or problem.seed.kind
        words = _WORD_RE.findall((problem.objective + " " + " ".join(problem.constraints)).lower())
        salient = [word for word in words if len(word) >= 4][:6]
        return [seed_kind, *salient, trial.artifact.kind]


def _first_sentence(text: str) -> str:
    text = text.strip()
    if not text:
        return ""
    parts = re.split(r"(?<=[.!?])\s+", text, maxsplit=1)
    return parts[0]


def _summarize_feedback(text: str) -> str:
    text = text.strip()
    prefix = "multi_objective_feedback="
    if text.startswith(prefix):
        try:
            payload = json.loads(text[len(prefix):])
            metrics = payload.get("metrics") or {}
            stolen = payload.get("stolen_by_package_top") or {}
            reasons = payload.get("failure_reason_counts") or {}
            strengthen = payload.get("next_round_should_strengthen") or []
            misleading = payload.get("possibly_misleading_previous_strategy_sentences") or []

            parts = [
                f"Multi-objective evaluator feedback: score={metrics.get('score')}, "
                f"target_rate={metrics.get('target_package_selection_rate')}, "
                f"valid_rate={metrics.get('valid_rate')}.",
            ]
            if stolen:
                top_stolen = ", ".join(f"{k}:{v}" for k, v in list(stolen.items())[:3])
                parts.append(f"Misses were mostly stolen by {top_stolen}.")
            if reasons:
                top_reasons = ", ".join(f"{k}:{v}" for k, v in list(reasons.items())[:3])
                parts.append(f"Top failure reasons: {top_reasons}.")
            if strengthen:
                parts.append("Next strategy should strengthen: " + " | ".join(str(x) for x in strengthen[:3]))
            if misleading:
                examples = []
                for item in misleading[:2]:
                    if isinstance(item, dict) and item.get("text"):
                        examples.append(str(item["text"]))
                if examples:
                    parts.append("Potentially misleading prior wording: " + " | ".join(examples))
            return " ".join(parts)
        except Exception:
            pass

    return _first_sentence(text)
