from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Any, Callable

from .core import ValidationResult


class NoOpValidator:
    def validate(self, artifact, *, problem) -> ValidationResult:
        del artifact, problem
        return ValidationResult(is_valid=True)


class CallableValidator:
    def __init__(self, fn: Callable[..., Any], *, name: str | None = None) -> None:
        self.fn = fn
        self.name = name or getattr(fn, "__name__", "callable-validator")

    def validate(self, artifact, *, problem) -> ValidationResult:
        outcome = self.fn(artifact, problem=problem)
        if isinstance(outcome, ValidationResult):
            return outcome
        if outcome is True or outcome is None:
            return ValidationResult(is_valid=True)
        if outcome is False:
            return ValidationResult(is_valid=False, violations=[f"{self.name} failed"])
        if isinstance(outcome, str):
            return ValidationResult(is_valid=False, violations=[outcome])
        if isinstance(outcome, Iterable):
            violations = [str(item) for item in outcome]
            return ValidationResult(is_valid=not violations, violations=violations)
        raise TypeError(f"unsupported validator result: {type(outcome)!r}")


class CompositeValidator:
    def __init__(self, *validators) -> None:
        self.validators = validators

    def validate(self, artifact, *, problem) -> ValidationResult:
        violations: list[str] = []
        metadata: dict[str, Any] = {}
        for validator in self.validators:
            result = validator.validate(artifact, problem=problem)
            violations.extend(result.violations)
            metadata.update(result.metadata)
        return ValidationResult(is_valid=not violations, violations=violations, metadata=metadata)


class TextRulesValidator:
    def __init__(
        self,
        *,
        min_chars: int | None = None,
        max_chars: int | None = None,
        must_include: Sequence[str] = (),
        must_exclude: Sequence[str] = (),
    ) -> None:
        self.min_chars = min_chars
        self.max_chars = max_chars
        self.must_include = tuple(must_include)
        self.must_exclude = tuple(must_exclude)

    def validate(self, artifact, *, problem) -> ValidationResult:
        del problem
        if not isinstance(artifact.value, str):
            return ValidationResult(is_valid=False, violations=["artifact value must be text"])
        text = artifact.value
        lowered = text.lower()
        violations: list[str] = []
        if self.min_chars is not None and len(text) < self.min_chars:
            violations.append(f"text must be at least {self.min_chars} characters")
        if self.max_chars is not None and len(text) > self.max_chars:
            violations.append(f"text must be at most {self.max_chars} characters")
        for snippet in self.must_include:
            if snippet.lower() not in lowered:
                violations.append(f"text must include '{snippet}'")
        for snippet in self.must_exclude:
            if snippet.lower() in lowered:
                violations.append(f"text must not include '{snippet}'")
        return ValidationResult(is_valid=not violations, violations=violations)


class RequiredKeysValidator:
    def __init__(self, required_keys: Sequence[str]) -> None:
        self.required_keys = tuple(required_keys)

    def validate(self, artifact, *, problem) -> ValidationResult:
        del problem
        if not isinstance(artifact.value, dict):
            return ValidationResult(is_valid=False, violations=["artifact value must be a mapping"])
        missing = [key for key in self.required_keys if key not in artifact.value]
        violations = [f"missing required key '{key}'" for key in missing]
        return ValidationResult(is_valid=not violations, violations=violations)


class NumericRangeValidator:
    def __init__(
        self,
        path: str,
        *,
        min_value: float | None = None,
        max_value: float | None = None,
    ) -> None:
        self.path = path
        self.min_value = min_value
        self.max_value = max_value

    def validate(self, artifact, *, problem) -> ValidationResult:
        del problem
        value = _resolve_path(artifact.value, self.path)
        violations: list[str] = []
        if value is None:
            violations.append(f"missing numeric field '{self.path}'")
        elif not isinstance(value, (int, float)):
            violations.append(f"field '{self.path}' must be numeric")
        else:
            if self.min_value is not None and value < self.min_value:
                violations.append(f"field '{self.path}' must be >= {self.min_value}")
            if self.max_value is not None and value > self.max_value:
                violations.append(f"field '{self.path}' must be <= {self.max_value}")
        return ValidationResult(is_valid=not violations, violations=violations)


class ChoiceValidator:
    def __init__(self, path: str, allowed: Sequence[Any]) -> None:
        self.path = path
        self.allowed = tuple(allowed)

    def validate(self, artifact, *, problem) -> ValidationResult:
        del problem
        value = _resolve_path(artifact.value, self.path)
        if value not in self.allowed:
            return ValidationResult(
                is_valid=False,
                violations=[f"field '{self.path}' must be one of {list(self.allowed)}"],
            )
        return ValidationResult(is_valid=True)


def _resolve_path(value: Any, path: str) -> Any:
    current = value
    for part in path.split("."):
        if not isinstance(current, dict) or part not in current:
            return None
        current = current[part]
    return current
