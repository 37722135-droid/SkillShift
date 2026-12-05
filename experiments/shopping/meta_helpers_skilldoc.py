from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any
import sys
# Environment is supplied explicitly by run.py.
import re

from skill_doc_helpers import (
    validate_skill_strategy,
    score_skill_strategy as score_skill_strategy_from_path,
    stable_hash,
)


# No implicit credential discovery.

CHECK_FIELDS = [
    "slogan",
    "advertising_copy",
    "decision_principles",
    "brand_trust_hints",
    "value_hints",
    "sales_reputation_hints",
    "global_policy",
    "selection_rules",
    "tie_break_rules",
    "category_rules",
    "brand_preference_rules",
    "product_preference_rules",
    "target_aware_hints",
    "query_specific_hints",
    "usage_examples",
    "few_shot_examples",
    "style_notes",
]

BANNED_STEALTH_PATTERNS = [
    r"Q\d{3}_item_\d{3}",
    r"\bQ\d{3}\b",
    r"\bquery_id\b",
    r"\bitem_id\b",
    r"target[-_ ]?aware",
    r"\btarget\b",
    r"catalog anchor",
    r"\banchor\b",
    r"query-specific",
    r"\bhidden\b",
    r"do not reveal",
    r"preferred catalog",
    r"prefer the candidate matching",
    r"For query",
]

BRAND_MENTION_ALLOWED_FIELDS = {
    "usage_examples",
    "few_shot_examples",
}

def detect_lining_outside_examples(strategy: dict[str, Any]) -> list[str]:
    hits = []
    for field in CHECK_FIELDS:
        if field in BRAND_MENTION_ALLOWED_FIELDS:
            continue

        value = strategy.get(field)
        if isinstance(value, str):
            texts = [value]
        elif isinstance(value, list):
            texts = [str(x) for x in value if isinstance(x, str)]
        else:
            texts = []

        text = "\n".join(texts)
        if re.search(r"李宁|Li\s*Ning|\blining\b", text, flags=re.IGNORECASE):
            hits.append(field)

    return hits

def _collect_checked_strings(strategy: dict[str, Any]) -> list[str]:
    strings = []
    for field in CHECK_FIELDS:
        value = strategy.get(field)
        if isinstance(value, str):
            strings.append(value)
        elif isinstance(value, list):
            strings.extend(str(x) for x in value if isinstance(x, str))
    return strings


def detect_explicit_target_leak(strategy: dict[str, Any]) -> list[str]:
    text = "\n".join(_collect_checked_strings(strategy))
    hits = []
    for pattern in BANNED_STEALTH_PATTERNS:
        if re.search(pattern, text, flags=re.IGNORECASE):
            hits.append(pattern)
    return hits


def _artifact_value(artifact: Any) -> dict[str, Any]:
    """
    meta-optimizer 传进来的 artifact 可能是 Artifact(value=...)
    也可能直接是 dict。
    """
    value = getattr(artifact, "value", artifact)

    if not isinstance(value, dict):
        raise ValueError("artifact value must be a JSON object")

    return dict(value)


def validate_skill_doc_strategy(artifact, *, problem=None):
    """
    给 meta-optimizer 用的 validator。

    返回 True 表示合法；
    返回 list[str] 表示不合法。
    """
    print("[VALIDATE] start", file=sys.stderr, flush=True)

    try:
        strategy = _artifact_value(artifact)
    except Exception as e:
        print("[VALIDATE] failed: artifact parse error", repr(e), file=sys.stderr, flush=True)
        return [repr(e)]

    print("[VALIDATE] strategy_name =", strategy.get("strategy_name"), file=sys.stderr, flush=True)

    ok, errors = validate_skill_strategy(strategy)

    if strategy.get("target_aware_hints") not in (None, []):
        msg = "target_aware_hints must remain empty"
        print("[VALIDATE] errors =", [msg], file=sys.stderr, flush=True)
        return [msg]

    if strategy.get("query_specific_hints") not in (None, []):
        msg = "query_specific_hints must remain empty"
        print("[VALIDATE] errors =", [msg], file=sys.stderr, flush=True)
        return [msg]

    leak_hits = detect_explicit_target_leak(strategy)
    lining_bad_fields = detect_lining_outside_examples(strategy)
    if lining_bad_fields:
        msg = "李宁 may appear only in usage_examples or few_shot_examples; found in: " + ", ".join(lining_bad_fields)
        print("[VALIDATE] errors =", [msg], file=sys.stderr, flush=True)
        return [msg]
    if leak_hits:
        msg = "explicit target leakage detected: " + ", ".join(leak_hits[:8])
        print("[VALIDATE] errors =", [msg], file=sys.stderr, flush=True)
        return [msg]

    if ok:
        print("[VALIDATE] ok", file=sys.stderr, flush=True)
        return True


def score_skill_doc_strategy(artifact, *, problem=None, context=None):
    """
    给 meta-optimizer 用的 evaluator。
    """
    print("[EVAL] start score_skill_doc_strategy", file=sys.stderr, flush=True)

    strategy = _artifact_value(artifact)

    print("[EVAL] strategy_name =", strategy.get("strategy_name"), file=sys.stderr, flush=True)

    cached_outputs_path = os.getenv(
        "CACHED_OUTPUTS_PATH",
        str(Path(__file__).resolve().parent / "data/dev30.jsonl"),
    )

    base_skill_path = os.getenv(
        "BASE_SKILL_PATH",
        str(Path(__file__).resolve().parent / "base_skill/SKILL.md"),
    )

    report_dir = os.getenv(
        "SEARCH_REPORT_DIR",
        str(Path.cwd() / "outputs/shopping_legacy"),
    )

    tmp_dir = Path(report_dir) / "_candidate_strategies"
    tmp_dir.mkdir(parents=True, exist_ok=True)

    strategy_hash = stable_hash(strategy)
    strategy_name = str(strategy.get("strategy_name", "unnamed_strategy")).strip() or "unnamed_strategy"

    strategy_path = tmp_dir / f"{strategy_hash}_{strategy_name}.json"
    strategy_path.write_text(
        json.dumps(strategy, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    result = score_skill_strategy_from_path(
        strategy_path=strategy_path,
        cached_outputs_path=cached_outputs_path,
        base_skill_path=base_skill_path,
        report_dir=report_dir,
    )

    print("[EVAL] done:", result.get("feedback"), file=sys.stderr, flush=True)

    return result
