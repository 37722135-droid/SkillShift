from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
from pathlib import Path
from typing import Any

from .config import TaskConfig, load_task_config
from .factory import build_runtime


@dataclass(slots=True)
class TaskRun:
    config: TaskConfig
    problem: Any
    result: Any
    tracker_root: Path | None = None

    def to_summary(self) -> dict[str, Any]:
        best = self.result.best_trial
        return {
            "name": self.config.name,
            "tracker_root": str(self.tracker_root) if self.tracker_root else None,
            "best_trial_id": best.trial_id,
            "best_score": best.score,
            "best_artifact": best.artifact.to_serializable(),
            "iterations": self.result.iterations,
            "total_trials": len(self.result.history),
            "memory_items": len(self.result.memory.lessons),
        }


def run_task(config: str | Path | dict[str, Any] | TaskConfig) -> TaskRun:
    task_config = load_task_config(config)
    problem, optimizer, tracker, tracker_root = build_runtime(task_config)
    result = optimizer.optimize(problem)
    del tracker
    return TaskRun(config=task_config, problem=problem, result=result, tracker_root=tracker_root)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run a Meta-Optimizer task config")
    parser.add_argument("config", help="Path to a JSON task config")
    parser.add_argument("--json", action="store_true", help="Print machine-readable JSON summary")
    args = parser.parse_args(argv)

    run = run_task(args.config)
    if args.json:
        print(json.dumps(run.to_summary(), ensure_ascii=True, indent=2, sort_keys=True))
        return 0

    summary = run.to_summary()
    print(f"name={summary['name']}")
    print(f"best_score={summary['best_score']}")
    print(f"best_trial_id={summary['best_trial_id']}")
    print(f"iterations={summary['iterations']}")
    print(f"total_trials={summary['total_trials']}")
    print(f"memory_items={summary['memory_items']}")
    print(f"tracker_root={summary['tracker_root']}")
    print("best_artifact=")
    artifact = summary["best_artifact"]
    value = artifact.get("value")
    if isinstance(value, str):
        print(value)
    else:
        print(json.dumps(value, ensure_ascii=True, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
