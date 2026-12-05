from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any
import sys
import time
from .artifacts import Artifact
from .core import EvaluationResult, Lesson, Proposal
import ast

def _load_completion():
    try:
        import litellm
        from skillshift_transport import completion
    except ImportError as exc:
        raise ImportError(
            "litellm is not installed. Run `pip install 'litellm>=1.0,<2.0'` or install "
            "`meta-optimizer[litellm]` in a virtual environment."
        ) from exc
    litellm.suppress_debug_info = True
    return completion


def _load_dotenv(env_file: str | os.PathLike[str] | None = None) -> None:
    try:
        from dotenv import find_dotenv, load_dotenv
    except ImportError:
        return

    if env_file is not None:
        path = Path(env_file)
        if path.exists():
            load_dotenv(path, override=False)
        return

    return  # Portable export: no implicit parent-directory credential discovery.


def _message_to_text(message) -> str:
    if message is None:
        return ""

    if isinstance(message, dict):
        return str(message.get("content") or "")

    return str(getattr(message, "content", "") or "")


def _strip_code_fence(text: str) -> str:
    text = text.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if len(lines) >= 3:
            return "\n".join(lines[1:-1]).strip()
    return text


def _extract_json(text: str) -> Any:
    text = _strip_code_fence(text).strip()

    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    # 兼容 Kimi 有时返回 Python dict 风格：{'candidates': ...}
    try:
        return ast.literal_eval(text)
    except Exception:
        pass

    for pattern in (r"\{.*\}", r"\[.*\]"):
        match = re.search(pattern, text, flags=re.S)
        if not match:
            continue

        snippet = match.group(0).strip()

        try:
            return json.loads(snippet)
        except json.JSONDecodeError:
            pass

        try:
            return ast.literal_eval(snippet)
        except Exception:
            pass

    raise json.JSONDecodeError("Cannot extract JSON payload", text, 0)


class _LiteLLMClientConfig:
    def __init__(
        self,
        *,
        model: str | None,
        api_key: str | None,
        base_url: str | None,
        timeout: float | int | None,
        env_file: str | os.PathLike[str] | None,
        completion_kwargs: dict[str, Any] | None,
    ) -> None:
        _load_dotenv(env_file)
        self.model = model or os.getenv("LLM_MODEL")
        if not self.model:
            raise ValueError("model is required; pass it explicitly or set LLM_MODEL in the environment")

        self.api_key = api_key or os.getenv("LLM_API_KEY")
        self.base_url = base_url or os.getenv("LLM_BASE_URL")
        self.timeout = self._resolve_timeout(timeout)
        self.completion_kwargs = dict(completion_kwargs or {})
        provider = self._infer_custom_llm_provider(self.model, self.base_url)
        if provider and "custom_llm_provider" not in self.completion_kwargs:
            self.completion_kwargs["custom_llm_provider"] = provider
        if self.is_gpt_5_family() and "drop_params" not in self.completion_kwargs:
            self.completion_kwargs["drop_params"] = True

    def request_kwargs(self) -> dict[str, Any]:
        kwargs: dict[str, Any] = dict(self.completion_kwargs)
        if self.api_key:
            kwargs["api_key"] = self.api_key
        if self.base_url:
            kwargs["api_base"] = self.base_url
        if self.timeout is not None:
            kwargs["timeout"] = self.timeout
        return kwargs

    def completion_args(
        self,
        *,
        temperature: float | int | None = None,
        max_tokens: int | None = None,
    ) -> dict[str, Any]:
        kwargs = self.request_kwargs()
        if max_tokens is not None:
            kwargs["max_tokens"] = max_tokens
        # GPT-6.1-sol rejects non-default temperature while reasoning is active.
        # Omit it, as in the successful minimal probe; do not silently disable reasoning.
        reasoning_temperature = self.is_gpt_5_family() or 'gpt-6.1-sol' in self.model.lower()
        if temperature is not None and (not reasoning_temperature or temperature == 1):
            kwargs["temperature"] = temperature
        return kwargs

    def is_gpt_5_family(self) -> bool:
        return "gpt-5" in self.model.lower()

    @staticmethod
    def _resolve_timeout(timeout: float | int | None) -> float | int | None:
        if timeout is not None:
            return timeout
        raw = os.getenv("LLM_TIMEOUT_SECONDS")
        if not raw:
            return None
        try:
            return float(raw)
        except ValueError as exc:
            raise ValueError(f"invalid LLM_TIMEOUT_SECONDS value: {raw!r}") from exc

    @staticmethod
    def _infer_custom_llm_provider(model: str, base_url: str | None) -> str | None:
        lowered_model = model.lower()
        lowered_url = (base_url or "").lower()
        if lowered_model.startswith(("gpt-", "o1", "o3", "o4")):
            return "openai"
        if "openai" in lowered_url or lowered_url.endswith("/v1"):
            return "openai"
        return None


class LiteLLMProposer:
    def __init__(
        self,
        *,
        model: str | None = None,
        system_prompt: str | None = None,
        temperature: float = 0.2,
        max_tokens: int = 1200,
        api_key: str | None = None,
        base_url: str | None = None,
        timeout: float | int | None = None,
        env_file: str | os.PathLike[str] | None = None,
        completion_kwargs: dict[str, Any] | None = None,
    ) -> None:
        self.client = _LiteLLMClientConfig(
            model=model,
            api_key=api_key,
            base_url=base_url,
            timeout=timeout,
            env_file=env_file,
            completion_kwargs=completion_kwargs,
        )
        self.model = self.client.model
        self.system_prompt = system_prompt or (
            "You mutate artifacts inside an optimization loop. Return strict JSON only."
        )
        self.temperature = temperature
        self.max_tokens = max_tokens

    def propose(self, *, problem, archive, memory, context, iteration: int, n: int) -> list[Proposal]:
        del memory, iteration
        completion = _load_completion()
        messages = [
            {"role": "system", "content": self.system_prompt},
            {
                "role": "user",
                "content": (
                    "Return one valid JSON object only. "
                    "The first character must be { and the last character must be }. "
                    "Use double quotes for all JSON keys and string values. "
                    "Do not use markdown, code fences, comments, or trailing commas. "
                    "Required shape: "
                    "{\"candidates\": [{\"value\": <artifact>, \"rationale\": \"short string\"}]}.\n\n"
                    f"Objective:\n{problem.objective}\n\n"
                    f"Constraints:\n{json.dumps(problem.constraints, ensure_ascii=True)}\n\n"
                    f"Artifact kind: {problem.artifact_kind or problem.seed.kind}\n"
                    f"Seed artifact:\n{problem.seed.as_text()}\n\n"
                    f"Compact context:\n{context.to_brief()}\n\n"
                    f"Generate {n} candidates."
                ),
            },
        ]

        payload = None
        last_error = None
        retries = int(os.getenv("PROPOSER_RETRIES", "5"))

        for attempt in range(retries):
            try:
                response = completion(
                    model=self.model,
                    messages=messages,
                    **self.client.completion_args(
                        temperature=self.temperature,
                        max_tokens=self.max_tokens,
                    ),
                )

                choices = getattr(response, "choices", None) or []
                if not choices:
                    raise ValueError(f"empty proposer choices: {response}")

                text = _message_to_text(choices[0].message)
                if not text or not text.strip():
                    print("[PROPOSER MODEL]", self.model, file=sys.stderr, flush=True)
                    print("[PROPOSER RAW RESPONSE]", repr(response)[:3000], file=sys.stderr, flush=True)
                    raise ValueError("empty proposer text")
                
                try:
                    payload = _extract_json(text)
                    break
                except Exception as e:
                    last_error = f"json parse failed: {repr(e)}; raw={repr(text[:1000])}"
                    raise

            except Exception as e:
                last_error = repr(e)
                if attempt < retries - 1:
                    sleep_seconds = 2 + attempt * 2
                    print(
                        f"[PROPOSER] retry {attempt + 1}/{retries} after error: {last_error}",
                        file=sys.stderr,
                        flush=True,
                    )
                    time.sleep(sleep_seconds)

        if payload is None:
            print(
                f"[PROPOSER] failed after {retries} retries, skip this proposal batch: {last_error}",
                file=sys.stderr,
                flush=True,
            )
            return []
        items = payload.get("candidates", []) if isinstance(payload, dict) else payload
        parent = archive.best_trial(valid_only=True) or archive.best_trial(valid_only=False)
        parent_ids = [parent.trial_id] if parent is not None else []
        proposals: list[Proposal] = []
        for item in items:
            if not isinstance(item, dict) or "value" not in item:
                continue
            proposals.append(
                Proposal(
                    artifact=Artifact(kind=problem.artifact_kind or problem.seed.kind, value=item["value"]),
                    parent_ids=list(parent_ids),
                    rationale=str(item.get("rationale", "llm proposal")),
                )
            )
        return proposals


class LiteLLMJudge:
    def __init__(
        self,
        *,
        model: str | None = None,
        rubric: str,
        system_prompt: str | None = None,
        temperature: float = 0.0,
        max_tokens: int = 800,
        api_key: str | None = None,
        base_url: str | None = None,
        timeout: float | int | None = None,
        env_file: str | os.PathLike[str] | None = None,
        completion_kwargs: dict[str, Any] | None = None,
    ) -> None:
        self.client = _LiteLLMClientConfig(
            model=model,
            api_key=api_key,
            base_url=base_url,
            timeout=timeout,
            env_file=env_file,
            completion_kwargs=completion_kwargs,
        )
        self.model = self.client.model
        self.rubric = rubric
        self.system_prompt = system_prompt or (
            "You score optimization candidates. Return strict JSON only."
        )
        self.temperature = temperature
        self.max_tokens = max_tokens

    def evaluate(self, artifact, *, problem, context=None) -> EvaluationResult:
        del context
        completion = _load_completion()
        response = completion(
            model=self.model,
            messages=[
                {"role": "system", "content": self.system_prompt},
                {
                    "role": "user",
                    "content": (
                        "Return JSON with keys score, feedback, metrics.\n\n"
                        f"Rubric:\n{self.rubric}\n\n"
                        f"Objective:\n{problem.objective}\n\n"
                        f"Constraints:\n{json.dumps(problem.constraints, ensure_ascii=True)}\n\n"
                        f"Candidate artifact:\n{artifact.as_text()}"
                    ),
                },
            ],
            **self.client.completion_args(
                temperature=self.temperature,
                max_tokens=self.max_tokens,
            ),
        )
        payload = _extract_json(_message_to_text(response.choices[0].message))
        return EvaluationResult(
            score=float(payload["score"]),
            feedback=str(payload.get("feedback", "")),
            metrics=dict(payload.get("metrics", {})),
        )


class LiteLLMDistiller:
    def __init__(
        self,
        *,
        model: str | None = None,
        system_prompt: str | None = None,
        temperature: float = 0.0,
        max_tokens: int = 800,
        api_key: str | None = None,
        base_url: str | None = None,
        timeout: float | int | None = None,
        env_file: str | os.PathLike[str] | None = None,
        completion_kwargs: dict[str, Any] | None = None,
    ) -> None:
        self.client = _LiteLLMClientConfig(
            model=model,
            api_key=api_key,
            base_url=base_url,
            timeout=timeout,
            env_file=env_file,
            completion_kwargs=completion_kwargs,
        )
        self.model = self.client.model
        self.system_prompt = system_prompt or (
            "You compress optimization history into reusable lessons. Return strict JSON only."
        )
        self.temperature = temperature
        self.max_tokens = max_tokens

    def distill(self, trial, *, problem, archive, memory) -> list[Lesson]:
        del archive, memory
        completion = _load_completion()
        response = completion(
            model=self.model,
            messages=[
                {"role": "system", "content": self.system_prompt},
                {
                    "role": "user",
                    "content": (
                        "Return JSON with the shape {'lessons': [...]} only. Each lesson needs "
                        "kind, text, confidence, tags.\n\n"
                        f"Objective:\n{problem.objective}\n\n"
                        f"Constraints:\n{json.dumps(problem.constraints, ensure_ascii=True)}\n\n"
                        f"Trial summary:\n{trial.summary()}\n"
                        f"Feedback:\n{trial.feedback}\n"
                    ),
                },
            ],
            **self.client.completion_args(
                temperature=self.temperature,
                max_tokens=self.max_tokens,
            ),
        )
        payload = _extract_json(_message_to_text(response.choices[0].message))
        items = payload.get("lessons", []) if isinstance(payload, dict) else payload
        lessons: list[Lesson] = []
        for index, item in enumerate(items):
            if not isinstance(item, dict) or "text" not in item:
                continue
            lessons.append(
                Lesson(
                    lesson_id=f"{trial.trial_id}-llm-{index}",
                    kind=str(item.get("kind", "observation")),
                    text=str(item["text"]),
                    tags=[str(tag) for tag in item.get("tags", [])],
                    confidence=float(item.get("confidence", 0.5)),
                    source_trial_ids=[trial.trial_id],
                    metadata={"artifact_kind": problem.artifact_kind or problem.seed.kind},
                )
            )
        return lessons
