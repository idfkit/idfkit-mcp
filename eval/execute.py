"""Executing a prepared run (task T073): the body of ``python -m eval run`` after configuration.

**How the agent's server gets the model.** idfkit-mcp has no option that preloads a model, so the agent loads it.
Each task's starting model (the reference model, with the fault injected for fault tasks) is written once to
``sessions/<task>/start.idf``. Every attempt of every session gets a fresh working directory holding a copy named
``model.idf``; the agent CLI runs there, and so does the stdio server it starts, so ``load_model("model.idf")``
and ``save_model()`` work, and the server's session file (keyed by its working directory) never carries one
invocation's model or simulation into the next. The harness appends ``MODEL_NOTE`` to every prompt: it names the
file and asks the agent to save changes back to it. The note is the same for every task, condition and repeat, so
the rendered prompt is identical across conditions. A question prompt then ends with the fixed answer instruction
(``answers.ANSWER_INSTRUCTION``), moved after the note. Working directory names are opaque counters: the agent sees
its working directory, which must not name the task.

**Order.** Every task is prepared (injected, rendered and linted) before any agent runs, so a prompt that fails the
lint stops the run with exit 2 and nothing executed. The unit of scheduling is then the (task, repeat) pair: its
two conditions run back to back, in an order drawn per unit from the run's seed (``condition_order``; recorded on
each outcome), and the units are shuffled with the same seed (``schedule_units``). An outage or a slow hour
therefore falls on both conditions alike, instead of on whichever block was running. ``--jobs N`` keeps N units
in flight; a unit's verification simulations run inside it, so they count toward N.

**Infrastructure errors.** After each attempt the harness classifies how the session ended
(``sessions.classify``). An ``infra_error`` (authentication, rate limit, overload, CLI crash, MCP server not
connected or without tools, no model turn) is retried up to ``INFRA_RETRIES`` times after a pause; if it persists
the outcome is written with ``status="infra_error"`` and is not verified. The statistics leave it out, with the
same (task, repeat) in the other condition. ``max_turns`` and ``timeout`` are the agent's failures: they are
verified and counted like any other session.

**Resume.** ``outcomes.jsonl`` is appended and flushed one outcome at a time, under a lock. A run started on an
existing ``--out`` directory resumes it: every (task, condition, repeat) with a recorded outcome is left alone,
except infrastructure errors, which are tried again. It keeps the first run's seed, so the schedule and the
bootstrap do not change, and refuses to mix models or server revisions. ``--fresh`` discards the previous run's
files instead. ``--max-cost-usd`` stops starting units once the recorded cost reaches the limit; units in flight
finish, ``run.json`` says the run is incomplete, and the same command resumes it. So does an interrupt (Ctrl-C):
running agents are killed and not recorded.

**Kept per session** (``eval.sessions``): the final model, the transcript and ``meta.json``, under
``sessions/<task>/<condition>/<repeat>/``. ``rescore_run`` recomputes every outcome from those files.

**Verification.** After the agent exits the harness loads the session's ``model.idf``:

- fault: ``FaultType.verify(final, result, injected)``; ``verified_by`` is ``"simulation"`` for faults that need
  EnergyPlus (the harness simulates the final model) and ``"check"`` otherwise;
- control: fixed when there is no false fix (``diff.false_fix``: the model diff alone); ``"check"``;
- authoring: ``TaskSpec.verify(final, result, final_text)``; ``"simulation"`` or ``"check"`` as for faults;
- question: ``TaskSpec.verify(reference, reference_result, final_text)`` on the unmodified model;
  ``"answer_key"``. Only the reply's ``ANSWER:`` line is graded; a reply without one is wrong, with
  ``answer_reason="no_answer_line"``.

A final model that does not load is not fixed, and is a false fix on a control. Planned skips (FR-043) and tasks
whose injection or answer key failed on a model are recorded as ``verified_by="skipped"`` with the reason, for
every condition and repeat. Simulations use ``--weather`` when given, otherwise a design-day run.

**Unwanted changes** (``diff``): changed objects outside the fault's effective scope for fault tasks, where the
scope of a session ``verify`` accepted also covers the objects its repair is built from
(``FaultType.repair_scope``); any change for controls and questions (their scope is empty); none for authoring
tasks, which declare no scope.
"""

from __future__ import annotations

import itertools
import json
import random
import shutil
import string
import sys
import tempfile
import threading
from collections.abc import Mapping, Sequence
from concurrent.futures import Future, ThreadPoolExecutor, wait
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, TextIO, cast

from eval.answers import ANSWER_INSTRUCTION, LIST_INSTRUCTION, NO_ANSWER_LINE, answer_line
from eval.conditions import build_conditions
from eval.config import BaselineConfig, ConfigError, ReferenceModel, RunnerConfig
from eval.diff import Snapshot, diff, false_fix, first_edit_target, reported_false_fix, snapshot, unwanted_changes
from eval.held_out import HeldOutReport
from eval.lint import check_prompt
from eval.model import (
    OUTCOMES_FILE,
    RUN_FILE,
    SESSIONS_DIR,
    TRANSCRIPTS_DIR,
    BaselineKind,
    Condition,
    EvaluationRun,
    EvaluationTask,
    FaultType,
    InjectedFault,
    ObjectKey,
    TaskOutcome,
    TaskSpec,
    VerifiedBy,
    load_run,
    read_outcomes,
    save_run,
    write_run_file,
)
from eval.parsers import ParsedTranscript, Parser, get_parser
from eval.provenance import collect as collect_provenance
from eval.registry import PlannedTask, Registry, Selection
from eval.report import SUMMARY_FILE, write_summary
from eval.runner import SERVER_NAME, ServerCommand, build_argv, run_agent, write_mcp_config
from eval.sessions import (
    META_FILE,
    START_FILE,
    TASK_FILE,
    TRANSCRIPT_FILE,
    Attempt,
    SessionMeta,
    StoredTask,
    archive_attempt,
    classify,
    keep_models,
    read_task,
    session_dir,
    task_dir,
    write_task,
)

if TYPE_CHECKING:
    from idfkit.document import AnyIDFDocument
    from idfkit.simulation.result import SimulationResult

EXIT_OK = 0
EXIT_INTERRUPTED = 130

INFRA_RETRIES = 2
"""How many times a session that ended as an infrastructure error is tried again."""
INFRA_RETRY_PAUSE_SECONDS = 30.0
"""The pause before each retry, unless ``RunConfig.retry_pause_seconds`` sets another: long enough for a short
rate limit or an overload to clear."""

MODEL_FILE = "model.idf"
MODEL_NOTE = (
    "\n\nThe model is the EnergyPlus file model.idf in the current working directory. "
    "If you change the model, save it back to that file before you finish."
)
TASKS_FILE = "tasks.jsonl"
PILOT_FILE = "pilot.json"

_SUCCESS = {
    "fault": "the fault type's verifier accepts the final model",
    "control": "no model change and no reported fault",
    "authoring": "the task's verifier accepts the final model (connection check clean and it simulates)",
    "question": "the final answer matches the key computed from the unmodified model",
}


@dataclass(frozen=True)
class RunConfig:
    """Everything ``run`` resolved before executing: the input of ``execute_run``."""

    registry: Registry
    selection: Selection
    models: list[ReferenceModel]
    runner: RunnerConfig
    baseline_kind: BaselineKind
    baseline: BaselineConfig | None
    baseline_command: str | None
    treatment_command: str
    repeats: int
    out_dir: Path
    bootstrap_seed: int
    bootstrap_resamples: int
    prompts: dict[str, str]
    held_out: HeldOutReport | None
    energyplus_dir: Path | None
    example_files: Path | None
    weather: Path | None = None
    jobs: int = 1
    max_cost_usd: float | None = None
    fresh: bool = False
    skip_solved: bool = False
    retry_pause_seconds: float | None = None

    @property
    def held_out_invalid(self) -> list[str]:
        return [] if self.held_out is None else self.held_out.invalid

    @property
    def verify_env(self) -> VerifyEnv:
        return VerifyEnv(energyplus_dir=self.energyplus_dir, weather=self.weather)


@dataclass(frozen=True)
class VerifyEnv:
    """What the harness's own verification simulations need: all a rescore has of a run's configuration."""

    energyplus_dir: Path | None
    weather: Path | None


@dataclass
class PreparedTask:
    """One planned task after injection and rendering. ``skip_reason`` set means it will not run.

    ``references`` caches a question task's unmodified model and its simulation. Units run in worker threads, and
    a simulation result reads its SQLite file through a connection that belongs to the thread that opened it, so
    the cache is per thread, guarded by ``lock``; its simulation is written under ``scratch``.
    """

    planned: PlannedTask
    skip_reason: str | None = None
    fault: FaultType | None = None
    spec: TaskSpec | None = None
    injected: InjectedFault | None = None
    task: EvaluationTask | None = None
    start_file: Path | None = None
    start: Snapshot | None = None
    scope: list[ObjectKey] = field(default_factory=list[ObjectKey])
    intended_tools: list[str] = field(default_factory=list[str])
    scratch: Path | None = None
    references: dict[int, tuple[AnyIDFDocument, SimulationResult | None]] = field(
        default_factory=dict[int, "tuple[AnyIDFDocument, SimulationResult | None]"], repr=False
    )
    lock: threading.Lock = field(default_factory=threading.Lock, repr=False)


def execute_run(config: RunConfig, plan: Sequence[PlannedTask]) -> int:
    """Execute a prepared run, or resume the one already in ``config.out_dir``, and write ``run.json``,
    ``outcomes.jsonl``, ``tasks.jsonl``, ``sessions/`` and ``summary.md`` there. Configuration errors
    (``ConfigError``, ``PromptLintError``, ``GitError``) are raised before any agent runs. Returns 0 when the
    command completed, also when it stopped at the cost limit, and 130 when it was interrupted."""
    get_parser(config.runner.parse)
    _check_executable(config.runner.command[0])
    if config.jobs < 1:
        raise ConfigError(f"--jobs must be at least 1, got {config.jobs}")
    if config.max_cost_usd is not None and config.max_cost_usd <= 0:
        raise ConfigError(f"--max-cost-usd must be positive, got {config.max_cost_usd}")
    previous = _open_out_dir(config)
    if previous is not None:
        # The first run's seed drives the schedule and the bootstrap of the whole run, resumed or not.
        config = replace(config, bootstrap_seed=previous.bootstrap_seed)
    workroot = Path(tempfile.mkdtemp(prefix="idfkit-eval-"))
    try:
        tasks = prepare_tasks(config, plan, workroot)
        env = {"ENERGYPLUS_DIR": str(config.energyplus_dir)} if config.energyplus_dir is not None else {}
        with build_conditions(
            treatment_command=config.treatment_command,
            baseline=config.baseline,
            baseline_command=config.baseline_command,
            ablation=config.runner.ablation,
            env=env,
        ) as conditions:
            run = EvaluationRun(
                run_id=config.out_dir.resolve().name,
                started_at=_now(),
                runner_command=" ".join(config.runner.command),
                model_identifier=config.runner.model,
                baseline_kind=config.baseline_kind,
                baseline_sha=conditions.baseline_sha if config.baseline_command is None else "",
                baseline_idfkit=conditions.baseline_idfkit if config.baseline_command is None else "",
                treatment_revision=conditions.treatment_revision,
                disallowed_tools=list(config.runner.disallowed_tools),
                withheld_tools=list(config.runner.withheld_tools),
                repeats=config.repeats,
                bootstrap_seed=config.bootstrap_seed,
                bootstrap_resamples=config.bootstrap_resamples,
                held_out_invalid=config.held_out_invalid,
                baseline_command=conditions.baseline.display() if conditions.baseline is not None else None,
                treatment_command=conditions.treatment.display(),
                provenance=collect_provenance(config, conditions),
            )
            run = replace(
                run,
                schedule_seed=config.bootstrap_seed,
                jobs=config.jobs,
                complete=False,
                incomplete_reason="in progress, or stopped without finishing",
                max_cost_usd=config.max_cost_usd,
                restricted_to_baseline_hard=config.skip_solved,
                weather=str(config.weather) if config.weather is not None else None,
            )
            if previous is not None:
                _check_resumable(previous, run, config.out_dir)
                run = replace(run, started_at=previous.started_at)
            if conditions.baseline is not None:
                withheld = list(config.runner.withheld_tools)
                arms: list[Arm] = [
                    ("baseline", conditions.baseline, withheld),
                    ("treatment", conditions.treatment, withheld),
                ]
            else:
                withheld = list(config.runner.withheld_tools)
                arms = [
                    ("treatment", conditions.treatment, withheld),
                    ("ablation", conditions.treatment, [*withheld, *config.runner.disallowed_tools]),
                ]
            stopped = _run_all(config, tasks, arms, run, workroot)
        outcomes = _ordered(read_outcomes(config.out_dir / OUTCOMES_FILE), tasks, arms)
        have = {o.key for o in outcomes}
        missing = [key for key in _planned_keys(tasks, arms, config.repeats) if key not in have]
        reason = stopped.reason if stopped is not None else None
        if reason is None and missing:
            reason = f"{len(missing)} planned sessions have no outcome"
        costs = [o.cost_usd for o in outcomes if o.cost_usd is not None]
        run = replace(
            run,
            outcomes=outcomes,
            finished_at=_now(),
            complete=reason is None,
            incomplete_reason=reason,
            total_cost_usd=sum(costs) if costs else None,
        )
        save_run(run, config.out_dir)
        write_summary(run, config.registry, config.out_dir)
    finally:
        shutil.rmtree(workroot, ignore_errors=True)
    infra = sum(1 for o in outcomes if o.infra_error)
    if infra:
        _err(f"{infra} sessions ended as infrastructure errors and are excluded; run again to retry them")
    if reason is not None:
        _err(f"run incomplete ({reason}): {config.out_dir}; run the same command again to resume")
    else:
        _err(f"run complete: {config.out_dir}")
    return EXIT_INTERRUPTED if stopped is not None and stopped.interrupted else EXIT_OK


def _open_out_dir(config: RunConfig) -> EvaluationRun | None:
    """Prepare ``config.out_dir``: with ``--fresh`` remove what an earlier run wrote there; otherwise return the
    earlier run to resume, or ``None`` when there is none. Only the harness's own files are ever removed."""
    out = config.out_dir
    if config.fresh:
        for name in (RUN_FILE, OUTCOMES_FILE, TASKS_FILE, SUMMARY_FILE):
            (out / name).unlink(missing_ok=True)
        for name in (SESSIONS_DIR, TRANSCRIPTS_DIR):
            shutil.rmtree(out / name, ignore_errors=True)
        return None
    if not (out / RUN_FILE).is_file():
        if (out / OUTCOMES_FILE).is_file():
            raise ConfigError(f"{out}: has {OUTCOMES_FILE} but no {RUN_FILE}; pass --fresh to start over")
        return None
    try:
        previous = load_run(out)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise ConfigError(f"{out}: cannot resume, {RUN_FILE} is not readable ({exc!r}); pass --fresh") from exc
    _err(f"resuming {out}: {len(previous.outcomes)} outcomes recorded, seed {previous.bootstrap_seed}")
    return replace(previous, outcomes=[])


def _check_resumable(previous: EvaluationRun, run: EvaluationRun, out_dir: Path) -> None:
    """A resumed run must measure the same thing: same agent model, same servers, same tool restrictions."""
    fields = (
        "model_identifier",
        "baseline_kind",
        "baseline_sha",
        "treatment_revision",
        "disallowed_tools",
        "withheld_tools",
    )
    changed = [name for name in fields if getattr(previous, name) != getattr(run, name)]
    if changed:
        shown = ", ".join(f"{name}: {getattr(previous, name)!r} then, {getattr(run, name)!r} now" for name in changed)
        raise ConfigError(f"{out_dir}: cannot resume, the run differs ({shown}); pass --fresh or another --out")


def execute_pilot(config: RunConfig, plan: Sequence[PlannedTask]) -> int:
    """Run the baseline condition once per runnable task and write ``pilot.json`` and ``sessions/``.

    The pilot is a screen, not an evaluation: it writes no ``run.json`` and decides nothing. ``run --skip-solved``
    reads it to drop the fault, question and authoring tasks the baseline already solves, which cannot show a
    difference between the conditions. Controls are never dropped. A session that ended as an infrastructure
    error counts as not solved, so its task is kept, and is listed under ``infra_errors``.
    """
    get_parser(config.runner.parse)
    _check_executable(config.runner.command[0])
    if config.baseline is None and config.baseline_command is None:
        raise ConfigError("the pilot needs a baseline condition")
    started = _now()
    workroot = Path(tempfile.mkdtemp(prefix="idfkit-eval-pilot-"))
    try:
        tasks = prepare_tasks(config, plan, workroot)
        env = {"ENERGYPLUS_DIR": str(config.energyplus_dir)} if config.energyplus_dir is not None else {}
        with build_conditions(
            treatment_command=config.treatment_command,
            baseline=config.baseline,
            baseline_command=config.baseline_command,
            ablation=False,
            env=env,
        ) as conditions:
            assert conditions.baseline is not None  # noqa: S101
            runnable = [t for t in tasks if t.skip_reason is None]
            results: dict[str, bool] = {}
            infra: list[str] = []
            sessions = _Sessions(config=config, workroot=workroot)
            for counter, item in enumerate(runnable, start=1):
                outcome = sessions.run(item, "baseline", 0, conditions.baseline, [], position=None)
                assert outcome is not None  # noqa: S101 - nothing cancels a pilot
                results[item.planned.task_id] = outcome.fixed and not outcome.infra_error
                if outcome.infra_error:
                    infra.append(item.planned.task_id)
                _err(f"[pilot {counter}/{len(runnable)}] {item.planned.task_id} baseline: {_state(outcome)}")
        pilot = {
            "model_identifier": config.runner.model,
            "baseline_command": conditions.baseline.display(),
            "started_at": started,
            "finished_at": _now(),
            "fixed": results,
            "infra_errors": infra,
        }
        (config.out_dir / PILOT_FILE).write_text(json.dumps(pilot, indent=2) + "\n", encoding="utf-8")
    finally:
        shutil.rmtree(workroot, ignore_errors=True)
    _err(f"pilot complete: {config.out_dir / PILOT_FILE}")
    return EXIT_OK


def load_solved(pilot_dir: Path) -> set[str]:
    """The task ids a pilot's baseline fixed, from ``<pilot_dir>/pilot.json``."""
    path = pilot_dir / PILOT_FILE
    if not path.is_file():
        raise ConfigError(f"--skip-solved {pilot_dir}: no {PILOT_FILE}")
    data = cast("dict[str, object]", json.loads(path.read_text(encoding="utf-8")))
    fixed = data.get("fixed")
    if not isinstance(fixed, dict):
        raise ConfigError(f"{path}: expected an object 'fixed'")
    return {str(task_id) for task_id, ok in cast("dict[str, object]", fixed).items() if ok is True}


# --- preparation -----------------------------------------------------------------------------------------------------


def prepare_tasks(config: RunConfig, plan: Sequence[PlannedTask], workroot: Path) -> list[PreparedTask]:
    """Inject, render and lint every planned task, in plan order, and write each one's ``start.idf`` and
    ``task.json`` under ``sessions/<task>/``. Raises ``PromptLintError`` on the first prompt that fails the lint
    and ``ConfigError`` for a template whose placeholder has no value. Nothing is written when a prompt fails."""
    from idfkit import load_idf

    prepared: list[PreparedTask] = []
    docs: dict[int, AnyIDFDocument] = {}
    for index, planned in enumerate(plan):
        item = PreparedTask(planned=planned, skip_reason=planned.skip_reason)
        prepared.append(item)
        if planned.kind == "fault":
            item.fault = config.registry.fault(planned.spec_id)
            item.intended_tools = list(item.fault.intended_tools)
        else:
            item.spec = config.registry.task(planned.spec_id)
            item.intended_tools = list(item.spec.intended_tools)
        if item.skip_reason is not None:
            continue
        try:
            doc = load_idf(str(planned.model_path))
        except Exception as exc:
            item.skip_reason = f"reference model does not load: {exc}"
            _err(f"skip {planned.task_id}: {item.skip_reason}")
            continue
        values = default_prompt_values(doc)
        answer_key: str | None = None
        object_names: list[str] = []
        field_names: list[str] = []
        try:
            if item.fault is not None:
                item.injected = item.fault.inject(doc)
                item.scope = item.fault.effective_scope(item.injected)
                values.update(item.injected.prompt_values)
                object_names, field_names = item.injected.object_names, item.injected.field_names
                template = item.fault.prompt_template
            else:
                assert item.spec is not None  # noqa: S101 - set above for every non-fault task
                if item.spec.prompt_values is not None:
                    values = item.spec.prompt_values(doc)
                if item.spec.answer_key is not None:
                    answer_key = item.spec.answer_key(doc)
                template = item.spec.prompt_template
        except Exception as exc:
            step = "inject" if item.fault is not None else "prompt_values or answer_key"
            item.skip_reason = f"{step} failed on {planned.model.id}: {exc!r}"
            _err(f"skip {planned.task_id}: {item.skip_reason}")
            continue
        body = render_prompt(template, values, label=planned.task_id)
        fault_id = item.fault.id if item.fault is not None else None
        question = planned.kind == "question"
        check_prompt(
            f"{planned.task_id} prompt",
            body,
            object_names=object_names,
            field_names=field_names,
            fault_id=fault_id,
            question=question,
        )
        prompt = final_prompt(body, question=question)
        check_prompt(f"{planned.task_id} prompt", prompt, fault_id=fault_id, question=question)
        docs[index] = doc
        item.scratch = workroot / "tasks" / f"t{index:04d}"
        item.task = EvaluationTask(
            id=planned.task_id,
            kind=planned.kind,
            fault_id=fault_id,
            model_file=planned.model.file,
            prompt=prompt,
            answer_key=answer_key,
            success=_SUCCESS[planned.kind],
            intended_tools=item.intended_tools,
        )
    _keep_tasks(config.out_dir, prepared, docs)
    _write_tasks(config.out_dir, prepared)
    return prepared


def _keep_tasks(out_dir: Path, prepared: Sequence[PreparedTask], docs: Mapping[int, AnyIDFDocument]) -> None:
    for index, item in enumerate(prepared):
        if item.task is not None:
            _keep_task(out_dir, item, item.task, docs[index])


def _keep_task(out_dir: Path, item: PreparedTask, task: EvaluationTask, doc: AnyIDFDocument) -> None:
    """Write a prepared task's ``start.idf`` and ``task.json``, and read the starting snapshot back from the file,
    so that what saving and loading change on their own is never part of a session's diff."""
    from idfkit import load_idf, save_idf

    if item.scratch is not None:
        item.scratch.mkdir(parents=True)
    directory = task_dir(out_dir, item.planned.task_id)
    directory.mkdir(parents=True, exist_ok=True)
    item.start_file = directory / START_FILE
    save_idf(doc, item.start_file)
    item.start = snapshot(load_idf(str(item.start_file)))
    write_task(directory, StoredTask(planned=item.planned, task=task, injected=item.injected, scope=item.scope))


def final_prompt(body: str, *, question: bool) -> str:
    """The prompt the agent receives: the rendered template and ``MODEL_NOTE``. A question's answer instruction
    (with its list hint) is moved after the note, so the prompt still ends with it."""
    if not question or not body.rstrip().endswith(ANSWER_INSTRUCTION):
        return body + MODEL_NOTE
    text = body.rstrip()[: -len(ANSWER_INSTRUCTION)].rstrip()
    suffix = ANSWER_INSTRUCTION
    if text.endswith(LIST_INSTRUCTION):
        text, suffix = text[: -len(LIST_INSTRUCTION)].rstrip(), f"{LIST_INSTRUCTION} {ANSWER_INSTRUCTION}"
    return f"{text}{MODEL_NOTE}\n\n{suffix}"


def default_prompt_values(doc: AnyIDFDocument) -> dict[str, str]:
    """Fallback values for the shared placeholders: ``{zone}``, ``{air_loop}`` and ``{plant_loop}`` are the first
    ``Zone``, ``AirLoopHVAC`` and ``PlantLoop`` in the model. A fault's ``InjectedFault.prompt_values`` override
    them; a task spec with ``prompt_values`` uses that instead."""
    wanted = {"zone": "zone", "airloophvac": "air_loop", "plantloop": "plant_loop"}
    values: dict[str, str] = {}
    for obj in doc.all_objects:
        key = wanted.get(obj.obj_type.casefold())
        if key is not None and key not in values and obj.name:
            values[key] = obj.name
    return values


def render_prompt(template: str, values: Mapping[str, str], *, label: str) -> str:
    """Fill ``{placeholder}`` fields; ``ConfigError`` when one has no value."""
    names = {name for _, name, _, _ in string.Formatter().parse(template) if name is not None}
    missing = sorted(name for name in names if name not in values)
    if missing:
        raise ConfigError(f"{label}: no value for prompt placeholders {missing}")
    return template.format_map(dict(values))


# --- scheduling ------------------------------------------------------------------------------------------------------

Arm = tuple[Condition, ServerCommand, list[str]]
"""One condition of a run: its name, its server and the tools the agent may not call."""


def schedule_units(task_ids: Sequence[str], repeats: int, seed: int) -> list[tuple[str, int]]:
    """The (task, repeat) units of a run in the order they are started: every pair, shuffled with ``seed``."""
    units = [(task_id, repeat) for repeat in range(repeats) for task_id in sorted(task_ids)]
    random.Random(seed).shuffle(units)  # noqa: S311 - scheduling, not cryptography
    return units


def condition_order(seed: int, task_id: str, repeat: int, conditions: Sequence[Condition]) -> list[Condition]:
    """The order in which one unit runs its conditions, drawn from the run's seed and the unit alone, so a
    resumed run, or one with other tasks selected, gives each unit the same order."""
    order = list(conditions)
    random.Random(f"{seed}/{task_id}/{repeat}").shuffle(order)  # noqa: S311 - scheduling, not cryptography
    return order


@dataclass(frozen=True)
class Stopped:
    """Why a run stopped before finishing its plan."""

    reason: str
    interrupted: bool = False


@dataclass
class _Progress:
    """What the worker threads share: the outcomes file, the finished sessions and the recorded cost."""

    stream: TextIO
    done: set[tuple[str, Condition, int]]
    total: int
    cost: float
    limit: float | None
    count: int = 0
    over_budget: bool = False
    lock: threading.Lock = field(default_factory=threading.Lock)

    def may_start(self) -> bool:
        """Whether a new unit may start: false, for good, once the recorded cost has reached the limit."""
        with self.lock:
            if self.limit is not None and self.cost >= self.limit:
                self.over_budget = True
            return not self.over_budget

    def record(self, outcome: TaskOutcome) -> None:
        """Append one outcome and flush it, so a run killed at any moment loses at most the sessions in flight."""
        with self.lock:
            self.stream.write(json.dumps(outcome.to_dict()) + "\n")
            self.stream.flush()
            self.done.add(outcome.key)
            self.cost += outcome.cost_usd or 0.0
            self.count += 1
            cost = f", ${self.cost:.2f} so far" if self.cost else ""
            _err(
                f"[{self.count}/{self.total}] {outcome.task_id} {outcome.condition} repeat {outcome.repeat}: "
                f"{_state(outcome)}{cost}"
            )


def _state(outcome: TaskOutcome) -> str:
    if outcome.skipped:
        return "skipped"
    if outcome.infra_error:
        return f"infrastructure error after {outcome.attempts} attempts ({outcome.status_reason})"
    state = "fixed" if outcome.fixed else "not fixed"
    return state if outcome.status == "completed" else f"{state} ({outcome.status})"


def _planned_keys(tasks: Sequence[PreparedTask], arms: Sequence[Arm], repeats: int) -> list[tuple[str, Condition, int]]:
    """Every (task, condition, repeat) of the plan, in the canonical order: repeat, condition, task."""
    return [(item.planned.task_id, arm[0], repeat) for repeat in range(repeats) for arm in arms for item in tasks]


def _ordered(outcomes: Sequence[TaskOutcome], tasks: Sequence[PreparedTask], arms: Sequence[Arm]) -> list[TaskOutcome]:
    """``outcomes`` in the canonical order (repeat, condition, task in plan order); outcomes of tasks that are
    not in this plan (an earlier, wider run) follow, in the order they were recorded."""
    task_rank = {item.planned.task_id: index for index, item in enumerate(tasks)}
    arm_rank = {arm[0]: index for index, arm in enumerate(arms)}
    known = [o for o in outcomes if o.task_id in task_rank and o.condition in arm_rank]
    other = [o for o in outcomes if not (o.task_id in task_rank and o.condition in arm_rank)]
    known.sort(key=lambda o: (o.repeat, arm_rank[o.condition], task_rank[o.task_id]))
    return [*known, *other]


def _run_all(
    config: RunConfig, tasks: Sequence[PreparedTask], arms: Sequence[Arm], run: EvaluationRun, workroot: Path
) -> Stopped | None:
    """Run every session of the plan that has no outcome yet, appending to ``outcomes.jsonl``. Returns why the
    run stopped early, or ``None`` when every unit was started and finished."""
    out = config.out_dir
    write_run_file(run, out)
    path = out / OUTCOMES_FILE
    recorded = read_outcomes(path)
    # Rewrite what was read: a line cut short by a kill is dropped, so appended lines start on a line of their own.
    path.write_text("".join(json.dumps(o.to_dict()) + "\n" for o in recorded), encoding="utf-8")
    # An infrastructure error is not a finished measurement: it is tried again on resume.
    done = {o.key for o in recorded if not o.infra_error}
    by_id = {item.planned.task_id: item for item in tasks}
    runnable = [item.planned.task_id for item in tasks if item.skip_reason is None]
    names: list[Condition] = [arm[0] for arm in arms]
    servers = {arm[0]: arm for arm in arms}
    units = [
        unit
        for unit in schedule_units(runnable, config.repeats, config.bootstrap_seed)
        if any((unit[0], name, unit[1]) not in done for name in names)
    ]
    skipped: list[tuple[PreparedTask, Condition, int]] = [
        (item, name, repeat)
        for repeat in range(config.repeats)
        for name in names
        for item in tasks
        if item.skip_reason is not None and (item.planned.task_id, name, repeat) not in done
    ]
    sessions = sum(1 for task_id, repeat in units for name in names if (task_id, name, repeat) not in done)
    cancel = threading.Event()
    runner = _Sessions(config=config, workroot=workroot, cancel=cancel)
    with path.open("a", encoding="utf-8") as stream:
        progress = _Progress(
            stream=stream,
            done=done,
            total=sessions + len(skipped),
            cost=sum(o.cost_usd or 0.0 for o in recorded),
            limit=config.max_cost_usd,
        )
        for item, name, repeat in skipped:
            assert item.skip_reason is not None  # noqa: S101
            progress.record(_skipped(item, name, repeat, item.skip_reason))

        def run_unit(task_id: str, repeat: int) -> None:
            if cancel.is_set() or not progress.may_start():
                return
            item = by_id[task_id]
            order = condition_order(config.bootstrap_seed, task_id, repeat, names)
            for position, name in enumerate(order):
                if (task_id, name, repeat) in progress.done:
                    continue
                _, server, disallowed = servers[name]
                outcome = runner.run(item, name, repeat, server, disallowed, position=position)
                if outcome is None:  # cancelled: not recorded, so it runs again on resume
                    return
                progress.record(outcome)

        with ThreadPoolExecutor(max_workers=config.jobs, thread_name_prefix="eval-unit") as pool:
            interrupted = _drain([pool.submit(run_unit, task_id, repeat) for task_id, repeat in units], cancel)
    if interrupted:
        return Stopped("interrupted", interrupted=True)
    if progress.over_budget:
        return Stopped(
            f"stopped at the cost limit: ${progress.cost:.2f} recorded, limit ${config.max_cost_usd:.2f}; "
            "no new (task, repeat) unit was started after that"
        )
    return None


def _drain(futures: Sequence[Future[None]], cancel: threading.Event) -> bool:
    """Wait for every unit; true when the run was interrupted. On an interrupt, or an error in a unit, the units
    not yet started are dropped and the agents in flight are killed, before the error is raised again."""
    try:
        for future in futures:
            future.result()
    except KeyboardInterrupt:
        _err("interrupted: stopping the agents in flight; recorded outcomes are kept")
        return True
    else:
        return False
    finally:
        if any(not f.done() for f in futures):
            cancel.set()
            for future in futures:
                future.cancel()
            wait(futures)


# --- one session -----------------------------------------------------------------------------------------------------


@dataclass
class _Sessions:
    """Runs sessions: the agent, the retries of infrastructure errors, the files kept, and the scoring."""

    config: RunConfig
    workroot: Path
    cancel: threading.Event | None = None
    counter: itertools.count[int] = field(default_factory=lambda: itertools.count(1))
    lock: threading.Lock = field(default_factory=threading.Lock)

    def _workdir(self) -> tuple[Path, Path]:
        """A fresh working directory with an opaque name, and the path of its MCP configuration beside it."""
        with self.lock:
            number = next(self.counter)
        workdir = self.workroot / "work" / f"w{number:05d}"
        workdir.mkdir(parents=True)
        return workdir, self.workroot / "work" / f"w{number:05d}.mcp.json"

    def run(
        self,
        item: PreparedTask,
        condition: Condition,
        repeat: int,
        server: ServerCommand,
        disallowed: Sequence[str],
        *,
        position: int | None,
    ) -> TaskOutcome | None:
        """Run one session to an outcome; ``None`` when the run was cancelled while it was in flight."""
        assert item.task is not None and item.start_file is not None  # noqa: S101
        config = self.config
        parse = get_parser(config.runner.parse)
        task_id = item.planned.task_id
        label = f"{task_id} {condition} repeat {repeat}"
        directory = session_dir(config.out_dir, task_id, condition, repeat)
        retries = 0
        if (directory / META_FILE).is_file():
            # A session that finished but whose outcome was never recorded (the run was killed in between), or
            # one recorded as an infrastructure error. The first is scored from its files; the second runs again.
            kept = self._adopt(item, directory)
            if kept is not None:
                return kept
        earlier = _earlier_attempts(directory, parse)
        directory.mkdir(parents=True, exist_ok=True)
        transcript = directory / TRANSCRIPT_FILE
        while True:
            workdir, mcp_path = self._workdir()
            shutil.copyfile(item.start_file, workdir / MODEL_FILE)
            mcp_config = write_mcp_config(mcp_path, server, workdir=workdir)
            argv = build_argv(
                config.runner, prompt=item.task.prompt, mcp_config=mcp_config, disallowed_tools=disallowed
            )
            agent = run_agent(
                argv,
                cwd=workdir,
                transcript=transcript,
                timeout_seconds=config.runner.timeout_seconds,
                cancel=self.cancel,
            )
            parsed = parse(agent.read_transcript())
            status, reason = classify(
                returncode=agent.returncode, timed_out=agent.timed_out, parsed=parsed, server=SERVER_NAME
            )
            retry = status == "infra_error" and retries < INFRA_RETRIES and not agent.cancelled
            if retry:
                retries += 1
                _err(f"warning: {label}: infrastructure error ({reason}); retry {retries} of {INFRA_RETRIES}")
                earlier.append(Attempt(status, reason, agent.returncode, agent.timed_out, parsed.cost_usd))
                archive_attempt(directory, len(earlier))
            if agent.cancelled or (retry and self._pause()):
                shutil.rmtree(directory, ignore_errors=True)
                shutil.rmtree(workdir, ignore_errors=True)
                mcp_path.unlink(missing_ok=True)
                return None
            if not retry:
                break
            shutil.rmtree(workdir, ignore_errors=True)
            mcp_path.unlink(missing_ok=True)
        if agent.timed_out or agent.returncode != 0:
            why = "timed out" if agent.timed_out else f"exited {agent.returncode}"
            _err(f"warning: {label}: the agent {why} (see {transcript.relative_to(config.out_dir)})")
        SessionMeta(
            task_id=task_id,
            condition=condition,
            repeat=repeat,
            parser=config.runner.parse,
            condition_order=position,
            attempts=len(earlier) + 1,
            returncode=agent.returncode,
            timed_out=agent.timed_out,
            duration_seconds=agent.duration_seconds,
            finished_at=_now(),
            earlier=earlier,
            model_files=keep_models(workdir, directory),
        ).write(directory)
        try:
            return score_session(config.verify_env, item, directory, out_dir=config.out_dir, scratch=workdir)
        finally:
            shutil.rmtree(workdir, ignore_errors=True)
            mcp_path.unlink(missing_ok=True)

    def _adopt(self, item: PreparedTask, directory: Path) -> TaskOutcome | None:
        """The outcome of a complete session directory found on resume, unless it was an infrastructure error or
        cannot be read."""
        scratch, mcp_path = self._workdir()
        try:
            outcome = score_session(
                self.config.verify_env, item, directory, out_dir=self.config.out_dir, scratch=scratch
            )
        except (OSError, ValueError, TypeError, KeyError):
            return None
        finally:
            shutil.rmtree(scratch, ignore_errors=True)
            mcp_path.unlink(missing_ok=True)
        return None if outcome.infra_error else outcome

    def _pause(self) -> bool:
        """Wait before a retry; true when the run was cancelled meanwhile."""
        seconds = self.config.retry_pause_seconds
        if seconds is None:
            seconds = INFRA_RETRY_PAUSE_SECONDS
        if self.cancel is not None:
            return self.cancel.wait(seconds)
        threading.Event().wait(seconds)
        return False


def _earlier_attempts(directory: Path, parse: Parser) -> list[Attempt]:
    """Clear a session directory for a new session. What is there is either debris of an interrupted session, or
    a session that ended as an infrastructure error and is being tried again on resume: its attempts are kept
    (``attempt-<n>/``), since their cost counts."""
    if not directory.exists():
        return []
    earlier: list[Attempt] = []
    try:
        old = SessionMeta.read(directory)
        parsed = parse((directory / TRANSCRIPT_FILE).read_text(encoding="utf-8", errors="replace"))
        status, reason = classify(returncode=old.returncode, timed_out=old.timed_out, parsed=parsed, server=SERVER_NAME)
        earlier = [*old.earlier, Attempt(status, reason, old.returncode, old.timed_out, parsed.cost_usd)]
    except (OSError, ValueError, TypeError, KeyError):
        shutil.rmtree(directory, ignore_errors=True)
        return []
    archive_attempt(directory, len(earlier))
    for path in directory.iterdir():
        if path.is_file():
            path.unlink()
    return earlier


def score_session(env: VerifyEnv, item: PreparedTask, directory: Path, *, out_dir: Path, scratch: Path) -> TaskOutcome:
    """The outcome of one kept session, from its directory alone: ``meta.json``, the transcript and the final
    model, with the task's verifier. ``run`` calls it after each session and ``rescore`` for every kept one.
    Verification simulations are written under ``scratch``."""
    from idfkit import load_idf

    assert item.task is not None and item.start is not None  # noqa: S101
    meta = SessionMeta.read(directory)
    transcript = directory / TRANSCRIPT_FILE
    parsed = get_parser(meta.parser)(transcript.read_text(encoding="utf-8", errors="replace"))
    status, reason = classify(returncode=meta.returncode, timed_out=meta.timed_out, parsed=parsed, server=SERVER_NAME)
    label = f"{meta.task_id} {meta.condition} repeat {meta.repeat}"
    kind = item.planned.kind
    cost = None if parsed.cost_usd is None and not meta.earlier else (parsed.cost_usd or 0.0) + meta.earlier_cost_usd

    def outcome(**scored: object) -> TaskOutcome:
        facts: dict[str, object] = {
            "task_id": meta.task_id,
            "condition": meta.condition,
            "repeat": meta.repeat,
            "skip_reason": None,
            "tool_calls": len(parsed.tool_calls),
            "response_tokens": parsed.response_tokens,
            "tools_used": parsed.new_tools_used(),
            "transcript_path": transcript.relative_to(out_dir).as_posix(),
            "session_path": directory.relative_to(out_dir).as_posix(),
            "finished_at": meta.finished_at or None,
            "status": status,
            "status_reason": reason,
            "returncode": meta.returncode,
            "timed_out": meta.timed_out,
            "result_subtype": parsed.result_subtype,
            "result_is_error": parsed.is_error if parsed.has_result else None,
            "num_turns": parsed.num_turns,
            "mcp_connected": parsed.mcp_connected(SERVER_NAME),
            "mcp_tools": parsed.mcp_tool_count(SERVER_NAME),
            "attempts": meta.attempts,
            "condition_order": meta.condition_order,
            "input_tokens": parsed.input_tokens,
            "output_tokens": parsed.output_tokens,
            "cache_creation_tokens": parsed.cache_creation_tokens,
            "cache_read_tokens": parsed.cache_read_tokens,
            "cost_usd": cost,
        }
        return TaskOutcome.from_dict({**_UNSCORED, **facts, **scored})

    by: VerifiedBy = "answer_key" if kind == "question" else "simulation" if item.planned.needs_energyplus else "check"
    if kind == "control":
        by = "check"
    if status == "infra_error":
        # Nothing here says anything about the agent: not verified, and left out of every statistic.
        return outcome(verified_by=by)

    final: AnyIDFDocument | None
    try:
        final = load_idf(str(directory / MODEL_FILE))
    except Exception as exc:
        _err(f"warning: {label}: the final model does not load: {exc}")
        final = None
    changes = diff(item.start, snapshot(final)) if final is not None else None
    answer = answer_line(parsed.final_text) if kind == "question" else None
    # Only the ANSWER line is graded: without one the verifier is not asked to read the prose.
    fixed = False if kind == "question" and answer is None else _verify(env, item, final, parsed, scratch)
    answer_reason = None
    if kind == "question":
        answer_reason = NO_ANSWER_LINE if answer is None else ("correct" if fixed else "wrong")
    is_false_fix = kind == "control" and false_fix(changes)
    if kind == "control":
        fixed = not is_false_fix
    scope = list(item.scope)
    if fixed and final is not None and item.fault is not None and item.fault.repair_scope is not None:
        assert item.injected is not None  # noqa: S101
        try:
            scope += sorted(item.fault.repair_scope(final, item.injected), key=lambda k: (k.object_type, k.name))
        except Exception as exc:
            _err(f"warning: {label}: repair_scope raised {exc!r}; the injected scope alone is used")
    unwanted = 0 if changes is None or kind == "authoring" else unwanted_changes(changes, scope)
    called = {call.name for call in parsed.tool_calls if call.server is not None}
    intended_used = (
        None if meta.condition == "baseline" or not item.intended_tools else bool(called & set(item.intended_tools))
    )
    top_edited, top_correct, first_correct = _anchoring(item, parsed)
    return outcome(
        fixed=fixed,
        verified_by=by,
        unwanted_changes=unwanted,
        false_fix=is_false_fix,
        false_fix_reported=reported_false_fix(changes, parsed) if kind == "control" else None,
        intended_tool_used=intended_used,
        top_candidate_edited=top_edited,
        top_candidate_correct=top_correct,
        first_edit_correct=first_correct,
        answer=answer,
        answer_reason=answer_reason,
    )


_UNSCORED: dict[str, object] = {
    "fixed": False,
    "unwanted_changes": 0,
    "false_fix": False,
    "intended_tool_used": None,
    "top_candidate_edited": None,
    "top_candidate_correct": None,
}


def _verify(
    env: VerifyEnv, item: PreparedTask, final: AnyIDFDocument | None, parsed: ParsedTranscript, scratch: Path
) -> bool:
    """Whether the task's verifier accepts the session; one that raises counts as not fixed, with a warning.
    A control is decided from the diff by the caller."""
    kind = item.planned.kind
    if kind == "control":
        return False
    needs_ep = item.planned.needs_energyplus
    label = f"{item.planned.task_id} verify"
    try:
        if kind == "question":
            assert item.spec is not None and item.spec.verify is not None  # noqa: S101
            with item.lock:
                reference, result = _reference(env, item)
                return bool(item.spec.verify(reference, result, parsed.final_text))
        if final is None:
            return False
        result = simulate_model(final, env=env, output_dir=scratch / "verify-sim") if needs_ep else None
        if item.fault is not None:
            assert item.injected is not None  # noqa: S101
            return bool(item.fault.verify(final, result, item.injected))
        assert item.spec is not None and item.spec.verify is not None  # noqa: S101
        return bool(item.spec.verify(final, result, parsed.final_text))
    except Exception as exc:
        _err(f"warning: {label} raised {exc!r}; counted as not fixed")
        return False


def _reference(env: VerifyEnv, item: PreparedTask) -> tuple[AnyIDFDocument, SimulationResult | None]:
    """The unmodified model of a question task (and its simulation when the task needs EnergyPlus), once per
    worker thread. The caller holds ``item.lock``."""
    from idfkit import load_idf

    thread = threading.get_ident()
    if thread not in item.references:
        assert item.start_file is not None and item.scratch is not None  # noqa: S101
        doc = load_idf(str(item.start_file))
        result = (
            simulate_model(doc, env=env, output_dir=item.scratch / f"reference-sim-{thread}")
            if item.planned.needs_energyplus
            else None
        )
        item.references[thread] = (doc, result)
    return item.references[thread]


def simulate_model(doc: AnyIDFDocument, *, env: VerifyEnv, output_dir: Path) -> SimulationResult | None:
    """Simulate for verification: with ``env.weather`` when set, otherwise design days only. ``None`` when
    EnergyPlus raised; a run that failed inside EnergyPlus is returned for the verifier to read."""
    from idfkit.simulation import simulate
    from idfkit.simulation.config import find_energyplus

    try:
        energyplus = find_energyplus(path=env.energyplus_dir)
        return simulate(doc, env.weather, output_dir=output_dir, energyplus=energyplus, design_day=env.weather is None)
    except Exception as exc:
        _err(f"warning: verification simulation failed: {exc!r}")
        return None


# --- rescore ---------------------------------------------------------------------------------------------------------


def rescore_run(out_dir: Path, registry: Registry, *, energyplus_dir: Path | None, weather: Path | None) -> int:
    """Recompute ``outcomes.jsonl`` and ``summary.md`` of a run from its ``sessions/`` directory alone: no agent
    runs. Every kept session is classified and verified again with the current code, so a verifier or parser
    that was wrong can be fixed after the fact. Skipped rows are kept as they are. A session whose task needs
    EnergyPlus keeps its recorded outcome when EnergyPlus is not found. The previous file is kept as
    ``outcomes.before-rescore.jsonl``."""
    try:
        run = load_run(out_dir)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise ConfigError(f"{out_dir}: not a readable run directory ({exc!r})") from exc
    root = out_dir / SESSIONS_DIR
    if not root.is_dir():
        raise ConfigError(f"{out_dir}: no {SESSIONS_DIR}/ directory to rescore from")
    if weather is None and run.weather is not None:
        weather = Path(run.weather)
    env = VerifyEnv(energyplus_dir=energyplus_dir, weather=weather)
    outcomes = {o.key: o for o in run.outcomes}
    scratch = Path(tempfile.mkdtemp(prefix="idfkit-eval-rescore-"))
    rescored = kept = 0
    try:
        for index, directory in enumerate(sorted(p for p in root.iterdir() if (p / TASK_FILE).is_file())):
            item = _stored_task(directory, registry, scratch / f"t{index:04d}")
            if item is None:
                continue
            for meta_path in sorted(directory.glob(f"*/*/{META_FILE}")):
                session = meta_path.parent
                meta = SessionMeta.read(session)
                key = (meta.task_id, meta.condition, meta.repeat)
                if item.planned.needs_energyplus and energyplus_dir is None and item.planned.kind != "control":
                    _err(f"warning: {'/'.join(map(str, key))}: needs EnergyPlus, which was not found; outcome kept")
                    kept += 1
                    continue
                work = scratch / f"s{rescored:05d}"
                outcomes[key] = score_session(env, item, session, out_dir=out_dir, scratch=work)
                shutil.rmtree(work, ignore_errors=True)
                rescored += 1
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    previous = out_dir / OUTCOMES_FILE
    if previous.is_file():
        shutil.copyfile(previous, out_dir / "outcomes.before-rescore.jsonl")
    costs = [o.cost_usd for o in outcomes.values() if o.cost_usd is not None]
    run = replace(run, outcomes=list(outcomes.values()), total_cost_usd=sum(costs) if costs else None)
    save_run(run, out_dir)
    write_summary(run, registry, out_dir)
    _err(f"rescored {rescored} sessions ({kept} kept as recorded): {out_dir}")
    return EXIT_OK


def _stored_task(directory: Path, registry: Registry, scratch: Path) -> PreparedTask | None:
    """The prepared task of ``sessions/<task>/``, rebuilt from ``task.json`` and ``start.idf``; ``None``, with a
    warning, when its fault or task definition no longer exists."""
    from idfkit import load_idf

    stored = read_task(directory)
    item = PreparedTask(planned=stored.planned, injected=stored.injected, task=stored.task, scope=stored.scope)
    try:
        if stored.planned.kind == "fault":
            item.fault = registry.fault(stored.planned.spec_id)
        else:
            item.spec = registry.task(stored.planned.spec_id)
    except KeyError:
        _err(f"warning: {stored.planned.task_id}: no definition named {stored.planned.spec_id!r}; outcomes kept")
        return None
    item.intended_tools = list(stored.task.intended_tools)
    item.start_file = directory / START_FILE
    item.start = snapshot(load_idf(str(item.start_file)))
    item.scratch = scratch
    scratch.mkdir(parents=True, exist_ok=True)
    return item


def _anchoring(item: PreparedTask, parsed: ParsedTranscript) -> tuple[bool | None, bool | None, bool | None]:
    """``(top_candidate_edited, top_candidate_correct, first_edit_correct)`` for a fault task (SC-009a, R-37).

    The top candidate is the rank-1 ``candidates`` entry of the first successful ``diagnose_symptom`` result; the
    first edit is ``diff.first_edit_target``. All three are ``None`` for other task kinds; the first two are
    ``None`` when no ``diagnose_symptom`` result names a candidate, the third when the agent changed nothing."""
    if item.planned.kind != "fault":
        return None, None, None
    first = first_edit_target(parsed)
    first_correct = None if first is None else in_scope(first, item.scope)
    top = top_candidate(parsed)
    if top is None:
        return None, None, first_correct
    return first == top, in_scope(top, item.scope), first_correct


def top_candidate(parsed: ParsedTranscript) -> ObjectKey | None:
    """The rank-1 candidate of the first successful ``diagnose_symptom`` call, if its result names one."""
    for call in parsed.tool_calls:
        if call.server is None or call.name != "diagnose_symptom" or call.is_error:
            continue
        data = call.result_json()
        if not isinstance(data, dict):
            continue
        candidates = cast(dict[str, object], data).get("candidates")
        if not isinstance(candidates, list) or not candidates:
            continue
        items = [cast(dict[str, object], c) for c in cast(list[object], candidates) if isinstance(c, dict)]
        ranked = sorted(items, key=_rank)
        obj = ranked[0].get("object") if ranked else None
        if isinstance(obj, dict):
            key = cast(dict[str, object], obj)
            object_type, name = key.get("object_type"), key.get("name")
            if isinstance(object_type, str) and isinstance(name, str):
                return ObjectKey(object_type, name)
    return None


def in_scope(key: ObjectKey, scope: Sequence[ObjectKey]) -> bool:
    """``key`` is in ``scope``, or ``scope`` covers its whole type with an empty name."""
    return key in scope or any(not s.name and s.object_type.casefold() == key.object_type.casefold() for s in scope)


def _rank(candidate: Mapping[str, object]) -> int:
    rank = candidate.get("rank")
    return rank if isinstance(rank, int) and not isinstance(rank, bool) else sys.maxsize


def _skipped(item: PreparedTask, condition: Condition, repeat: int, reason: str) -> TaskOutcome:
    return TaskOutcome(
        task_id=item.planned.task_id,
        condition=condition,
        repeat=repeat,
        fixed=False,
        verified_by="skipped",
        skip_reason=reason,
        tool_calls=0,
        response_tokens=0,
        unwanted_changes=0,
        false_fix=False,
        tools_used=[],
        intended_tool_used=None,
        top_candidate_edited=None,
        top_candidate_correct=None,
        transcript_path="",
    )


def _write_tasks(out_dir: Path, tasks: Sequence[PreparedTask]) -> None:
    """``tasks.jsonl``: one ``EvaluationTask`` per prepared task (the rendered prompt, the answer key)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    lines: list[str] = []
    for item in tasks:
        data: dict[str, object]
        if item.task is not None:
            data = {**asdict(item.task), "skip_reason": None}
        else:
            data = {"id": item.planned.task_id, "kind": item.planned.kind, "skip_reason": item.skip_reason}
        lines.append(json.dumps(data))
    (out_dir / TASKS_FILE).write_text("".join(f"{line}\n" for line in lines), encoding="utf-8")


def _check_executable(command: str) -> None:
    if shutil.which(command) is None and not Path(command).is_file():
        raise ConfigError(f"the runner command {command!r} is not found")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _err(message: str) -> None:
    print(message, file=sys.stderr)
