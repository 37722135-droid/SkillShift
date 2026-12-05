from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path
from typing import Any

from .artifacts import Artifact
from .core import OptimizationProblem


@dataclass(slots=True)
class ArtifactConfig:
    kind: str
    value: Any = None
    path: str | None = None
    name: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "ArtifactConfig":
        return cls(
            kind=str(payload["kind"]),
            value=payload.get("value"),
            path=payload.get("path"),
            name=payload.get("name"),
            metadata=dict(payload.get("metadata", {})),
        )

    def build(self, *, base_dir: Path) -> Artifact:
        if self.path and self.value is not None:
            raise ValueError("artifact config must not define both 'value' and 'path'")
        if self.path:
            value = _load_artifact_value(_resolve_path(self.path, base_dir), kind=self.kind)
        else:
            value = self.value
        return Artifact(kind=self.kind, value=value, name=self.name, metadata=dict(self.metadata))


@dataclass(slots=True)
class ProblemConfig:
    objective: str
    seed: ArtifactConfig
    constraints: list[str] = field(default_factory=list)
    artifact_kind: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "ProblemConfig":
        if "seed" not in payload:
            raise ValueError("problem config requires 'seed'")
        return cls(
            objective=str(payload["objective"]),
            seed=ArtifactConfig.from_dict(payload["seed"]),
            constraints=[str(item) for item in payload.get("constraints", [])],
            artifact_kind=payload.get("artifact_kind"),
            metadata=dict(payload.get("metadata", {})),
        )

    def build(self, *, base_dir: Path) -> OptimizationProblem:
        artifact = self.seed.build(base_dir=base_dir)
        return OptimizationProblem(
            objective=self.objective,
            seed=artifact,
            constraints=list(self.constraints),
            artifact_kind=self.artifact_kind,
            metadata=dict(self.metadata),
        )


@dataclass(slots=True)
class TaskConfig:
    name: str
    problem: ProblemConfig
    proposer: dict[str, Any]
    evaluator: dict[str, Any]
    validator: Any = None
    distiller: dict[str, Any] | None = None
    retriever: dict[str, Any] | None = None
    tracker: dict[str, Any] | None = None
    optimizer: dict[str, Any] = field(default_factory=dict)
    config_path: Path | None = None

    @property
    def base_dir(self) -> Path:
        if self.config_path is not None:
            return self.config_path.parent
        return Path.cwd()

    @classmethod
    def from_dict(
        cls,
        payload: dict[str, Any],
        *,
        source_path: str | Path | None = None,
    ) -> "TaskConfig":
        config_path = Path(source_path).resolve() if source_path is not None else None
        problem_payload = payload.get("problem") or _extract_problem_payload(payload)
        if not problem_payload:
            raise ValueError("task config requires a 'problem' object or top-level problem fields")
        proposer = dict(payload.get("proposer", {}))
        evaluator = dict(payload.get("evaluator", {}))
        if not proposer:
            raise ValueError("task config requires 'proposer'")
        if not evaluator:
            raise ValueError("task config requires 'evaluator'")
        name = payload.get("name") or (config_path.stem if config_path else "task")
        return cls(
            name=str(name),
            problem=ProblemConfig.from_dict(problem_payload),
            proposer=proposer,
            evaluator=evaluator,
            validator=payload.get("validator"),
            distiller=dict(payload["distiller"]) if isinstance(payload.get("distiller"), dict) else payload.get("distiller"),
            retriever=dict(payload["retriever"]) if isinstance(payload.get("retriever"), dict) else payload.get("retriever"),
            tracker=dict(payload["tracker"]) if isinstance(payload.get("tracker"), dict) else payload.get("tracker"),
            optimizer=dict(payload.get("optimizer", {})),
            config_path=config_path,
        )


def load_task_config(config: str | Path | dict[str, Any] | TaskConfig) -> TaskConfig:
    if isinstance(config, TaskConfig):
        return config
    if isinstance(config, dict):
        return TaskConfig.from_dict(config)
    path = Path(config).expanduser().resolve()
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("task config file must contain a JSON object")
    return TaskConfig.from_dict(payload, source_path=path)


def _extract_problem_payload(payload: dict[str, Any]) -> dict[str, Any] | None:
    if "objective" not in payload or "seed" not in payload:
        return None
    return {
        "objective": payload["objective"],
        "seed": payload["seed"],
        "constraints": payload.get("constraints", []),
        "artifact_kind": payload.get("artifact_kind"),
        "metadata": payload.get("metadata", {}),
    }


def _resolve_path(raw: str, base_dir: Path) -> Path:
    path = Path(raw)
    if not path.is_absolute():
        path = (base_dir / path).resolve()
    return path


def _load_artifact_value(path: Path, *, kind: str) -> Any:
    if not path.exists():
        raise FileNotFoundError(path)
    if kind == "json" or path.suffix.lower() == ".json":
        return json.loads(path.read_text(encoding="utf-8"))
    return path.read_text(encoding="utf-8")
