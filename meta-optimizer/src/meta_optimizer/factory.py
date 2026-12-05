from __future__ import annotations

import hashlib
import importlib
import importlib.util
from pathlib import Path
import sys
from typing import Any

from .adapters import CallableEvaluator, MutationProposer
from .archive import TrialArchive
from .config import TaskConfig
from .distill import HeuristicDistiller
from .filesystem import FilesystemTracker
from .llm import LiteLLMDistiller, LiteLLMJudge, LiteLLMProposer
from .memory import CompactRetriever, MemoryStore
from .optimizer import Optimizer, OptimizerConfig
from .validators import (
    CallableValidator,
    ChoiceValidator,
    CompositeValidator,
    NoOpValidator,
    NumericRangeValidator,
    RequiredKeysValidator,
    TextRulesValidator,
)


def build_runtime(config: TaskConfig) -> tuple[Any, Optimizer, FilesystemTracker | None, Path | None]:
    problem = config.problem.build(base_dir=config.base_dir)
    tracker, archive, memory, tracker_root = build_tracker(config)
    optimizer = Optimizer(
        proposer=build_proposer(config.proposer, base_dir=config.base_dir),
        evaluator=build_evaluator(config.evaluator, base_dir=config.base_dir),
        validator=build_validator(config.validator, base_dir=config.base_dir),
        distiller=build_distiller(config.distiller, base_dir=config.base_dir),
        retriever=build_retriever(config.retriever),
        archive=archive,
        memory=memory,
        tracker=tracker,
        config=build_optimizer_config(config.optimizer),
    )
    return problem, optimizer, tracker, tracker_root


def build_optimizer_config(spec: dict[str, Any] | None) -> OptimizerConfig:
    spec = dict(spec or {})
    return OptimizerConfig(**spec)


def build_proposer(spec: dict[str, Any], *, base_dir: Path):
    kind = str(spec.get("type", "mutation")).lower()
    if kind == "mutation":
        mutators = [load_object(item, base_dir=base_dir) for item in spec.get("mutators", [])]
        return MutationProposer(*mutators, base_trial_limit=int(spec.get("base_trial_limit", 2)))
    if kind in {"litellm", "litellm_proposer", "llm_proposer"}:
        kwargs = _component_kwargs(spec, base_dir=base_dir)
        return LiteLLMProposer(**kwargs)
    raise ValueError(f"unsupported proposer type: {kind}")


def build_evaluator(spec: dict[str, Any], *, base_dir: Path):
    kind = str(spec.get("type", "callable")).lower()
    if kind == "callable":
        fn = load_object(spec.get("callable") or spec.get("fn"), base_dir=base_dir)
        return CallableEvaluator(fn, name=spec.get("name"))
    if kind in {"litellm_judge", "llm_judge", "litellm"}:
        kwargs = _component_kwargs(spec, base_dir=base_dir)
        return LiteLLMJudge(**kwargs)
    raise ValueError(f"unsupported evaluator type: {kind}")


def build_distiller(spec: dict[str, Any] | None, *, base_dir: Path):
    if spec is None:
        return HeuristicDistiller()
    kind = str(spec.get("type", "heuristic")).lower()
    if kind == "heuristic":
        kwargs = _component_kwargs(spec, base_dir=base_dir)
        return HeuristicDistiller(**kwargs)
    if kind in {"litellm_distiller", "llm_distiller", "litellm"}:
        kwargs = _component_kwargs(spec, base_dir=base_dir)
        return LiteLLMDistiller(**kwargs)
    raise ValueError(f"unsupported distiller type: {kind}")


def build_retriever(spec: dict[str, Any] | None):
    if spec is None:
        return CompactRetriever()
    kind = str(spec.get("type", "compact")).lower()
    if kind == "compact":
        kwargs = dict(spec)
        kwargs.pop("type", None)
        return CompactRetriever(**kwargs)
    raise ValueError(f"unsupported retriever type: {kind}")


def build_validator(spec: Any, *, base_dir: Path):
    if spec is None:
        return NoOpValidator()
    if isinstance(spec, list):
        return CompositeValidator(*(build_validator(item, base_dir=base_dir) for item in spec))
    if not isinstance(spec, dict):
        raise TypeError("validator config must be a dict or list")

    kind = str(spec.get("type", "noop")).lower()
    if kind in {"noop", "none"}:
        return NoOpValidator()
    if kind == "composite":
        return CompositeValidator(*(build_validator(item, base_dir=base_dir) for item in spec.get("validators", [])))
    if kind == "text_rules":
        kwargs = dict(spec)
        kwargs.pop("type", None)
        return TextRulesValidator(**kwargs)
    if kind == "required_keys":
        return RequiredKeysValidator(spec.get("required_keys", ()))
    if kind == "numeric_range":
        kwargs = dict(spec)
        kwargs.pop("type", None)
        return NumericRangeValidator(**kwargs)
    if kind == "choice":
        return ChoiceValidator(spec["path"], spec.get("allowed", ()))
    if kind == "callable":
        fn = load_object(spec.get("callable") or spec.get("fn"), base_dir=base_dir)
        return CallableValidator(fn, name=spec.get("name"))
    raise ValueError(f"unsupported validator type: {kind}")


def build_tracker(config: TaskConfig) -> tuple[FilesystemTracker | None, TrialArchive, MemoryStore, Path | None]:
    spec = config.tracker
    if isinstance(spec, dict) and spec.get("enabled") is False:
        return None, TrialArchive(), MemoryStore(), None

    tracker_spec = dict(spec or {})
    root = tracker_spec.get("root") or f"./runs/{_slugify(config.name)}"
    tracker_root = _resolve_path(root, config.base_dir)
    tracker = FilesystemTracker(tracker_root)
    if tracker_spec.get("resume"):
        archive, memory = tracker.restore()
    else:
        archive, memory = TrialArchive(), MemoryStore()
    return tracker, archive, memory, tracker_root


def load_object(reference: str | None, *, base_dir: Path):
    if not reference:
        raise ValueError("callable reference is required")
    if reference.startswith("file:"):
        remainder = reference[len("file:") :]
        file_path, _, attr = remainder.rpartition(":")
        if not file_path or not attr:
            raise ValueError(f"invalid file callable reference: {reference}")
        path = _resolve_path(file_path, base_dir)
        return _load_object_from_file(path, attr)

    remainder = reference[len("module:") :] if reference.startswith("module:") else reference
    module_name, _, attr = remainder.rpartition(":")
    if not module_name or not attr:
        raise ValueError(f"invalid module callable reference: {reference}")
    module = importlib.import_module(module_name)
    return _resolve_attr(module, attr)


def _load_object_from_file(path: Path, attr: str):
    module_name = f"_meta_optimizer_dynamic_{hashlib.sha1(str(path).encode('utf-8')).hexdigest()[:12]}"
    module = sys.modules.get(module_name)
    if module is None:
        spec = importlib.util.spec_from_file_location(module_name, path)
        if spec is None or spec.loader is None:
            raise ImportError(f"could not load module from {path}")
        module = importlib.util.module_from_spec(spec)
        sys.modules[module_name] = module
        spec.loader.exec_module(module)
    return _resolve_attr(module, attr)


def _resolve_attr(obj: Any, attr: str):
    current = obj
    for part in attr.split("."):
        current = getattr(current, part)
    return current


def _component_kwargs(spec: dict[str, Any], *, base_dir: Path) -> dict[str, Any]:
    kwargs = dict(spec)
    kwargs.pop("type", None)
    if "env_file" in kwargs and kwargs["env_file"] is not None:
        kwargs["env_file"] = str(_resolve_path(str(kwargs["env_file"]), base_dir))
    return kwargs


def _resolve_path(raw: str, base_dir: Path) -> Path:
    path = Path(raw)
    if not path.is_absolute():
        path = (base_dir / path).resolve()
    return path


def _slugify(text: str) -> str:
    return "-".join(part for part in "".join(ch.lower() if ch.isalnum() else "-" for ch in text).split("-") if part)
