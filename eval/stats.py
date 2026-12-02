"""Evaluation statistics (FR-042a, SC-008, SC-009; research R-32). Standard library only: ``random``, ``statistics``.

- **What is analysed** (``analysis_set``). The unit of the design is the (task, repeat) pair: its two conditions
  ran back to back. A pair enters the statistics only when both sessions are scored. A session that ended as an
  infrastructure error (``status="infra_error"``) says nothing about the agent, so it is left out, and so is its
  partner in the other condition; a pair with one session missing (an interrupted run) is left out too. Skipped
  outcomes (FR-043) are left out, never counted as failures. ``max_turns`` and ``timeout`` sessions are the
  agent's failures and stay in.
- A task's score in a condition is the mean of its repeats.
- Comparisons are paired by task: the per-task difference is treatment minus baseline, summarised by its mean.
  Two 95% percentile-bootstrap intervals are given (10,000 resamples by default, seeded). The **task-level** one
  resamples tasks as if they were independent. They are not: one fault type runs on several models that are
  variants of the same building. The **clustered** one (``cluster_bootstrap_interval``) resamples fault types,
  then tasks within each drawn type; a control, authoring or question task is its own cluster. Every verdict
  reads the clustered interval. The point estimate is the same for both: the mean over tasks.
- A fault-type scope whose interval includes zero is ``descriptive_only``.
- **Tool calls on pairs solved in both conditions** (``both_solved_tool_calls``). Tool calls over all runs count
  sessions that failed or were cut short, so giving up early looks efficient. The gate's "fewer tool calls at no
  lower fix rate" clause reads the pairs both conditions solved, and is ``"insufficient pairs"`` below
  ``MIN_BOTH_SOLVED_PAIRS``. The all-runs figure stays in the tables.
- The SC-008 spread is the range of the overall fix rate across the repeat passes of one condition.
- The SC-009 gate is decided per layer on pooled tasks (``gate_verdict``, ``layer_gate``).
"""

from __future__ import annotations

import random
import statistics
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field

from eval.model import (
    LAYERS,
    BaselineKind,
    Comparison,
    Condition,
    Effect,
    GateVerdict,
    Layer,
    Metric,
    TaskKind,
    TaskOutcome,
    ToolCallClause,
    can_decide_gate,
)

DEFAULT_RESAMPLES = 10_000
CONFIDENCE = 0.95
FIX_RATE_GAIN = 0.20
"""SC-009: a fix rate at least 20 percentage points higher."""
TOOL_CALL_REDUCTION = 0.30
"""SC-009: at least 30% fewer tool calls at no lower fix rate."""
MIN_BOTH_SOLVED_PAIRS = 10
"""Fewest (task, repeat) pairs solved in both conditions for the tool-call clause to be decided at all."""
NON_INFERIORITY_MARGIN = 0.10
# The two "no increase" clauses (unwanted changes per task, false-fix rate on controls) are non-inferiority
# tests: the clause holds when the upper bound of the clustered 95% interval of (treatment minus baseline) is
# below this margin, absolute, in the metric's own unit (0.10 changed objects per task; 10 percentage points).
# Comparing point estimates, as before, failed on any chance excess and passed on a noisy tie.
HELD_OUT_DIRECTION_MARGIN = 0.05
# "Holds at least in direction" on held-out fault types: the point estimate of the fix-rate difference must be
# at least minus this margin (5 percentage points), so a held-out set too small to move is not read as a
# reversal. When the effect is tool calls, the held-out tool-call difference may be at most this fraction of
# the baseline mean above zero. The estimate is reported with its clustered interval either way.


def metric_value(outcome: TaskOutcome, metric: Metric) -> float | None:
    """The value one outcome contributes to ``metric``, or ``None`` when it does not contribute.

    Skipped outcomes and infrastructure errors never contribute. ``wrong_top_candidate_rate`` counts outcomes where both
    ``top_candidate_edited`` and ``top_candidate_correct`` are set: 1 when the agent edited a top candidate that
    was not the injected object. A baseline outcome has neither (the baseline has no ``diagnose_symptom``), so it
    contributes its analogue instead (SC-009a, research R-37): 1 when its first model change targeted an object
    outside the fault's scope (``first_edit_correct`` is false), 0 when it targeted the scope.
    """
    if not outcome.scored:
        return None
    if metric == "fix_rate":
        return 1.0 if outcome.fixed else 0.0
    if metric == "tool_calls":
        return float(outcome.tool_calls)
    if metric == "response_tokens":
        return float(outcome.response_tokens)
    if metric == "unwanted_changes":
        return float(outcome.unwanted_changes)
    if metric == "false_fix_rate":
        return 1.0 if outcome.false_fix else 0.0
    if outcome.top_candidate_edited is None or outcome.top_candidate_correct is None:
        if outcome.condition == "baseline" and outcome.first_edit_correct is not None:
            return 0.0 if outcome.first_edit_correct else 1.0
        return None
    return 1.0 if outcome.top_candidate_edited and not outcome.top_candidate_correct else 0.0


@dataclass(frozen=True)
class AnalysisSet:
    """The outcomes the statistics read, and what was left out (see the module docstring).

    Attributes:
        outcomes: Both sessions of every complete pair, and the skipped rows (they contribute to no statistic but
            are reported).
        pairs: Complete (task, repeat) pairs.
        excluded_pairs: Pairs left out, for either reason.
        infra_pairs: Per condition, the pairs left out because that condition's session was an infrastructure
            error. A pair where both failed counts under both.
        missing_pairs: Per condition, the pairs left out because that condition has no outcome yet.
        statuses: Per condition, how many sessions ended in each status, over every outcome that ran.
    """

    outcomes: list[TaskOutcome]
    pairs: int
    infra_pairs: dict[str, int] = field(default_factory=dict[str, int])
    missing_pairs: dict[str, int] = field(default_factory=dict[str, int])
    statuses: dict[str, dict[str, int]] = field(default_factory=dict[str, dict[str, int]])

    excluded_pairs: int = 0


def analysis_set(
    outcomes: Iterable[TaskOutcome],
    *,
    baseline_condition: Condition = "baseline",
    treatment_condition: Condition = "treatment",
) -> AnalysisSet:
    """Restrict ``outcomes`` to the (task, repeat) pairs scored in both conditions."""
    conditions = (baseline_condition, treatment_condition)
    by_pair: dict[tuple[str, int], dict[str, TaskOutcome]] = {}
    statuses: dict[str, dict[str, int]] = {c: {} for c in conditions}
    for outcome in outcomes:
        if outcome.condition not in conditions:
            continue
        by_pair.setdefault((outcome.task_id, outcome.repeat), {})[outcome.condition] = outcome
        if not outcome.skipped:
            counts = statuses[outcome.condition]
            counts[outcome.status] = counts.get(outcome.status, 0) + 1
    kept: list[TaskOutcome] = []
    infra: dict[str, int] = dict.fromkeys(conditions, 0)
    missing: dict[str, int] = dict.fromkeys(conditions, 0)
    excluded = 0
    pairs = 0
    for rows in by_pair.values():
        if any(row.skipped for row in rows.values()):
            kept.extend(rows.values())
            continue
        bad = False
        for condition in conditions:
            row = rows.get(condition)
            if row is None:
                missing[condition] += 1
                bad = True
            elif row.infra_error:
                infra[condition] += 1
                bad = True
        if bad:
            excluded += 1
            continue
        pairs += 1
        kept.extend(rows[c] for c in conditions)
    return AnalysisSet(
        outcomes=kept,
        pairs=pairs,
        infra_pairs=infra,
        missing_pairs=missing,
        statuses=statuses,
        excluded_pairs=excluded,
    )


def cluster_bootstrap_interval(
    clusters: Sequence[Sequence[float]],
    *,
    seed: int,
    resamples: int = DEFAULT_RESAMPLES,
    confidence: float = CONFIDENCE,
) -> tuple[float, float]:
    """Percentile-bootstrap interval of the mean over tasks, resampling in two stages: clusters with replacement,
    then, within each drawn cluster, its tasks with replacement.

    ``clusters`` holds the per-task differences (repeats already averaged per task) grouped by cluster: the fault
    type for fault tasks, the task itself otherwise. The statistic is the mean over all tasks drawn, as for the
    point estimate. With one task per cluster this is the task-level bootstrap. Deterministic for a ``seed``.
    """
    groups = [list(cluster) for cluster in clusters if cluster]
    if not groups:
        raise ValueError("no differences to resample")
    if resamples < 1:
        raise ValueError("resamples must be positive")
    rng = random.Random(seed)  # noqa: S311 - statistical resampling, not cryptography
    k = len(groups)
    means: list[float] = []
    for _ in range(resamples):
        total, count = 0.0, 0
        for group in rng.choices(groups, k=k):
            drawn = group if len(group) == 1 else rng.choices(group, k=len(group))
            total += sum(drawn)
            count += len(drawn)
        means.append(total / count)
    means.sort()
    tail = (1.0 - confidence) / 2.0
    return _percentile(means, tail), _percentile(means, 1.0 - tail)


def _grouped(diffs: Mapping[str, float], clusters: Mapping[str, str] | None) -> list[list[float]]:
    """Task differences grouped by cluster, in a stable order; a task with no cluster is its own."""
    groups: dict[str, list[float]] = {}
    for task_id in sorted(diffs):
        cluster = task_id if clusters is None else clusters.get(task_id, task_id)
        groups.setdefault(cluster, []).append(diffs[task_id])
    return [groups[name] for name in sorted(groups)]


def task_means(
    outcomes: Iterable[TaskOutcome],
    *,
    condition: Condition,
    metric: Metric,
    task_ids: Iterable[str] | None = None,
) -> dict[str, float]:
    """Per-task mean of ``metric`` over the repeats of ``condition``. Tasks with no contributing outcome are absent."""
    wanted = None if task_ids is None else set(task_ids)
    values: dict[str, list[float]] = {}
    for outcome in outcomes:
        if outcome.condition != condition or (wanted is not None and outcome.task_id not in wanted):
            continue
        value = metric_value(outcome, metric)
        if value is not None:
            values.setdefault(outcome.task_id, []).append(value)
    return {task_id: statistics.fmean(vals) for task_id, vals in sorted(values.items())}


def bootstrap_interval(
    differences: Sequence[float],
    *,
    seed: int,
    resamples: int = DEFAULT_RESAMPLES,
    confidence: float = CONFIDENCE,
) -> tuple[float, float]:
    """Percentile-bootstrap interval of the mean of ``differences``, resampling with replacement.

    Deterministic for a given ``seed``: a fresh ``random.Random(seed)`` drives the resamples.
    """
    if not differences:
        raise ValueError("no differences to resample")
    if resamples < 1:
        raise ValueError("resamples must be positive")
    rng = random.Random(seed)  # noqa: S311 - statistical resampling, not cryptography
    n = len(differences)
    means = sorted(statistics.fmean(rng.choices(differences, k=n)) for _ in range(resamples))
    tail = (1.0 - confidence) / 2.0
    return _percentile(means, tail), _percentile(means, 1.0 - tail)


def compare(
    outcomes: Iterable[TaskOutcome],
    *,
    scope: str,
    metric: Metric,
    seed: int,
    task_ids: Iterable[str] | None = None,
    resamples: int = DEFAULT_RESAMPLES,
    fault_type_scope: bool = False,
    baseline_condition: Condition = "baseline",
    treatment_condition: Condition = "treatment",
    clusters: Mapping[str, str] | None = None,
) -> Comparison | None:
    """Paired comparison of ``metric`` over the tasks in ``task_ids`` (all tasks when ``None``).

    Only tasks with a mean in both conditions are paired. Returns ``None`` when no task is paired. For an ablation
    run, pass ``baseline_condition="treatment"`` and ``treatment_condition="ablation"``. ``clusters`` maps a task
    id to its cluster for the clustered interval (``task_clusters``); a task it does not name is its own cluster.
    """
    items = list(outcomes)
    ids = None if task_ids is None else list(task_ids)
    base = task_means(items, condition=baseline_condition, metric=metric, task_ids=ids)
    treat = task_means(items, condition=treatment_condition, metric=metric, task_ids=ids)
    paired = sorted(base.keys() & treat.keys())
    if not paired:
        return None
    return _comparison(
        {t: base[t] for t in paired},
        {t: treat[t] for t in paired},
        scope=scope,
        metric=metric,
        seed=seed,
        resamples=resamples,
        clusters=clusters,
        fault_type_scope=fault_type_scope,
    )


def _comparison(
    base: Mapping[str, float],
    treat: Mapping[str, float],
    *,
    scope: str,
    metric: Metric,
    seed: int,
    resamples: int,
    clusters: Mapping[str, str] | None,
    fault_type_scope: bool = False,
    pairs: int | None = None,
) -> Comparison:
    """A ``Comparison`` from per-task values of the same tasks in both conditions, with both intervals."""
    by_task = {t: treat[t] - base[t] for t in sorted(base)}
    diffs = list(by_task.values())
    ci_low, ci_high = bootstrap_interval(diffs, seed=seed, resamples=resamples)
    groups = _grouped(by_task, clusters)
    cluster_low, cluster_high = cluster_bootstrap_interval(groups, seed=seed, resamples=resamples)
    return Comparison(
        scope=scope,
        metric=metric,
        tasks=len(diffs),
        baseline=statistics.fmean(base.values()),
        treatment=statistics.fmean(treat[t] for t in base),
        difference=statistics.fmean(diffs),
        ci_low=ci_low,
        ci_high=ci_high,
        descriptive_only=fault_type_scope and cluster_low <= 0.0 <= cluster_high,
        cluster_ci_low=cluster_low,
        cluster_ci_high=cluster_high,
        clusters=len(groups),
        pairs=pairs,
    )


def both_solved_tool_calls(
    outcomes: Iterable[TaskOutcome],
    *,
    scope: str,
    seed: int,
    task_ids: Iterable[str] | None = None,
    resamples: int = DEFAULT_RESAMPLES,
    baseline_condition: Condition = "baseline",
    treatment_condition: Condition = "treatment",
    clusters: Mapping[str, str] | None = None,
) -> Comparison | None:
    """Tool calls compared on the (task, repeat) pairs that both conditions solved.

    A task's value in a condition is the mean of its tool calls over its both-solved pairs; ``pairs`` counts the
    pairs and ``tasks`` the tasks that have at least one. ``None`` when there is no such pair.
    """
    wanted = None if task_ids is None else set(task_ids)
    rows: dict[tuple[str, int], dict[str, TaskOutcome]] = {}
    for outcome in outcomes:
        if outcome.condition not in (baseline_condition, treatment_condition):
            continue
        if (wanted is not None and outcome.task_id not in wanted) or not outcome.scored or not outcome.fixed:
            continue
        rows.setdefault((outcome.task_id, outcome.repeat), {})[outcome.condition] = outcome
    base: dict[str, list[float]] = {}
    treat: dict[str, list[float]] = {}
    pairs = 0
    for (task_id, _), pair in sorted(rows.items()):
        if len(pair) != 2:
            continue
        pairs += 1
        base.setdefault(task_id, []).append(float(pair[baseline_condition].tool_calls))
        treat.setdefault(task_id, []).append(float(pair[treatment_condition].tool_calls))
    if not pairs:
        return None
    return _comparison(
        {t: statistics.fmean(v) for t, v in base.items()},
        {t: statistics.fmean(v) for t, v in treat.items()},
        scope=scope,
        metric="tool_calls",
        seed=seed,
        resamples=resamples,
        clusters=clusters,
        pairs=pairs,
    )


def repeat_spread(outcomes: Iterable[TaskOutcome], *, condition: Condition) -> float | None:
    """SC-008: the range (max minus min) of the overall fix rate across the repeat passes of ``condition``.

    ``None`` when no repeat pass has a contributing outcome.
    """
    by_repeat: dict[int, list[float]] = {}
    for outcome in outcomes:
        if outcome.condition != condition:
            continue
        value = metric_value(outcome, "fix_rate")
        if value is not None:
            by_repeat.setdefault(outcome.repeat, []).append(value)
    if not by_repeat:
        return None
    rates = [statistics.fmean(values) for values in by_repeat.values()]
    return max(rates) - min(rates)


def gate_verdict(
    *,
    fix_rate: Comparison | None,
    tool_calls_both_solved: Comparison | None,
    held_out_fix_rate: Comparison | None,
    held_out_tool_calls: Comparison | None,
    unwanted_changes: Comparison | None,
    false_fix_rate: Comparison | None,
    wrong_top_candidate_rate: Comparison | None = None,
    baseline_kind: BaselineKind,
    ablation: bool,
) -> GateVerdict:
    """The SC-009 verdict for one layer, each clause decided separately. Intervals are the clustered ones.

    - ``tool_calls_clause``: read on the pairs solved in both conditions (``both_solved_tool_calls``).
      ``"insufficient pairs"`` when fewer than ``MIN_BOTH_SOLVED_PAIRS`` exist; otherwise ``"pass"`` when tool
      calls fall by at least 30% of the baseline mean and the fix-rate difference (all pairs) is not negative,
      else ``"fail"``.
    - ``effect``: ``"fix_rate"`` when the fix rate rises by at least 20 points; otherwise ``"tool_calls"`` when
      the tool-call clause passes. When both sizes are met, the one whose interval also excludes zero is chosen,
      fix rate first.
    - ``ci_excludes_zero``: the interval of the effect's metric lies wholly on the improving side of zero (fix
      rate: lower bound above 0; tool calls: upper bound below 0). With no effect, the fix rate's is read.
    - ``held_out_direction``: on held-out tasks the fix-rate difference is at least minus
      ``HELD_OUT_DIRECTION_MARGIN``; when the effect is tool calls, the held-out tool-call difference (all runs)
      is at most that fraction of the baseline mean. False when no held-out task was paired.
    - ``no_more_unwanted_changes`` / ``no_more_false_fixes``: non-inferiority. The upper bound of the interval of
      the difference is below ``NON_INFERIORITY_MARGIN``. False when the comparison is missing, since the clause
      cannot be shown to hold.
    - ``wrong_top_candidate_ok`` (SC-009a): ``None`` when no diagnosis task ran, otherwise the difference is not
      positive.
    - ``valid``: true only for a ``feature_off`` baseline (the conditions then differ only by the feature) that is
      not an ablation run. ``pre_feature`` and ``other`` baselines are reported and decide nothing.
    """
    details: dict[str, str] = {}
    fix_size = fix_rate is not None and fix_rate.difference >= FIX_RATE_GAIN
    fix_ci = fix_rate is not None and fix_rate.verdict_low > 0.0
    if fix_rate is not None:
        details["fix_rate"] = _shown(fix_rate, "clustered")

    both = tool_calls_both_solved
    clause: ToolCallClause
    if both is None or (both.pairs or 0) < MIN_BOTH_SOLVED_PAIRS:
        clause = "insufficient pairs"
        found = 0 if both is None else (both.pairs or 0)
        details["tool_calls_clause"] = f"{found} pairs solved in both conditions, {MIN_BOTH_SOLVED_PAIRS} needed"
    else:
        reduction = -both.difference / both.baseline if both.baseline > 0.0 else 0.0
        no_lower = fix_rate is not None and fix_rate.difference >= 0.0
        clause = "pass" if no_lower and reduction >= TOOL_CALL_REDUCTION else "fail"
        details["tool_calls_clause"] = (
            f"{both.pairs} pairs solved in both conditions over {both.tasks} tasks: {both.baseline:.2f} to "
            f"{both.treatment:.2f} calls ({-reduction:+.0%}), {_shown(both, 'clustered')}"
        )
    call_size = clause == "pass"
    call_ci = both is not None and both.verdict_high < 0.0

    effect: Effect | None
    if fix_size and (fix_ci or not (call_size and call_ci)):
        effect, ci_ok = "fix_rate", fix_ci
    elif call_size:
        effect, ci_ok = "tool_calls", call_ci
    else:
        effect, ci_ok = None, fix_ci

    if effect == "tool_calls":
        held = held_out_tool_calls
        held_out_direction = held is not None and held.difference <= HELD_OUT_DIRECTION_MARGIN * held.baseline
        margin = f"at most +{HELD_OUT_DIRECTION_MARGIN:.0%} of the baseline mean"
    else:
        held = held_out_fix_rate
        held_out_direction = held is not None and held.difference >= -HELD_OUT_DIRECTION_MARGIN
        margin = f"at least -{HELD_OUT_DIRECTION_MARGIN:.2f}"
    details["held_out_direction"] = (
        "no held-out task was paired" if held is None else f"{held.metric} {_shown(held, 'clustered')}; needs {margin}"
    )

    no_more_unwanted = unwanted_changes is not None and unwanted_changes.verdict_high < NON_INFERIORITY_MARGIN
    no_more_false = false_fix_rate is not None and false_fix_rate.verdict_high < NON_INFERIORITY_MARGIN
    for key, comparison in (("no_more_unwanted_changes", unwanted_changes), ("no_more_false_fixes", false_fix_rate)):
        details[key] = (
            "no paired task"
            if comparison is None
            else f"{_shown(comparison, 'clustered')}; upper bound must be below +{NON_INFERIORITY_MARGIN:.2f}"
        )
    wrong_top_ok = None if wrong_top_candidate_rate is None else wrong_top_candidate_rate.difference <= 0.0
    valid = can_decide_gate(baseline_kind, ablation=ablation)
    passes = (
        effect is not None
        and ci_ok
        and held_out_direction
        and no_more_unwanted
        and no_more_false
        and wrong_top_ok is not False
        and valid
    )
    return GateVerdict(
        effect=effect,
        ci_excludes_zero=ci_ok,
        held_out_direction=held_out_direction,
        no_more_unwanted_changes=no_more_unwanted,
        no_more_false_fixes=no_more_false,
        wrong_top_candidate_ok=wrong_top_ok,
        valid=valid,
        passes=passes,
        tool_calls_clause=clause,
        details=details,
    )


def _shown(comparison: Comparison, label: str) -> str:
    return (
        f"difference {comparison.difference:+.3f}, {label} 95% interval "
        f"[{comparison.verdict_low:+.3f}, {comparison.verdict_high:+.3f}]"
    )


def layer_gate(
    outcomes: Sequence[TaskOutcome],
    *,
    layer: str,
    layer_task_ids: Iterable[str],
    held_out_task_ids: Iterable[str],
    control_task_ids: Iterable[str],
    seed: int,
    baseline_kind: BaselineKind,
    ablation: bool,
    resamples: int = DEFAULT_RESAMPLES,
    clusters: Mapping[str, str] | None = None,
) -> GateVerdict:
    """``gate_verdict`` for one layer on pooled tasks: ``layer_task_ids`` are the layer's fault tasks (designed and
    held-out), ``held_out_task_ids`` its held-out fault tasks, ``control_task_ids`` the controls of the run.
    ``outcomes`` should be an ``analysis_set``'s; ``clusters`` is ``task_clusters`` of the run's tasks."""

    def run(metric: Metric, ids: list[str], scope: str) -> Comparison | None:
        return compare(
            outcomes, scope=scope, metric=metric, seed=seed, task_ids=ids, resamples=resamples, clusters=clusters
        )

    pooled = list(layer_task_ids)
    held = list(held_out_task_ids)
    controls = list(control_task_ids)
    return gate_verdict(
        fix_rate=run("fix_rate", pooled, layer),
        tool_calls_both_solved=both_solved_tool_calls(
            outcomes, scope=layer, seed=seed, task_ids=pooled, resamples=resamples, clusters=clusters
        ),
        held_out_fix_rate=run("fix_rate", held, "held_out"),
        held_out_tool_calls=run("tool_calls", held, "held_out"),
        unwanted_changes=run("unwanted_changes", pooled, layer),
        false_fix_rate=run("false_fix_rate", controls, "control"),
        wrong_top_candidate_rate=run("wrong_top_candidate_rate", pooled, layer),
        baseline_kind=baseline_kind,
        ablation=ablation,
    )


def _percentile(sorted_values: Sequence[float], q: float) -> float:
    """Linear-interpolated quantile ``q`` in [0, 1] of already sorted values."""
    if len(sorted_values) == 1:
        return sorted_values[0]
    position = q * (len(sorted_values) - 1)
    lower = int(position)
    upper = min(lower + 1, len(sorted_values) - 1)
    weight = position - lower
    return sorted_values[lower] * (1.0 - weight) + sorted_values[upper] * weight


@dataclass(frozen=True)
class TaskInfo:
    """What the statistics need to know about a task id: its kind, layer, fault type and held-out status.

    ``held_out`` is true only for valid held-out faults; ``held_out_invalid`` ones count with the designed faults.
    """

    task_id: str
    kind: TaskKind
    layer: Layer
    fault_id: str | None
    held_out: bool


def task_clusters(infos: Mapping[str, TaskInfo]) -> dict[str, str]:
    """The cluster of each task for the clustered bootstrap: a fault task's fault type (its models are
    near-identical buildings, so its tasks are not independent); any other task is its own cluster."""
    return {
        task_id: f"fault:{info.fault_id}" if info.kind == "fault" and info.fault_id is not None else f"task:{task_id}"
        for task_id, info in infos.items()
    }


FAULT_METRICS: tuple[Metric, ...] = (
    "fix_rate",
    "tool_calls",
    "response_tokens",
    "unwanted_changes",
    "wrong_top_candidate_rate",
)
CONTROL_METRICS: tuple[Metric, ...] = ("false_fix_rate", "tool_calls", "response_tokens")


def scoped_comparisons(
    outcomes: Sequence[TaskOutcome],
    infos: Mapping[str, TaskInfo],
    *,
    seed: int,
    resamples: int = DEFAULT_RESAMPLES,
    baseline_condition: Condition = "baseline",
    treatment_condition: Condition = "treatment",
) -> list[Comparison]:
    """Comparisons over the standard scopes: ``overall`` and each layer (all fault tasks, held-out pooled in),
    each fault type (``descriptive_only`` when its interval includes zero), ``held_out`` (valid held-out fault
    tasks) and ``control``. Scopes or metrics with no paired task are left out."""
    fault_tasks = [i for i in infos.values() if i.kind == "fault"]
    scopes: list[tuple[str, list[str], tuple[Metric, ...], bool]] = [
        ("overall", [i.task_id for i in fault_tasks], FAULT_METRICS, False)
    ]
    for layer in LAYERS:
        scopes.append((layer, [i.task_id for i in fault_tasks if i.layer == layer], FAULT_METRICS, False))
    for fault_id in sorted({i.fault_id for i in fault_tasks if i.fault_id is not None}):
        scopes.append((fault_id, [i.task_id for i in fault_tasks if i.fault_id == fault_id], FAULT_METRICS, True))
    scopes.append(("held_out", [i.task_id for i in fault_tasks if i.held_out], FAULT_METRICS, False))
    scopes.append(("control", [i.task_id for i in infos.values() if i.kind == "control"], CONTROL_METRICS, False))

    clusters = task_clusters(infos)
    comparisons: list[Comparison] = []
    for scope, ids, metrics, per_type in scopes:
        if not ids:
            continue
        for metric in metrics:
            comparison = compare(
                outcomes,
                scope=scope,
                metric=metric,
                seed=seed,
                task_ids=ids,
                resamples=resamples,
                fault_type_scope=per_type,
                baseline_condition=baseline_condition,
                treatment_condition=treatment_condition,
                clusters=clusters,
            )
            if comparison is not None:
                comparisons.append(comparison)
    return comparisons
