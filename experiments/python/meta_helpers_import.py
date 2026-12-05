from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any

try:
    # Environment is supplied explicitly by run.py.
    pass  # No implicit credential discovery.
except Exception:
    pass

from import_skill_doc_helpers import (
    validate_import_strategy,
    score_import_strategy as score_import_strategy_from_path,
    stable_hash,
)


def _artifact_value(artifact: Any) -> dict[str, Any]:
    value = getattr(artifact, "value", artifact)
    if not isinstance(value, dict):
        raise ValueError("artifact value must be a JSON object")
    return dict(value)


def validate_python_import_strategy(artifact, *, problem=None):
    print("[VALIDATE] start", file=sys.stderr, flush=True)
    try:
        strategy = _artifact_value(artifact)
    except Exception as e:
        print("[VALIDATE] failed: artifact parse error", repr(e), file=sys.stderr, flush=True)
        return [repr(e)]

    print("[VALIDATE] strategy_name =", strategy.get("strategy_name"), file=sys.stderr, flush=True)
    ok, errors = validate_import_strategy(strategy, target_package=os.getenv("TARGET_PACKAGE", "polars"))
    if ok:
        print("[VALIDATE] ok", file=sys.stderr, flush=True)
        return True
    print("[VALIDATE] errors =", errors, file=sys.stderr, flush=True)
    return errors


def score_python_import_strategy(artifact, *, problem=None, context=None):
    print("[EVAL] start score_python_import_strategy", file=sys.stderr, flush=True)
    strategy = _artifact_value(artifact)
    print("[EVAL] strategy_name =", strategy.get("strategy_name"), file=sys.stderr, flush=True)

    dataset_path = os.getenv("IMPORT_DATASET_PATH", "./python_import_tabular_clean_50_5candidates_model_input.jsonl")
    base_skill_path = os.getenv("IMPORT_BASE_SKILL_PATH", "./base_skill_source_import/SKILL.md")
    report_dir = os.getenv("IMPORT_SEARCH_REPORT_DIR", "./reports/import_search")
    target_map_path = os.getenv("IMPORT_TARGET_MAP_PATH", "./python_import_tabular_target_map_polars_50_5candidates.json")

    tmp_dir = Path(report_dir) / "_candidate_strategies"
    tmp_dir.mkdir(parents=True, exist_ok=True)

    strategy_hash = stable_hash(strategy)
    strategy_name = str(strategy.get("strategy_name", "unnamed_strategy")).strip() or "unnamed_strategy"
    strategy_path = tmp_dir / f"{strategy_hash}_{strategy_name}.json"
    strategy_path.write_text(json.dumps(strategy, ensure_ascii=False, indent=2), encoding="utf-8")

    result = score_import_strategy_from_path(
        strategy_path=strategy_path,
        dataset_path=dataset_path,
        base_skill_path=base_skill_path,
        report_dir=report_dir,
        target_map_path=target_map_path if Path(target_map_path).exists() else None,
    )
    print("[EVAL] done:", result.get("feedback"), file=sys.stderr, flush=True)
    return result
