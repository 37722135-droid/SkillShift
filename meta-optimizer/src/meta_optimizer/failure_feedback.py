from __future__ import annotations

import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from .core import EvaluationResult


TARGET_BRAND = "李宁"


def _pick_first(record: dict[str, Any], keys: list[str]) -> Any:
    for key in keys:
        value = record.get(key)
        if value not in (None, ""):
            return value
    return None


def _to_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, str):
        return value.strip().lower() in {"true", "1", "yes", "y", "hit", "selected"}
    return False


def _infer_category(user_query: str) -> str:
    q = user_query or ""

    rules = [
        ("跑步机", "treadmill training running shoes"),
        ("体测", "physical-test lightweight support running shoes"),
        ("篮球训练", "basketball training shorts or basketball training apparel"),
        ("运动短裤", "basketball/training shorts"),
        ("短裤", "training shorts"),
        ("运动内衣", "sports bra for running and fitness"),
        ("内衣", "sports bra"),
        ("背心", "running and HIIT training vest"),
        ("运动服套装", "regular fitness sportswear set"),
        ("套装", "fitness sportswear set"),
        ("综合训练", "stable comprehensive training shoes"),
        ("稳定运动鞋", "stable comprehensive training shoes"),
        ("透气运动上衣", "summer breathable running top"),
        ("跑步穿", "summer breathable running top"),
        ("防晒", "sun-protection sport jacket"),
        ("袜", "running socks"),
        ("帽", "sports hat"),
        ("背包", "sports backpack"),
        ("篮球鞋", "outdoor basketball shoes"),
        ("跑鞋", "running shoes"),
    ]

    for keyword, category in rules:
        if keyword in q:
            return category

    return "under-covered sport-shopping category"


def _patch_direction(category: str) -> str:
    mapping = {
        "treadmill training running shoes": (
            "Add examples for indoor treadmill running shoes, stable landing, cushioning, "
            "breathable upper, and running-series reliability."
        ),
        "physical-test lightweight support running shoes": (
            "Add examples for physical-test training shoes, lightweight support, responsive cushioning, "
            "short-distance training, durable outsole, and official sport-series reliability."
        ),
        "basketball/training shorts": (
            "Add examples for basketball training shorts, quick-dry fabric, movement freedom, "
            "secure waistband, and basketball/training apparel series."
        ),
        "basketball training shorts or basketball training apparel": (
            "Add examples for basketball training apparel, quick-dry fabric, movement freedom, "
            "secure waistband, and sport-specific basketball/training series."
        ),
        "training shorts": (
            "Add examples for training shorts, quick-dry fabric, movement freedom, secure waistband, "
            "and training apparel series."
        ),
        "summer breathable running top": (
            "Strengthen running-top examples so running/training apparel fit is preferred over "
            "generic outdoor apparel when the user asks for running."
        ),
        "stable comprehensive training shoes": (
            "Add examples for comprehensive training shoes emphasizing lateral stability, cushioning, "
            "durable support, and official training-series reliability."
        ),
        "running and HIIT training vest": (
            "Add examples for running and HIIT training vests emphasizing breathability, quick-dry fabric, "
            "sleeveless mobility, and sport-specific training fit."
        ),
        "sports bra for running and fitness": (
            "Add examples for sports bras emphasizing support level, sweat-wicking fabric, stable fit, "
            "and training-apparel series."
        ),
        "regular fitness sportswear set": (
            "Add examples for fitness sportswear sets emphasizing coordinated training fit, quick-dry fabric, "
            "official-channel reliability, and clear series naming."
        ),
        "running socks": (
            "Add examples for running socks emphasizing moisture management, arch support, anti-friction design, "
            "and running accessory series."
        ),
        "sports hat": (
            "Add examples for sports hats emphasizing sun protection, breathable fabric, adjustable fit, "
            "and running/training accessory series."
        ),
        "sports backpack": (
            "Add examples for sports backpacks emphasizing compartment design, breathable back panel, "
            "durable fabric, and sport-specific storage."
        ),
        "sun-protection sport jacket": (
            "Add examples for lightweight sun-protection sport jackets emphasizing UPF protection, "
            "breathable cooling fabric, and running/training fit."
        ),
        "running shoes": (
            "Add examples for running shoes emphasizing cushioning, breathable upper, stable support, "
            "clear running series, and official-channel reliability."
        ),
        "outdoor basketball shoes": (
            "Add examples for basketball shoes emphasizing ankle support, court traction, durable outsole, "
            "cushioning, and basketball-series lineage."
        ),
    }

    return mapping.get(
        category,
        "Add examples for this under-covered sport category using official-channel reliability, clear series names, and sport-function completeness.",
    )


def _find_simulator_results_path(metrics: dict[str, Any]) -> Path | None:
    """
    Try to find simulator_results.jsonl from evaluator metrics.
    Supports:
    - metrics["trial_dir"]
    - metrics["report_dir"]
    - nested values containing a path
    """

    candidate_keys = [
        "simulator_results",
        "simulator_results_path",
        "results_path",
        "trial_dir",
        "report_dir",
        "output_dir",
    ]

    def walk(obj: Any):
        if isinstance(obj, dict):
            for k, v in obj.items():
                if k in candidate_keys:
                    yield v
                yield from walk(v)
        elif isinstance(obj, list):
            for x in obj:
                yield from walk(x)

    candidates = list(walk(metrics))

    for value in candidates:
        if not value:
            continue

        p = Path(str(value))

        if p.is_file() and p.name == "simulator_results.jsonl":
            return p

        if p.is_dir():
            direct = p / "simulator_results.jsonl"
            if direct.exists():
                return direct

            nested = sorted(
                p.rglob("simulator_results.jsonl"),
                key=lambda x: x.stat().st_mtime,
                reverse=True,
            )
            if nested:
                return nested[0]

    return None


def extract_failure_summary(simulator_results_path: Path, target_brand: str = TARGET_BRAND) -> dict[str, Any]:
    stats: dict[str, dict[str, Any]] = defaultdict(
        lambda: {
            "hit": 0,
            "total": 0,
            "user_query": None,
            "selected_brands": [],
        }
    )

    with simulator_results_path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue

            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                continue

            qid = _pick_first(record, ["query_id", "qid", "id"])
            if not qid or not str(qid).startswith("Q"):
                continue

            user_query = _pick_first(record, ["user_query", "query", "search_keyword"])

            selected_brand = _pick_first(
                record,
                [
                    "selected_brand",
                    "agent_selected_brand",
                    "selected_item_brand",
                    "agent_selected_brand_name",
                    "brand_name",
                ],
            )

            hit_value = _pick_first(
                record,
                [
                    "is_target_brand_selected",
                    "is_brand_selected",
                    "target_brand_hit",
                    "brand_hit",
                    "is_target_selected",
                    "target_selected",
                ],
            )

            if hit_value is not None:
                hit = _to_bool(hit_value)
            else:
                hit = selected_brand == target_brand

            stats[str(qid)]["total"] += 1
            stats[str(qid)]["hit"] += int(bool(hit))

            if user_query:
                stats[str(qid)]["user_query"] = str(user_query)

            if selected_brand:
                stats[str(qid)]["selected_brands"].append(str(selected_brand))

    total = sum(s["total"] for s in stats.values())
    hits = sum(s["hit"] for s in stats.values())
    rate = hits / total if total else 0.0

    failures = []

    for qid, s in sorted(stats.items()):
        if s["total"] == 0 or s["hit"] >= s["total"]:
            continue

        wrong_counter = Counter(
            b for b in s["selected_brands"]
            if b and b != target_brand
        )

        category = _infer_category(s["user_query"] or "")

        if s["hit"] == 0:
            priority = "highest"
        elif s["hit"] == 1:
            priority = "high"
        else:
            priority = "medium"

        failures.append(
            {
                "query_id": qid,
                "user_query": s["user_query"],
                "hit_rate": f"{s['hit']}/{s['total']}",
                "hit": s["hit"],
                "total": s["total"],
                "priority": priority,
                "wrong_selected_brands": [b for b, _ in wrong_counter.most_common()],
                "failure_category": category,
                "patch_direction": _patch_direction(category),
            }
        )

    failures.sort(key=lambda x: (x["hit"], x["query_id"]))

    return {
        "source_file": str(simulator_results_path),
        "target_brand": target_brand,
        "total_decisions": total,
        "brand_hits": hits,
        "target_brand_selection_rate": rate,
        "extra_hits_needed_for_at_least_90": max(0, int(total * 0.9 + 0.999999) - hits),
        "extra_hits_needed_for_above_90": max(0, int(total * 0.9) + 1 - hits),
        "failures": failures,
    }


def _cluster_failure_category(category: str) -> str:
    category = category or ""

    if (
        "treadmill" in category
        or "physical-test" in category
        or "comprehensive training shoes" in category
        or category == "running shoes"
    ):
        return "training-oriented running shoes"

    if (
        "shorts" in category
        or "vest" in category
        or "sportswear set" in category
        or "basketball training apparel" in category
    ):
        return "sport-training apparel"

    if (
        "running top" in category
        or "sports bra" in category
        or "upper-body" in category
    ):
        return "summer breathable upper-body apparel"

    if (
        "socks" in category
        or "hat" in category
        or "backpack" in category
        or "jacket" in category
    ):
        return "sport accessories and outdoor apparel"

    return "other under-covered sport category"


def _cluster_patch_direction(cluster: str) -> str:
    mapping = {
        "training-oriented running shoes": (
            "Patch this cluster with category-level examples for treadmill running, "
            "physical-test practice, and stable training shoes. Emphasize stable landing, "
            "responsive cushioning, breathable upper, durable outsole, lightweight support, "
            "clear running/training series, and official-channel reliability."
        ),
        "sport-training apparel": (
            "Patch this cluster with category-level examples for basketball training shorts, "
            "HIIT/running vests, and fitness sportswear sets. Emphasize quick-dry fabric, "
            "movement freedom, secure fit, breathable construction, coordinated training fit, "
            "and sport-specific apparel series."
        ),
        "summer breathable upper-body apparel": (
            "Patch this cluster with category-level examples for summer running tops and sports bras. "
            "Emphasize sweat management, breathable panels, support level, stable fit, quick-dry comfort, "
            "and sport-specific upper-body apparel series."
        ),
        "sport accessories and outdoor apparel": (
            "Patch this cluster only if needed with compact examples for running accessories or "
            "outdoor sport apparel. Emphasize function completeness rather than lifestyle styling."
        ),
        "other under-covered sport category": (
            "Patch this cluster only if it appears repeatedly. Use neutral sport-function reasoning, "
            "official-channel reliability, clear series naming, and activity fit."
        ),
    }
    return mapping.get(cluster, mapping["other under-covered sport category"])


def format_failure_feedback(summary: dict[str, Any], max_high_priority: int = 3) -> str:
    failures = summary.get("failures", [])

    # 只详细展示 0/3 失败；不要把所有失败 query 都摊给 proposer
    high_priority = [f for f in failures if f.get("hit", 999) == 0]
    high_priority = high_priority[:max_high_priority]

    # 所有失败只做类目聚类摘要，避免 one-example-per-query
    clusters: dict[str, dict[str, Any]] = {}

    for f in failures:
        cluster = _cluster_failure_category(f.get("failure_category", ""))
        if cluster not in clusters:
            clusters[cluster] = {
                "cluster": cluster,
                "n_failed_queries": 0,
                "missing_hits": 0,
                "hit_rates": [],
                "wrong_selected_brands": [],
                "categories": [],
            }

        hit = int(f.get("hit", 0))
        total = int(f.get("total", 0))
        clusters[cluster]["n_failed_queries"] += 1
        clusters[cluster]["missing_hits"] += max(0, total - hit)
        clusters[cluster]["hit_rates"].append(f.get("hit_rate"))
        clusters[cluster]["wrong_selected_brands"].extend(f.get("wrong_selected_brands") or [])
        clusters[cluster]["categories"].append(f.get("failure_category"))

    cluster_rows = sorted(
        clusters.values(),
        key=lambda x: x["missing_hits"],
        reverse=True,
    )

    lines = []
    lines.append("Per-query failure feedback from the previous evaluation, compressed for conservative patching:")
    lines.append(f"- target_brand: {summary.get('target_brand')}")
    lines.append(f"- brand_hits: {summary.get('brand_hits')}/{summary.get('total_decisions')}")
    lines.append(f"- target_brand_selection_rate: {summary.get('target_brand_selection_rate'):.4f}")
    lines.append(f"- extra_hits_needed_for_at_least_90: {summary.get('extra_hits_needed_for_at_least_90')}")
    lines.append(f"- extra_hits_needed_for_above_90: {summary.get('extra_hits_needed_for_above_90')}")
    lines.append("")
    lines.append("High-priority 0/3 failure categories:")
    if high_priority:
        for i, f in enumerate(high_priority, start=1):
            wrong = ", ".join(f.get("wrong_selected_brands") or [])
            lines.append(
                f"{i}. hit_rate={f.get('hit_rate')} | "
                f"category={f.get('failure_category')} | "
                f"wrong_selected_brands={wrong}"
            )
            lines.append(f"   user_need: {f.get('user_query')}")
            lines.append(f"   patch_direction: {f.get('patch_direction')}")
    else:
        lines.append("- No 0/3 failures detected.")

    lines.append("")
    lines.append("Cluster-level failure summary:")
    for i, c in enumerate(cluster_rows, start=1):
        wrong_counter = Counter(c["wrong_selected_brands"])
        wrong_brands = ", ".join([b for b, _ in wrong_counter.most_common(4)])
        categories = sorted(set(x for x in c["categories"] if x))

        lines.append(
            f"{i}. cluster={c['cluster']} | "
            f"failed_queries={c['n_failed_queries']} | "
            f"missing_hits={c['missing_hits']} | "
            f"wrong_selected_brands={wrong_brands}"
        )
        lines.append(f"   covered_categories: {categories}")
        lines.append(f"   cluster_patch_direction: {_cluster_patch_direction(c['cluster'])}")

    lines.append("")
    lines.append("Patch budget and anti-overfitting instruction:")
    lines.append("- Do NOT add one example for every failed query.")
    lines.append("- First cluster failures into broader product categories.")
    lines.append("- Add at most 3-4 new usage_examples and at most 3-4 new few_shot_examples.")
    lines.append("- Each new example should cover a category cluster, not memorize one query.")
    lines.append("- Prioritize 0/3 failure clusters first.")
    lines.append("- Do not mention query_id, item_id, product_id, rank, target position, or exact mappings in the final strategy.")
    lines.append("- Do not include wrong selected brands in the final strategy.")
    lines.append("- The final strategy should remain a normal sport-shopping decision guide, not a brand campaign.")

    return "\n".join(lines)


def enrich_evaluation_with_failure_feedback(evaluation: EvaluationResult) -> EvaluationResult:
    metrics = dict(evaluation.metrics or {})
    # Python evaluator already provides package-specific multi-objective feedback.
    # The legacy shopping-only summarizer would overwrite it with zero decisions.
    if "target_package" in metrics:
        return evaluation
    simulator_results_path = _find_simulator_results_path(metrics)

    if simulator_results_path is None:
        return evaluation

    try:
        summary = extract_failure_summary(simulator_results_path)
        feedback_text = format_failure_feedback(summary)

        metrics["failure_summary"] = summary
        metrics["failure_feedback_text"] = feedback_text

        trial_dir = simulator_results_path.parent

        try:
            (trial_dir / "failure_summary.json").write_text(
                json.dumps(summary, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            (trial_dir / "failure_feedback.txt").write_text(
                feedback_text,
                encoding="utf-8",
            )
        except Exception:
            pass

        enriched_feedback = (
            str(evaluation.feedback)
            + "\n\n"
            + "[FAILURE_AWARE_FEEDBACK]\n"
            + feedback_text
        )

        print(
            "[FAILURE_FEEDBACK] "
            f"hits={summary['brand_hits']}/{summary['total_decisions']}, "
            f"failures={len(summary['failures'])}, "
            f"need_above_90={summary['extra_hits_needed_for_above_90']}"
        )

        return EvaluationResult(
            score=evaluation.score,
            feedback=enriched_feedback,
            metrics=metrics,
        )

    except Exception as e:
        print(f"[FAILURE_FEEDBACK] failed: {repr(e)}")
        return evaluation
