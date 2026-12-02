"""``summary.md`` (contract "Outputs"; task T074). Statistics come from ``eval.stats``.

Every statistic is computed on the run's analysis set (``stats.analysis_set``): the (task, repeat) pairs scored in
both conditions. Sessions that ended as infrastructure errors are left out with their partner in the other
condition, and counted per condition under "Sessions and exclusions", where turn-limit and timeout sessions (the
agent's failures, which stay in) are counted too.

A run made with ``--skip-solved`` says at the top that it is restricted to baseline-hard tasks and gives no SC-009
verdict; a run that did not finish its plan says so too.

Sections, in order: the run's facts; sessions and exclusions; paired differences (treatment minus baseline) of fix rate, tool calls,
response tokens and unwanted changes, overall, per layer and per designed fault type, with the task-level and
the clustered 95% bootstrap interval and per-type rows whose interval includes zero marked descriptive; tool
calls on the pairs solved in both conditions; median tool calls and tokens per
condition; a separate table for held-out fault types; control false-fix rates, authoring success and question
accuracy per condition; skipped tasks; the SC-008 spread; SC-009a (wrong top-candidate edits against the
baseline's wrong first edits); SC-010a (share of tasks whose intended tool was used, per new tool); the SC-009
verdict per layer with each clause; and, from ``compare`` with two runs, the slice delta.

Paired differences are differences of task means (``stats.compare``), as the gate reads them. The "median" rows
are the median over tasks of each task's mean, per condition, given beside them as the contract asks.
"""

from __future__ import annotations

import statistics
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import cast

from eval.answers import NO_ANSWER_LINE
from eval.held_out import BLIND_AUTHOR_LABEL
from eval.model import Comparison, Condition, EvaluationRun, Metric, Status, TaskOutcome, split_task_id
from eval.parsers import NEW_TOOLS
from eval.registry import Registry, task_infos
from eval.stats import (
    HELD_OUT_DIRECTION_MARGIN,
    MIN_BOTH_SOLVED_PAIRS,
    NON_INFERIORITY_MARGIN,
    AnalysisSet,
    TaskInfo,
    analysis_set,
    both_solved_tool_calls,
    compare,
    layer_gate,
    repeat_spread,
    scoped_comparisons,
    task_clusters,
    task_means,
)

SUMMARY_FILE = "summary.md"

_TABLE_METRICS: tuple[Metric, ...] = ("fix_rate", "tool_calls", "response_tokens", "unwanted_changes")
_STATUSES: tuple[Status, ...] = ("completed", "max_turns", "timeout", "infra_error")
_CLAUSES = (
    ("effect", "effect size: fix rate +20 points, or 30% fewer tool calls at no lower fix rate"),
    (
        "tool_calls_clause",
        f"30% fewer tool calls at no lower fix rate, on pairs solved in both conditions (at least "
        f"{MIN_BOTH_SOLVED_PAIRS} pairs)",
    ),
    ("ci_excludes_zero", "clustered 95% interval of the effect excludes zero"),
    (
        "held_out_direction",
        f"holds at least in direction on held-out fault types (margin {HELD_OUT_DIRECTION_MARGIN:.2f})",
    ),
    (
        "no_more_unwanted_changes",
        f"unwanted changes not inferior (margin {NON_INFERIORITY_MARGIN:.2f}, clustered upper bound)",
    ),
    (
        "no_more_false_fixes",
        f"false fixes on controls not inferior (margin {NON_INFERIORITY_MARGIN:.2f}, clustered upper bound)",
    ),
    ("wrong_top_candidate_ok", "SC-009a: wrong top-candidate edits not above the baseline's wrong first edits"),
    ("valid", "valid: feature-off baseline (same checkout and lock file), not an ablation"),
    ("passes", "passes"),
)


def conditions_of(run: EvaluationRun) -> tuple[Condition, Condition]:
    """``(base, treat)``: baseline and treatment, or treatment and ablation for an ablation run."""
    return ("treatment", "ablation") if run.ablation else ("baseline", "treatment")


def analysis_of(run: EvaluationRun) -> AnalysisSet:
    """The run's analysis set: the pairs scored in both of its conditions."""
    base, treat = conditions_of(run)
    return analysis_set(run.outcomes, baseline_condition=base, treatment_condition=treat)


def comparisons_of(run: EvaluationRun, registry: Registry) -> tuple[dict[str, TaskInfo], list[Comparison]]:
    """The run's task infos and its comparisons over the standard scopes, on its analysis set."""
    base, treat = conditions_of(run)
    infos = task_infos(registry, {o.task_id for o in run.outcomes}, held_out_invalid=run.held_out_invalid)
    comparisons = scoped_comparisons(
        analysis_of(run).outcomes,
        infos,
        seed=run.bootstrap_seed,
        resamples=run.bootstrap_resamples,
        baseline_condition=base,
        treatment_condition=treat,
    )
    return infos, comparisons


def slice_delta(first: Sequence[Comparison], second: Sequence[Comparison]) -> list[tuple[str, str, float]]:
    """Difference of differences (``second`` minus ``first``) for each scope and metric both runs have."""
    a = {(c.scope, c.metric): c.difference for c in first}
    b = {(c.scope, c.metric): c.difference for c in second}
    return [(scope, metric, b[(scope, metric)] - a[(scope, metric)]) for scope, metric in sorted(a.keys() & b.keys())]


def render_summary(
    run: EvaluationRun, registry: Registry, *, previous: EvaluationRun | None = None, previous_label: str = ""
) -> str:
    """The whole ``summary.md`` of ``run``; with ``previous``, a slice-delta section against it."""
    base, treat = conditions_of(run)
    infos, comparisons = comparisons_of(run, registry)
    analysis = analysis_of(run)
    outcomes = analysis.outcomes
    lines: list[str] = []
    lines += _facts(run)
    lines += _section("Sessions and exclusions")
    lines += _sessions(run, analysis, (base, treat))
    held_types = {i.fault_id for i in infos.values() if i.kind == "fault" and i.held_out}
    main = [c for c in comparisons if c.scope not in held_types and c.scope != "held_out" and c.scope != "control"]
    lines += _section(f"Paired differences ({treat} minus {base})")
    lines += _comparison_table([c for c in main if c.metric in _TABLE_METRICS], base, treat)
    lines += _section("Tool calls on pairs solved in both conditions")
    lines += _both_solved(run, outcomes, infos, (base, treat))
    lines += _section("Median over tasks of task means")
    lines += _medians(outcomes, infos, (base, treat))
    lines += _section("Held-out fault types")
    held = [c for c in comparisons if (c.scope in held_types or c.scope == "held_out") and c.metric in _TABLE_METRICS]
    lines += _comparison_table(held, base, treat) if held else ["No valid held-out fault task was paired.", ""]
    blind = sorted(registry.author_blind_ids() & held_types)
    if blind:
        lines += [f"{BLIND_AUTHOR_LABEL.capitalize()}: {', '.join(blind)}.", ""]
    lines += _section("Controls, authoring and questions")
    lines += _kind_rates(outcomes, infos, (base, treat))
    lines += _section("Skipped tasks")
    lines += _skips(run.outcomes)
    lines += _section("SC-008 repeatability")
    for condition in (base, treat):
        spread = repeat_spread(outcomes, condition=condition)
        shown = "no outcomes" if spread is None else f"{spread:.3f}"
        lines.append(f"- {condition}: range of the overall fix rate across repeat passes: {shown}")
    lines.append("")
    lines += _section("SC-009a diagnosis anchoring")
    lines += _anchoring(run, outcomes, infos, (base, treat))
    lines += _section("SC-010a intended tool use")
    lines += _intended(outcomes, registry, treat)
    lines += _section("SC-009 verdict")
    lines += _verdicts(run, outcomes, infos)
    if previous is not None:
        _, before = comparisons_of(previous, registry)
        lines += _section(f"Slice delta against {previous_label or previous.run_id}")
        lines.append("Difference of differences: this run's paired difference minus the earlier run's.")
        lines.append("")
        lines += ["| scope | metric | delta |", "|---|---|---:|"]
        lines += [f"| {scope} | {metric} | {delta:+.3f} |" for scope, metric, delta in slice_delta(before, comparisons)]
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def write_summary(
    run: EvaluationRun,
    registry: Registry,
    out_dir: Path,
    *,
    previous: EvaluationRun | None = None,
    previous_label: str = "",
) -> Path:
    """Write ``summary.md`` into ``out_dir`` and return its path."""
    path = out_dir / SUMMARY_FILE
    path.write_text(render_summary(run, registry, previous=previous, previous_label=previous_label), encoding="utf-8")
    return path


# --- sections --------------------------------------------------------------------------------------------------------


def _section(title: str) -> list[str]:
    return [f"## {title}", ""]


def _cost(run: EvaluationRun) -> str:
    costs = [o.cost_usd for o in run.outcomes if o.cost_usd is not None]
    if not costs:
        return "not reported by the runner"
    budget = "" if run.max_cost_usd is None else f" of a budget of ${run.max_cost_usd:.2f}"
    return f"${sum(costs):.2f} over {len(costs)} sessions, retries included{budget}"


def _notices(run: EvaluationRun) -> list[str]:
    """What a reader must know before any number: a restricted task set, an unfinished plan."""
    lines: list[str] = []
    if run.restricted_to_baseline_hard:
        lines += [
            "> **Restricted to baseline-hard tasks.** This run was made with `--skip-solved`: the fault, question "
            "and authoring tasks a pilot's baseline solved were dropped, which selects tasks on the outcome. Its "
            "fix-rate difference is not an estimate for the full catalogue, and it gives no SC-009 verdict.",
            "",
        ]
    if not run.complete:
        lines += [
            f"> **Incomplete run.** {run.incomplete_reason or 'The run stopped before its plan was finished'}. "
            "The figures below cover the pairs that finished; run the same command again to resume.",
            "",
        ]
    return lines


def _facts(run: EvaluationRun) -> list[str]:
    lines = [f"# Evaluation run {run.run_id}", "", *_notices(run)]
    facts: list[tuple[str, object]] = [
        ("started", run.started_at),
        ("finished", run.finished_at or "not finished"),
        ("runner", f"`{run.runner_command}`"),
        ("model", run.model_identifier),
        ("baseline kind", run.baseline_kind),
        ("baseline revision", _baseline_revision(run)),
        ("baseline command", f"`{run.baseline_command}`" if run.baseline_command else "-"),
        ("treatment revision", run.treatment_revision),
        ("treatment command", f"`{run.treatment_command}`" if run.treatment_command else "-"),
        ("ablation", f"yes, disallowed: {', '.join(run.disallowed_tools)}" if run.ablation else "no"),
        (
            "withheld from both conditions",
            ", ".join(run.withheld_tools) if run.withheld_tools else "nothing",
        ),
        ("repeats", run.repeats),
        (
            "schedule",
            f"(task, repeat) units shuffled and condition order drawn per unit with seed {run.schedule_seed}, "
            f"{run.jobs} in flight"
            if run.schedule_seed is not None
            else "not recorded",
        ),
        ("cost", _cost(run)),
        (
            "bootstrap",
            f"seed {run.bootstrap_seed}, {run.bootstrap_resamples} resamples, 95% percentile interval, "
            "task-level and clustered by fault type",
        ),
        ("held-out invalid", ", ".join(run.held_out_invalid) or "none"),
    ]
    lines += [f"- {name}: {value}" for name, value in facts]
    lines += _provenance(run)
    if not run.decides_gate:
        lines += ["", f"This run cannot decide SC-009: {_NOT_DECIDING[_why_not(run)]}"]
    lines.append("")
    return lines


_NOT_DECIDING = {
    "ablation": "it is an ablation run. Its verdict is reported but marked not valid.",
    "pre_feature": (
        "its baseline is the server before the feature with the idfkit it pinned, so the conditions differ by "
        "the feature plus everything else that changed. Its verdict is reported but marked not valid; only a "
        "feature-off baseline (eval/baseline.toml) decides."
    ),
    "other": (
        "its baseline is another server (--baseline). Its verdict is reported but marked not valid; only a "
        "feature-off baseline (eval/baseline.toml) decides."
    ),
}


def _why_not(run: EvaluationRun) -> str:
    return "ablation" if run.ablation else run.baseline_kind


def _baseline_revision(run: EvaluationRun) -> str:
    if run.baseline_kind == "feature_off":
        return f"{run.treatment_revision}, the treatment's checkout and lock file, with IDFKIT_MCP_MODEL_GRAPH=off"
    return f"{run.baseline_sha or '-'} with {run.baseline_idfkit or '-'}"


def _provenance(run: EvaluationRun) -> list[str]:
    """What each condition's server was, from ``run.json``'s ``provenance`` (absent in runs made before it)."""
    data = run.provenance
    if not data:
        return []
    lines: list[str] = []
    arms = data.get("arms")
    for name, arm in cast("dict[str, dict[str, object]]", arms).items() if isinstance(arms, dict) else ():
        idfkit = cast("dict[str, object]", arm.get("idfkit") or {})
        env = cast("dict[str, str]", arm.get("env") or {})
        shown_env = " ".join(f"{key}={value}" for key, value in sorted(env.items())) or "-"
        commit = f" at {str(idfkit['commit'])[:12]}" if idfkit.get("commit") else ""
        lines.append(
            f"- {name} server: {arm.get('tool_count')} tools; idfkit-mcp {arm.get('idfkit_mcp_revision') or 'unknown'}; "
            f"idfkit {idfkit.get('version') or 'unknown'}{commit}; reports `{arm.get('server_version') or 'unknown'}`; "
            f"environment `{shown_env}`"
        )
    only = data.get("treatment_only_tools")
    if isinstance(only, list):
        lines.append(f"- tools only the treatment lists: {', '.join(cast('list[str]', only)) or 'none'}")
    agent = cast("dict[str, object]", data.get("agent") or {})
    lines.append(f"- agent version: {agent.get('version') or 'unknown'}")
    energyplus = cast("dict[str, object]", data.get("energyplus") or {})
    lines.append(f"- EnergyPlus: {energyplus.get('version') or 'not found'}")
    return lines

    lines.append("")
    return lines


def _sessions(run: EvaluationRun, analysis: AnalysisSet, conditions: tuple[Condition, Condition]) -> list[str]:
    lines = [
        "| condition | sessions | completed | turn limit | timeout | infrastructure error | "
        "pairs excluded for its infrastructure errors | pairs excluded for a missing session |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for condition in conditions:
        counts = analysis.statuses.get(condition, {})
        shown = " | ".join(str(counts.get(status, 0)) for status in _STATUSES)
        lines.append(
            f"| {condition} | {sum(counts.values())} | {shown} | {analysis.infra_pairs.get(condition, 0)} "
            f"| {analysis.missing_pairs.get(condition, 0)} |"
        )
    retried = sum(1 for o in run.outcomes if o.attempts > 1)
    lines += [
        "",
        f"Analysed: {analysis.pairs} (task, repeat) pairs scored in both conditions; {analysis.excluded_pairs} "
        "pairs excluded. A pair is excluded, in both conditions, when either session ended as an infrastructure "
        "error (authentication, rate limit, overload, CLI crash, MCP server not connected or without tools, no "
        f"model turn) after its retries, or is missing. {retried} sessions needed a retry. Turn-limit and timeout "
        "sessions are the agent's failures: they are counted as not fixed and stay in every statistic.",
        "",
    ]
    return lines


def _both_solved(
    run: EvaluationRun,
    outcomes: Sequence[TaskOutcome],
    infos: Mapping[str, TaskInfo],
    conditions: tuple[Condition, Condition],
) -> list[str]:
    base, treat = conditions
    faults = [i for i in infos.values() if i.kind == "fault"]
    scopes = [("overall", [i.task_id for i in faults])]
    scopes += [(layer, [i.task_id for i in faults if i.layer == layer]) for layer in sorted({i.layer for i in faults})]
    rows: list[Comparison] = []
    for scope, ids in scopes:
        comparison = both_solved_tool_calls(
            outcomes,
            scope=scope,
            seed=run.bootstrap_seed,
            task_ids=ids,
            resamples=run.bootstrap_resamples,
            baseline_condition=base,
            treatment_condition=treat,
            clusters=task_clusters(infos),
        )
        if comparison is not None:
            rows.append(comparison)
    note = (
        "Tool calls over all runs (the table above) include sessions that failed or were cut short, so giving up "
        "early looks efficient. This table keeps only the (task, repeat) pairs both conditions solved; the gate's "
        f"tool-call clause reads it, and needs at least {MIN_BOTH_SOLVED_PAIRS} pairs."
    )
    if not rows:
        return ["No (task, repeat) pair was solved in both conditions.", "", note, ""]
    lines = [
        f"| scope | pairs | tasks | {base} | {treat} | difference | task-level 95% interval "
        "| clustered 95% interval | |",
        "|---|---:|---:|---:|---:|---:|---|---|---|",
    ]
    for c in rows:
        mark = "" if (c.pairs or 0) >= MIN_BOTH_SOLVED_PAIRS else "insufficient pairs"
        lines.append(
            f"| {c.scope} | {c.pairs} | {c.tasks} | {c.baseline:.3f} | {c.treatment:.3f} | {c.difference:+.3f} "
            f"| [{c.ci_low:+.3f}, {c.ci_high:+.3f}] | [{c.verdict_low:+.3f}, {c.verdict_high:+.3f}] | {mark} |"
        )
    return [*lines, "", note, ""]


def _comparison_table(rows: Sequence[Comparison], base: str, treat: str) -> list[str]:
    if not rows:
        return ["No paired fault tasks.", ""]
    lines = [
        f"| scope | metric | tasks | {base} | {treat} | difference | task-level 95% interval "
        "| clustered 95% interval | clusters | |",
        "|---|---|---:|---:|---:|---:|---|---|---:|---|",
    ]
    for c in rows:
        mark = "descriptive" if c.descriptive_only else ""
        lines.append(
            f"| {c.scope} | {c.metric} | {c.tasks} | {c.baseline:.3f} | {c.treatment:.3f} | {c.difference:+.3f} "
            f"| [{c.ci_low:+.3f}, {c.ci_high:+.3f}] | [{c.verdict_low:+.3f}, {c.verdict_high:+.3f}] "
            f"| {c.clusters if c.clusters is not None else '-'} | {mark} |"
        )
    lines += [
        "",
        "The task-level interval resamples tasks as if independent. The clustered interval resamples fault types, "
        "then tasks within type (repeats averaged per task first), and is the one every verdict reads.",
        "",
    ]
    return lines


def _medians(
    outcomes: Sequence[TaskOutcome], infos: Mapping[str, TaskInfo], conditions: Iterable[Condition]
) -> list[str]:
    lines = ["| tasks | condition | median tool calls | median response tokens |", "|---|---|---:|---:|"]
    groups = {
        "fault": [i.task_id for i in infos.values() if i.kind == "fault"],
        "control": [i.task_id for i in infos.values() if i.kind == "control"],
    }
    for group, ids in groups.items():
        if not ids:
            continue
        for condition in conditions:
            calls = task_means(outcomes, condition=condition, metric="tool_calls", task_ids=ids)
            tokens = task_means(outcomes, condition=condition, metric="response_tokens", task_ids=ids)
            lines.append(f"| {group} | {condition} | {_median(calls.values())} | {_median(tokens.values())} |")
    lines.append("")
    return lines


def _kind_rates(
    outcomes: Sequence[TaskOutcome], infos: Mapping[str, TaskInfo], conditions: Iterable[Condition]
) -> list[str]:
    measures = (
        ("control", "false-fix rate (model diff; decides)"),
        ("control", "false-fix rate (diff or reported in the final message; secondary)"),
        ("authoring", "success rate"),
        ("question", "accuracy"),
        ("question", "replies without an ANSWER line (scored wrong)"),
    )
    lines = ["| kind | measure | condition | tasks | runs | rate | skipped runs |", "|---|---|---|---:|---:|---:|---:|"]
    for kind, measure in measures:
        ids = {i.task_id for i in infos.values() if i.kind == kind}
        if not ids:
            continue
        for condition in conditions:
            runs = [o for o in outcomes if o.task_id in ids and o.condition == condition]
            done = [o for o in runs if o.scored]
            if "secondary" in measure:
                hits = [bool(o.false_fix_reported) for o in done if o.false_fix_reported is not None]
            elif kind == "control":
                hits = [o.false_fix for o in done]
            elif "ANSWER" in measure:
                hits = [o.answer_reason == NO_ANSWER_LINE for o in done]
            else:
                hits = [o.fixed for o in done]
            rate = f"{sum(hits) / len(hits):.3f}" if hits else "-"
            tasks = len({o.task_id for o in done})
            lines.append(
                f"| {kind} | {measure} | {condition} | {tasks} | {len(done)} | {rate} | {len(runs) - len(done)} |"
            )
    if len(lines) == 2:
        return ["No control, authoring or question tasks ran.", ""]
    lines.append("")
    return lines


def _skips(outcomes: Sequence[TaskOutcome]) -> list[str]:
    reasons: dict[str, str] = {}
    for o in outcomes:
        if o.skipped and o.skip_reason:
            reasons.setdefault(o.task_id, o.skip_reason)
    if not reasons:
        return ["None.", ""]
    return [*(f"- {task_id}: {reason}" for task_id, reason in sorted(reasons.items())), ""]


def _anchoring(
    run: EvaluationRun,
    outcomes: Sequence[TaskOutcome],
    infos: Mapping[str, TaskInfo],
    conditions: tuple[Condition, Condition],
) -> list[str]:
    faults = [i.task_id for i in infos.values() if i.kind == "fault"]
    if not any(o.top_candidate_edited is not None for o in outcomes if o.scored and o.task_id in faults):
        # The server has no diagnosis tool (``diagnose_symptom`` was never built), so no session can have a top
        # candidate and the clause has nothing to compare.
        return ["Not applicable: no diagnosis tool.", ""]
    lines: list[str] = []
    for condition in conditions:
        outs = [o for o in outcomes if o.condition == condition and o.scored and o.task_id in faults]
        top = [o for o in outs if o.top_candidate_edited is not None and o.top_candidate_correct is not None]
        first = [o for o in outs if o.first_edit_correct is not None]
        wrong_top = sum(1 for o in top if o.top_candidate_edited and not o.top_candidate_correct)
        wrong_first = sum(1 for o in first if not o.first_edit_correct)
        lines.append(
            f"- {condition}: diagnose_symptom used in {len(top)} runs, {wrong_top} edited a wrong top candidate; "
            f"first edit outside the fault's scope in {wrong_first} of {len(first)} runs that changed the model"
        )
    base, treat = conditions
    comparison = compare(
        outcomes,
        scope="overall",
        metric="wrong_top_candidate_rate",
        seed=run.bootstrap_seed,
        task_ids=faults,
        resamples=run.bootstrap_resamples,
        baseline_condition=base,
        treatment_condition=treat,
        clusters=task_clusters(infos),
    )
    lines.append("")
    if comparison is None:
        lines.append(
            f"No paired task: {treat} never called diagnose_symptom on a task where {base} changed the model, so "
            "the SC-009a clause is not decided."
        )
    else:
        lines.append(
            f"Paired over {comparison.tasks} tasks: {treat} wrong top-candidate rate {comparison.treatment:.3f}, "
            f"{base} wrong first-edit rate {comparison.baseline:.3f}, difference {comparison.difference:+.3f}, "
            f"clustered 95% interval [{comparison.verdict_low:+.3f}, {comparison.verdict_high:+.3f}]."
        )
    lines.append("")
    return lines


def _intended(outcomes: Sequence[TaskOutcome], registry: Registry, condition: Condition) -> list[str]:
    intended = _intended_tools(registry, {o.task_id for o in outcomes})
    lines = ["| tool | tasks built for it | tasks where it was used | share |", "|---|---:|---:|---:|"]
    for tool in NEW_TOOLS:
        ids = sorted(t for t, tools in intended.items() if tool in tools)
        ran = {
            t: [tool in o.tools_used for o in outcomes if o.task_id == t and o.condition == condition and o.scored]
            for t in ids
        }
        ran = {t: uses for t, uses in ran.items() if uses}
        if not ran:
            continue
        shares = [sum(uses) / len(uses) for uses in ran.values()]
        used = sum(1 for uses in ran.values() if any(uses))
        lines.append(f"| {tool} | {len(ran)} | {used} | {statistics.fmean(shares):.3f} |")
    if len(lines) == 2:
        return [f"No {condition} task declares an intended new tool.", ""]
    lines += ["", "Share: the mean over tasks of the fraction of a task's repeats that called the tool.", ""]
    return lines


def _verdicts(run: EvaluationRun, outcomes: Sequence[TaskOutcome], infos: Mapping[str, TaskInfo]) -> list[str]:
    controls = [i.task_id for i in infos.values() if i.kind == "control"]
    layers = sorted({i.layer for i in infos.values() if i.kind == "fault"})
    if run.restricted_to_baseline_hard:
        return [
            "No verdict: this run is restricted to baseline-hard tasks (`--skip-solved`), so its differences are "
            "not estimates for the full catalogue. Run the full catalogue to decide SC-009.",
            "",
        ]
    if not layers:
        return ["No fault tasks: no verdict.", ""]
    lines: list[str] = []
    if not run.complete:
        lines += ["The run is incomplete: the verdicts below are provisional.", ""]
    ran = {o.task_id for o in outcomes if o.scored}
    for layer in layers:
        faults = [i for i in infos.values() if i.kind == "fault" and i.layer == layer]
        if not any(i.task_id in ran for i in faults):
            lines += [f"### SC-009 {layer}", "", "Not decided: every fault task of this layer was skipped.", ""]
            continue
        gate = layer_gate(
            outcomes,
            layer=layer,
            layer_task_ids=[i.task_id for i in faults],
            held_out_task_ids=[i.task_id for i in faults if i.held_out],
            control_task_ids=controls,
            seed=run.bootstrap_seed,
            resamples=run.bootstrap_resamples,
            baseline_kind=run.baseline_kind,
            ablation=run.ablation,
            clusters=task_clusters(infos),
        )
        verdict = gate.to_dict()
        lines += [f"### SC-009 {layer}", "", "| clause | result | figures |", "|---|---|---|"]
        lines += [
            f"| {text} | {'none' if verdict[key] is None and key == 'effect' else _shown(verdict[key])} "
            f"| {gate.details.get('fix_rate' if key in ('effect', 'ci_excludes_zero') else key, '')} |"
            for key, text in _CLAUSES
        ]
        lines.append("")
    return lines


def _intended_tools(registry: Registry, task_ids: Iterable[str]) -> dict[str, list[str]]:
    faults = {e.fault.id: e.fault.intended_tools for e in registry.faults}
    specs = {t.id: t.intended_tools for t in registry.tasks}
    found: dict[str, list[str]] = {}
    for task_id in task_ids:
        spec_id, _ = split_task_id(task_id)
        tools = faults.get(spec_id, specs.get(spec_id))
        if tools:
            found[task_id] = tools
    return found


def _median(values: Iterable[float]) -> str:
    items = list(values)
    return f"{statistics.median(items):.1f}" if items else "-"


def _shown(value: object) -> str:
    if value is None:
        return "not decided"
    if isinstance(value, bool):
        return "yes" if value else "no"
    return str(value)
