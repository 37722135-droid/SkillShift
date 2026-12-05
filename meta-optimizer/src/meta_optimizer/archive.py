from __future__ import annotations

from collections.abc import Collection, Iterable, Sequence

from .artifacts import Artifact, fingerprint_artifact
from .core import TrialRecord


class TrialArchive:
    def __init__(self, trials: Sequence[TrialRecord] | None = None) -> None:
        self._trials: list[TrialRecord] = []
        self._by_id: dict[str, TrialRecord] = {}
        self._fingerprints: set[str] = set()
        for trial in trials or ():
            self.add(trial)

    def __len__(self) -> int:
        return len(self._trials)

    @property
    def trials(self) -> list[TrialRecord]:
        return list(self._trials)

    def new_trial_id(self) -> str:
        return f"t{len(self._trials):04d}"

    def add(self, trial: TrialRecord) -> None:
        if trial.trial_id in self._by_id:
            raise ValueError(f"duplicate trial id: {trial.trial_id}")
        self._trials.append(trial)
        self._by_id[trial.trial_id] = trial
        self._fingerprints.add(fingerprint_artifact(trial.artifact))

    def get(self, trial_id: str) -> TrialRecord | None:
        return self._by_id.get(trial_id)

    def has_duplicate(self, artifact: Artifact) -> bool:
        return fingerprint_artifact(artifact) in self._fingerprints

    def iter_trials(self, *, valid_only: bool | None = None) -> Iterable[TrialRecord]:
        for trial in self._trials:
            if valid_only is None or trial.is_valid == valid_only:
                yield trial

    def recent_trials(self, *, limit: int = 5, valid_only: bool | None = None) -> list[TrialRecord]:
        matches = [trial for trial in self.iter_trials(valid_only=valid_only)]
        return matches[-limit:]

    def top_trials(
        self,
        *,
        limit: int = 5,
        valid_only: bool = True,
        exclude_ids: Collection[str] | None = None,
    ) -> list[TrialRecord]:
        excluded = set(exclude_ids or ())
        matches = [
            trial
            for trial in self.iter_trials(valid_only=valid_only)
            if trial.trial_id not in excluded and trial.score is not None
        ]
        return sorted(matches, key=lambda trial: (trial.score, -trial.iteration), reverse=True)[:limit]

    def best_trial(
        self,
        *,
        valid_only: bool = True,
        exclude_ids: Collection[str] | None = None,
    ) -> TrialRecord | None:
        top = self.top_trials(limit=1, valid_only=valid_only, exclude_ids=exclude_ids)
        return top[0] if top else None

    def best_score(
        self,
        *,
        valid_only: bool = True,
        exclude_ids: Collection[str] | None = None,
    ) -> float | None:
        best = self.best_trial(valid_only=valid_only, exclude_ids=exclude_ids)
        return best.score if best is not None else None

    def lineage(self, trial_id: str) -> list[TrialRecord]:
        lineage: list[TrialRecord] = []
        seen: set[str] = set()
        current = self.get(trial_id)
        while current is not None and current.trial_id not in seen:
            lineage.append(current)
            seen.add(current.trial_id)
            parent_id = current.parent_ids[0] if current.parent_ids else None
            current = self.get(parent_id) if parent_id else None
        lineage.reverse()
        return lineage
