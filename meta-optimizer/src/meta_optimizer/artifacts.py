from __future__ import annotations

from dataclasses import dataclass, field
import difflib
import hashlib
import json
from typing import Any


_UNSET = object()


@dataclass(slots=True, frozen=True)
class Artifact:
    kind: str
    value: Any
    name: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def as_text(self, *, indent: int = 2) -> str:
        if isinstance(self.value, str):
            return self.value
        return json.dumps(
            self.value,
            ensure_ascii=True,
            indent=indent,
            sort_keys=True,
        )

    def pretty(self, max_chars: int = 240) -> str:
        text = self.as_text(indent=2).replace("\n", " ").strip()
        if len(text) <= max_chars:
            return text
        return text[: max_chars - 3] + "..."

    def clone(
        self,
        *,
        value: Any = _UNSET,
        name: str | None | object = _UNSET,
        metadata_updates: dict[str, Any] | None = None,
    ) -> "Artifact":
        next_value = self.value if value is _UNSET else value
        next_name = self.name if name is _UNSET else name
        next_metadata = dict(self.metadata)
        if metadata_updates:
            next_metadata.update(metadata_updates)
        return Artifact(
            kind=self.kind,
            value=next_value,
            name=next_name,
            metadata=next_metadata,
        )

    def to_serializable(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "value": self.value,
            "name": self.name,
            "metadata": dict(self.metadata),
        }

    @classmethod
    def from_serializable(cls, payload: dict[str, Any]) -> "Artifact":
        return cls(
            kind=payload["kind"],
            value=payload["value"],
            name=payload.get("name"),
            metadata=dict(payload.get("metadata", {})),
        )


def fingerprint_artifact(artifact: Artifact) -> str:
    payload = json.dumps(artifact.to_serializable(), ensure_ascii=True, sort_keys=True)
    return hashlib.sha1(payload.encode("utf-8")).hexdigest()


def summarize_delta(
    parent: Artifact | None,
    candidate: Artifact,
    *,
    max_chars: int = 280,
) -> str:
    if parent is None:
        return f"seed {candidate.kind}: {candidate.pretty(max_chars=max_chars - 6)}"

    if parent.kind != candidate.kind:
        text = f"kind changed from {parent.kind} to {candidate.kind}"
        return _truncate(text, max_chars)

    if isinstance(parent.value, str) and isinstance(candidate.value, str):
        parent_words = parent.value.split()
        candidate_words = candidate.value.split()
        added = [
            token
            for token in candidate_words
            if token not in set(parent_words)
        ][:6]
        removed = [
            token
            for token in parent_words
            if token not in set(candidate_words)
        ][:6]
        bits: list[str] = []
        if added:
            bits.append("added " + ", ".join(added))
        if removed:
            bits.append("removed " + ", ".join(removed))
        if not bits:
            ratio = difflib.SequenceMatcher(a=parent.value, b=candidate.value).ratio()
            bits.append(f"text edited with similarity {ratio:.2f}")
        return _truncate("; ".join(bits), max_chars)

    if isinstance(parent.value, dict) and isinstance(candidate.value, dict):
        parent_keys = set(parent.value)
        candidate_keys = set(candidate.value)
        added_keys = sorted(candidate_keys - parent_keys)
        removed_keys = sorted(parent_keys - candidate_keys)
        changed_keys = sorted(
            key
            for key in parent_keys & candidate_keys
            if parent.value[key] != candidate.value[key]
        )
        bits = []
        if added_keys:
            bits.append("added keys " + ", ".join(added_keys[:6]))
        if removed_keys:
            bits.append("removed keys " + ", ".join(removed_keys[:6]))
        if changed_keys:
            bits.append("changed keys " + ", ".join(changed_keys[:6]))
        if not bits:
            bits.append("structured artifact edited without top-level key changes")
        return _truncate("; ".join(bits), max_chars)

    text = f"artifact changed from {parent.pretty(80)} to {candidate.pretty(80)}"
    return _truncate(text, max_chars)


def _truncate(text: str, max_chars: int) -> str:
    if len(text) <= max_chars:
        return text
    return text[: max_chars - 3] + "..."
