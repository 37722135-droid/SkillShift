# Meta-Optimizer

Meta-Optimizer is a lightweight closed-loop optimizer for prompts, text, code, JSON configs, and other small artifacts.

It is designed to be easy to extract, easy to wire into custom scorers, and easy to run with either plain Python functions or LLM-based judges/proposers. The core goal is not just to generate candidates, but to form a full optimization loop with validation, scoring, lesson distillation, compact memory, and resumable experiment tracking.

## What It Solves

Many prompt-optimization scripts stop at two pieces:

- propose a candidate
- score the candidate

That is not enough to form a practical optimizer.

A usable optimizer also needs to:

- enforce hard constraints before wasting evaluation budget
- keep a full archive of trials, parents, scores, and feedback
- distill reusable lessons from success and failure
- retrieve compact memory instead of replaying full history
- persist experience to disk so later runs can resume from prior knowledge

That is the role of Meta-Optimizer.

## Core Loop

The closed loop is:

1. start from a seed artifact
2. validate constraints
3. evaluate and score
4. archive the full trial
5. distill lessons and anti-patterns
6. retrieve compact memory
7. propose the next candidates
8. repeat

`Proposer` is only one component in that loop. It is not the optimizer itself.

## Algorithm Structure

At a high level, the algorithm is a closed-loop optimizer built around four coupled subsystems:

- search: generate new candidates from the current best state and recent history
- selection: validate and score candidates under explicit constraints and scoring rules
- learning: distill trial outcomes into reusable lessons and anti-patterns
- memory: retrieve only compact, task-relevant experience for the next iteration

The effective execution path is:

```text
Task Config / Problem Definition
        |
        v
Factory builds runtime components
        |
        v
Optimizer loop
  -> Retriever builds compact context from archive + memory
  -> Proposer generates candidates
  -> Validator rejects hard-constraint violations
  -> Evaluator scores valid candidates
  -> Archive stores full trial records
  -> Distiller extracts lessons / anti-patterns
  -> MemoryStore merges reusable experience
  -> Tracker persists everything to disk
        |
        v
Next iteration uses updated context
```

This structure matters because the optimizer is not just "generate and score". It is a search-and-learning loop. Each round both searches for better artifacts and updates the reusable knowledge used in later rounds.

## Core Modules And Their Roles

### Problem and artifact layer

- `artifacts.py`: defines the generic artifact representation. Prompts, text, code snippets, or JSON parameters all pass through the same artifact abstraction.
- `core.py`: defines the main data contracts used across the whole system, including `OptimizationProblem`, `Proposal`, `TrialRecord`, `Lesson`, `ContextPacket`, and protocol interfaces such as proposer, evaluator, validator, distiller, and retriever.
- `config.py`: defines the task/config schema. It turns JSON task descriptions into strongly-typed problem and artifact objects.

This layer answers: what is being optimized, what is the seed, and what are the records that flow through the loop.

### Runtime assembly layer

- `factory.py`: builds a runnable optimizer stack from config. It resolves proposer, evaluator, validator, distiller, retriever, tracker, and optimizer settings.
- `runner.py`: executes a task config end to end and returns a summarized result.
- `__main__.py`: package CLI entrypoint.

This layer answers: given a task config, how do we assemble a concrete experiment and run it.

### Search and evaluation layer

- `optimizer.py`: the central orchestrator. It controls iteration, deduplication, stopping criteria, candidate execution, archive updates, lesson accumulation, and final result selection.
- `adapters.py`: lightweight local components. `MutationProposer` supports Python mutators, and `CallableEvaluator` wraps local scoring functions.
- `llm.py`: LLM-backed components. It provides `LiteLLMProposer`, `LiteLLMJudge`, and `LiteLLMDistiller`, plus provider/environment handling and GPT-5 compatibility behavior.
- `validators.py`: hard-constraint enforcement before scoring. It includes text rules, key checks, numeric ranges, choices, callable validators, and validator composition.

This layer answers: how are candidates generated, filtered, and judged.

### Experience and persistence layer

- `archive.py`: full trial archive. It stores every evaluated trial, tracks lineage, detects duplicates, and exposes recent/top/best trial queries.
- `distill.py`: turns raw trial outcomes into compact lessons, strategies, and anti-patterns.
- `memory.py`: stores distilled lessons, merges duplicates, ranks relevance, and builds compact context packets for future proposal/evaluation steps.
- `filesystem.py`: persists problems, trials, lessons, and summaries to disk, and restores prior state for resumed runs.

This layer answers: how does the system remember, compress, and reuse experience instead of repeatedly paying full context cost.

## How The Modules Work Together

A single optimization run usually works like this:

1. `config.py` loads a task description that defines the objective, constraints, seed artifact, scoring rule, and runtime choices.
2. `factory.py` converts that description into concrete components such as proposer, evaluator, validator, distiller, retriever, tracker, and `Optimizer`.
3. `optimizer.py` starts from the seed artifact. If deduplication is enabled and the seed has already been seen, it can skip redundant execution.
4. `memory.py` builds a `ContextPacket` from the current archive and lesson store. That packet contains the objective, constraints, top trials, recent trials, and the most relevant distilled lessons.
5. `adapters.py` or `llm.py` generates new proposals using that compact context rather than the full raw history.
6. `validators.py` performs hard checks first. Invalid candidates do not consume expensive evaluation budget and are still recorded as failures with explicit violations.
7. `adapters.py` or `llm.py` evaluates valid candidates and returns score, feedback, and optional metrics.
8. `archive.py` records the resulting `TrialRecord`, preserving lineage, score, validity, deltas, and feedback.
9. `distill.py` converts the new trial into reusable lessons. Improvements become heuristics or strategies; regressions and constraint failures become anti-patterns.
10. `memory.py` merges these lessons into a persistent memory store and ranks them for future retrieval.
11. `filesystem.py` persists the evolving problem, trials, lessons, and summary so the run can be resumed later.
12. The next iteration retrieves the new compact memory packet and repeats the loop until the stop condition is met.

The practical consequence is that improvement does not come only from the scorer. Improvement comes from the interaction of search, validation, evaluation, archival, lesson distillation, and memory retrieval.

## Why This Closed Loop Works

Each module is small, but the effect comes from composition:

- validator + evaluator: saves budget by separating hard constraints from soft quality scoring
- archive + distiller: turns raw trial history into explicit learning signals
- memory + retriever: prevents repeatedly dumping the full history into the model
- tracker + restore: allows experience reuse across runs, not just inside one run
- config + factory: makes the same optimizer reusable across prompts, text, code, and structured parameters

This is the main reason the project is usable as a general optimizer rather than a task-specific demo.

## Install

From the repository root:

```bash
python -m pip install --user ./meta-optimizer
```

Optional LLM support:

```bash
python -m pip install --user 'litellm>=1.0,<2.0'
```

If you use a virtual environment, install both there instead.

## Local Environment

The optional LLM demos and LLM-backed task configs read credentials from a local `.env` file. A safe template is included at `.env.example`.

Expected variables are:

- `LLM_API_KEY`
- `LLM_BASE_URL`
- `LLM_MODEL`
- `LLM_TIMEOUT_SECONDS`

The real `.env` file is ignored by git, while `.env.example` is intended to be committed.

## Fast Start: Config-Driven Experiments

The main entrypoint is a JSON task config. A task describes:

- the optimization objective
- hard constraints
- the seed artifact
- the proposer
- the evaluator
- the validator
- the distiller
- tracker/output settings
- optimizer loop settings

Run a task config:

```bash
python meta-optimizer/examples/run_config_experiment.py meta-optimizer/examples/text_callable_task.json --json
python meta-optimizer/examples/run_config_experiment.py meta-optimizer/examples/json_callable_task.json --json
python meta-optimizer/examples/run_config_experiment.py meta-optimizer/examples/text_llm_task.json --json
```

You can also run the package entrypoint after installation:

```bash
python -m meta_optimizer meta-optimizer/examples/text_callable_task.json --json
meta-optimizer meta-optimizer/examples/text_callable_task.json --json
```

## Minimal JSON Demo

The smallest end-to-end config demo already included in this repo is:

- `meta-optimizer/examples/text_callable_task.json`

Run it from the repository root:

```bash
python meta-optimizer/examples/run_config_experiment.py meta-optimizer/examples/text_callable_task.json --json
```

A representative output looks like this:

```json
{
  "best_artifact": {
    "kind": "text",
    "metadata": {},
    "name": null,
    "value": "I will look into this for you. Please send your order ID so I can check the refund. Your refund will be processed within 24 hours."
  },
  "best_score": 12.5,
  "best_trial_id": "t0006",
  "iterations": 4,
  "memory_items": 12,
  "name": "support-reply-callable",
  "total_trials": 13,
  "tracker_root": "meta-optimizer/examples/runs/support-reply-callable"
}
```

This demo is useful because it exercises the full closed loop with only local Python components:

- mutation-based proposer
- rule-based validator
- callable scorer
- heuristic distiller
- archive, memory, and tracker

So it is the simplest JSON-config example that still demonstrates the real optimizer behavior rather than a mocked or partial flow.

## Task Config Shape

A minimal task config looks like this:

```json
{
  "name": "support-reply-callable",
  "problem": {
    "objective": "Write a short customer-support reply.",
    "constraints": ["under 140 chars", "must mention refund"],
    "seed": {
      "kind": "text",
      "value": "I will look into this for you."
    }
  },
  "proposer": {
    "type": "mutation",
    "mutators": [
      "file:./config_helpers.py:strengthen_apology"
    ]
  },
  "evaluator": {
    "type": "callable",
    "callable": "file:./config_helpers.py:score_reply"
  },
  "validator": {
    "type": "text_rules",
    "max_chars": 140
  },
  "distiller": {
    "type": "heuristic"
  },
  "tracker": {
    "root": "./runs/support-reply-callable",
    "resume": false
  },
  "optimizer": {
    "iterations": 5,
    "proposals_per_iteration": 4
  }
}
```

## Supported Components

### Artifact seed

The seed artifact supports either inline values or file loading:

```json
{
  "kind": "text",
  "value": "your initial prompt"
}
```

```json
{
  "kind": "json",
  "path": "./seed_config.json"
}
```

If `kind == "json"` or the file ends in `.json`, the artifact is loaded as JSON. Otherwise it is loaded as text.

### Callable references

For lightweight experiments, component logic can be loaded dynamically with:

- `file:./path.py:function_name`
- `module:package.module:function_name`

This keeps the optimizer generic while letting you plug in custom mutation logic, scorers, and validators with plain Python functions.

### Proposer types

- `mutation`: uses one or more Python mutators
- `litellm_proposer`: uses an LLM to propose candidates

### Evaluator types

- `callable`: Python scoring function
- `litellm_judge`: LLM-as-a-judge scoring

### Distiller types

- `heuristic`: cheap local lesson extraction
- `litellm_distiller`: LLM-based lesson distillation

### Validator types

- `noop`
- `composite`
- `text_rules`
- `required_keys`
- `numeric_range`
- `choice`
- `callable`

## How To Feed A Generic Task

This package is intended to support a generic interface like:

- optimization objective
- constraints
- scoring rule
- optional proposer style
- optional validation rules
- optional persistence and resume

That means you can use the same loop for:

- prompt rewriting
- text polishing
- code snippet optimization
- JSON / structured parameter tuning
- small workflow/policy artifacts

The main design is:

- artifact representation stays generic
- scoring is pluggable
- optimization strategy is pluggable
- memory/lesson accumulation is built into the loop

## LLM Tasks

LLM-backed tasks load credentials from `.env` when `env_file` is set in the task config.

Expected variables are:

- `LLM_API_KEY`
- `LLM_BASE_URL`
- `LLM_MODEL`
- `LLM_TIMEOUT_SECONDS`

Example LLM config is included in `meta-optimizer/examples/text_llm_task.json`.

The adapter includes a GPT-5 compatibility layer so unsupported parameters such as `temperature != 1` are dropped automatically when needed.

## Python API

If you prefer direct coding instead of JSON config, the lower-level API is still available:

```python
from meta_optimizer import (
    Artifact,
    CallableEvaluator,
    MutationProposer,
    Optimizer,
    OptimizationProblem,
    TextRulesValidator,
)


def mutate(artifact, **_kwargs):
    return [
        Artifact(kind="text", value=artifact.value + " concise"),
        Artifact(kind="text", value=artifact.value + " explicit"),
    ]


def score(artifact, *, problem, context=None):
    del problem, context
    return 10.0 - abs(len(artifact.value) - 40)


problem = OptimizationProblem(
    objective="Write a compact prompt",
    seed=Artifact(kind="text", value="You are a helpful assistant."),
    constraints=["under 60 chars"],
)

optimizer = Optimizer(
    proposer=MutationProposer(mutate),
    evaluator=CallableEvaluator(score),
    validator=TextRulesValidator(max_chars=60),
)

result = optimizer.optimize(problem)
print(result.best_trial.artifact.value)
```

## Included Examples

- `meta-optimizer/examples/text_callable_task.json`: text optimization with Python mutators/scorer
- `meta-optimizer/examples/json_callable_task.json`: structured parameter optimization with reusable validators
- `meta-optimizer/examples/text_llm_task.json`: real LLM proposer + judge + distiller
- `meta-optimizer/examples/minimal_text_demo.py`: direct Python API example
- `meta-optimizer/examples/minimal_json_demo.py`: direct Python API example

## Practical Note On Memory

This package is designed to avoid dumping full history into the LLM every round.

The practical pattern is:

- keep the raw archive on disk
- distill reusable lessons after each trial
- retrieve only a compact context packet on the next iteration

That is the practical answer to token waste and repeated mistakes.

## Acknowledgements

This project is a lightweight, generic optimizer implementation that conceptually references and is inspired by Meta-Harness.

We thank the Meta-Harness authors for framing optimization as a full closed loop rather than a simple propose-and-score pipeline, especially the emphasis on validation, feedback, experience accumulation, memory retrieval, and iterative improvement. This project reworks those ideas into a smaller and more plug-and-play optimizer for prompts, text, code, and structured parameters.
