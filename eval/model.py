"""Data model of the evaluation harness, mirroring data-model.md "Evaluation".

Field names and ``Literal`` values follow data-model.md exactly. Where the harness needs something the table does
not define, it is added here and named in the docstring of the class that carries it:

- ``ObjectKey`` and ``InjectedFault`` are local: idfkit 1.2.0 has no ``ObjectKey`` yet, and ``inject`` needs a
  return type.
- ``FaultType.verify`` also receives the ``InjectedFault`` its ``inject`` returned, because a verifier usually
  needs to know which object it changed. ``TaskSpec.verify`` also receives the agent's final answer text, because
  question tasks compare it with the key.
- ``TaskSpec.answer_key`` holds the function that computes a question's key from the unmodified model.
- ``TaskSpec.prompt_values`` computes the values of the template's placeholders from the unmodified model, the
  counterpart of ``InjectedFault.prompt_values`` for fault tasks. The registry sets it for control tasks
  (``support.default_prompt_values``); ``None`` means the template has no placeholders.
- ``EvaluationRun`` adds ``finished_at`` (the contract's run.json records "timestamps") and ``held_out_invalid``
  (the contract's rule: an invalid held-out fault "is recorded as ``held_out_invalid``"); ``ablation`` is derived
  from ``disallowed_tools``. It also records the server commands of both conditions (``baseline_command``,
  ``treatment_command``), since only a ``baseline_kind="pre_feature"`` run has a baseline SHA, and ``provenance``:
  what each condition's server was (command, environment, idfkit, tools) and the agent and EnergyPlus versions,
  collected by ``eval.provenance`` when the run starts.
- ``TaskOutcome.first_edit_correct`` is the baseline's side of SC-009a (research R-37): for fault tasks, whether
  the agent's first model-changing tool call targeted an object in the fault's scope. The baseline never calls
  ``diagnose_symptom``, so "changed a wrong object first" is what its "changed a wrong top candidate" is compared
  with (``stats.metric_value``).

- ``TaskOutcome`` records how the session ended, not only what it scored: the CLI's return code and result event,
  the MCP server's connection (from the ``system/init`` event), the derived ``status``, the retries, the tokens by
  kind and the cost. ``status="infra_error"`` rows are excluded from every statistic, with their partner in the
  other condition (``stats.analysis_set``). Question tasks also record the graded answer line and why it was
  marked; control tasks record the message-based false-fix figure beside the diff-based one that decides.
- ``FaultType.repair_scope`` names, in the final model, the objects a valid repair created or changed outside the
  injected scope (a new thermostat, a schedule defined under the name the fault invented). They are wanted changes.
- ``EvaluationRun`` records the schedule (seed, jobs), whether the run finished its plan (``complete``,
  ``incomplete_reason``), the cost budget and total, and ``restricted_to_baseline_hard`` (``--skip-solved``).
- ``Comparison`` carries the clustered bootstrap interval beside the task-level one, and ``GateVerdict`` the
  numbers behind each clause.

Task ids follow one convention, set by ``make_task_id``: ``"<fault or task spec id>@<reference model id>"``.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable, Mapping
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Literal, TypeAlias, TypeVar, cast, get_args

if TYPE_CHECKING:
    from idfkit.document import AnyIDFDocument
    from idfkit.simulation.result import SimulationResult

Layer = Literal["topology", "results"]
TaskKind = Literal["fault", "control", "authoring", "question"]
SpecKind = Literal["control", "authoring", "question"]
Independence = Literal["committed_before_checks", "author_blind"]
"""How a held-out fault is known to be independent of the connection checks (``eval.held_out``).
``committed_before_checks``: its file was committed before the checks were. ``author_blind``: it was written later,
by an author who had not read the checks, the server tools built on them or the designed faults; the module's
docstring says so and nothing in git can confirm it, so the report lists these faults apart."""
Condition = Literal["baseline", "treatment", "ablation"]
VerifiedBy = Literal["check", "simulation", "answer_key", "skipped"]
Status = Literal["completed", "max_turns", "timeout", "infra_error"]
"""How a session ended. ``max_turns`` and ``timeout`` are the agent's failures; ``infra_error`` is not the agent's
doing (authentication, rate limit, overload, CLI crash, MCP server not started) and is excluded from statistics."""
ToolCallClause = Literal["pass", "fail", "insufficient pairs"]
BaselineKind = Literal["feature_off", "pre_feature", "other"]
DECIDING_BASELINE_KIND: BaselineKind = "feature_off"
"""The one baseline kind whose run may decide SC-009: the treatment's own checkout and lock file with the feature
switched off (``IDFKIT_MCP_MODEL_GRAPH=off``), so the conditions differ only by the feature. ``pre_feature`` (an
old revision with an old idfkit: the feature plus everything else that changed) and ``other`` are reported only."""
Metric = Literal[
    "fix_rate", "tool_calls", "response_tokens", "unwanted_changes", "false_fix_rate", "wrong_top_candidate_rate"
]
Effect = Literal["fix_rate", "tool_calls"]

LAYERS: tuple[Layer, ...] = get_args(Layer)
METRICS: tuple[Metric, ...] = get_args(Metric)

MIN_REPEATS = 3
"""FR-042a: every task runs at least three times per condition."""

TASK_ID_SEPARATOR = "@"

OUTCOMES_FILE = "outcomes.jsonl"
RUN_FILE = "run.json"
TRANSCRIPTS_DIR = "transcripts"
SESSIONS_DIR = "sessions"
"""``<out>/sessions/<task>/<condition>/<repeat>/``: the final model, the transcript and ``meta.json`` of one session."""


@dataclass(frozen=True, eq=False)
class ObjectKey:
    """An object's identity: type and name, compared case-insensitively (data-model.md, Shared)."""

    object_type: str
    name: str

    def _folded(self) -> tuple[str, str]:
        return (self.object_type.casefold(), self.name.casefold())

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, ObjectKey):
            return NotImplemented
        return self._folded() == other._folded()

    def __hash__(self) -> int:
        return hash(self._folded())


@dataclass(frozen=True)
class InjectedFault:
    """What ``FaultType.inject`` did to one model.

    Attributes:
        scope: Objects the fault touched. Changes outside it (and outside ``FaultType.scope``) are unwanted.
        object_names: Names the rendered prompt must not contain (the injected objects).
        field_names: Field names the rendered prompt must not contain.
        prompt_values: Values for the placeholders of the prompt template, for example ``{"zone": "SPACE1-1"}``.
        details: Free-form facts the verifier needs, for example the original field value.
    """

    scope: list[ObjectKey]
    object_names: list[str] = field(default_factory=list[str])
    field_names: list[str] = field(default_factory=list[str])
    prompt_values: dict[str, str] = field(default_factory=dict[str, str])
    details: dict[str, str] = field(default_factory=dict[str, str])


Injector: TypeAlias = "Callable[[AnyIDFDocument], InjectedFault]"
FaultVerifier: TypeAlias = "Callable[[AnyIDFDocument, SimulationResult | None, InjectedFault], bool]"
RepairScope: TypeAlias = "Callable[[AnyIDFDocument, InjectedFault], set[ObjectKey]]"
TaskVerifier: TypeAlias = "Callable[[AnyIDFDocument, SimulationResult | None, str | None], bool]"
AnswerKey: TypeAlias = "Callable[[AnyIDFDocument], str]"
PromptValues: TypeAlias = "Callable[[AnyIDFDocument], dict[str, str]]"


@dataclass(frozen=True)
class FaultType:
    """A fault type, defined by a module under ``eval/faults/`` (designed) or ``eval/faults/held_out/``.

    ``scope`` is the static part of the scope; ``inject`` returns the per-model scope in ``InjectedFault.scope``,
    and the effective scope is their union (``effective_scope``). ``repair_scope(final, injected)``, optional, returns
    the objects of the final model that a repair ``verify`` accepts may have created or changed beyond that scope;
    the harness adds them to the scope of a session whose model ``verify`` accepted. ``defined_in_commit`` is filled by the registry
    from git (R-33); a fault module leaves it empty. ``held_out`` must match the directory the module is in.
    ``independence`` says which route of the held-out check a held-out fault takes (see ``Independence``); a designed
    fault keeps the default.
    """

    id: str
    layer: Layer
    description: str
    held_out: bool
    applies_to: list[str]
    intended_tools: list[str]
    prompt_template: str
    needs_energyplus: bool
    inject: Injector
    verify: FaultVerifier
    defined_in_commit: str = ""
    scope: list[ObjectKey] = field(default_factory=list[ObjectKey])
    repair_scope: RepairScope | None = None
    independence: Independence = "committed_before_checks"

    def __post_init__(self) -> None:
        _check_literal(self.layer, Layer, "FaultType.layer")
        _check_literal(self.independence, Independence, "FaultType.independence")
        if self.independence == "author_blind" and not self.held_out:
            raise ValueError(f"fault {self.id!r}: independence 'author_blind' is for held-out faults only")
        if self.held_out and self.intended_tools:
            raise ValueError(f"held-out fault {self.id!r} must have no intended_tools")

    def effective_scope(self, injected: InjectedFault) -> list[ObjectKey]:
        """The static scope and the injected scope, without duplicates, in order."""
        seen: dict[ObjectKey, None] = {}
        for key in [*self.scope, *injected.scope]:
            seen.setdefault(key, None)
        return list(seen)


@dataclass(frozen=True)
class TaskSpec:
    """A non-fault task: one module under ``eval/tasks/authoring|questions/`` or an entry of ``controls.toml``.

    ``verify`` is required for authoring and question tasks; control tasks are decided by the diff (any model change
    or any reported fault is a false fix), so theirs is ``None``. ``answer_key`` is required for question tasks.
    ``prompt_values`` fills the template's placeholders from the unmodified model (``None``: no placeholders).
    """

    id: str
    kind: SpecKind
    layer: Layer
    applies_to: list[str]
    prompt_template: str
    intended_tools: list[str]
    needs_energyplus: bool
    verify: TaskVerifier | None = None
    answer_key: AnswerKey | None = None
    prompt_values: PromptValues | None = None

    def __post_init__(self) -> None:
        _check_literal(self.kind, SpecKind, "TaskSpec.kind")
        _check_literal(self.layer, Layer, "TaskSpec.layer")
        if self.kind in ("authoring", "question") and self.verify is None:
            raise ValueError(f"{self.kind} task {self.id!r} needs a verify function")
        if self.kind == "question" and self.answer_key is None:
            raise ValueError(f"question task {self.id!r} needs an answer_key function")
        if self.kind == "control" and self.intended_tools:
            raise ValueError(f"control task {self.id!r} must have no intended_tools")


@dataclass(frozen=True)
class EvaluationTask:
    """One concrete task: a fault or spec applied to one reference model, with its rendered prompt."""

    id: str
    kind: TaskKind
    fault_id: str | None
    model_file: str
    prompt: str
    answer_key: str | None
    success: str
    intended_tools: list[str]

    def __post_init__(self) -> None:
        _check_literal(self.kind, TaskKind, "EvaluationTask.kind")
        if (self.kind == "fault") != (self.fault_id is not None):
            raise ValueError(f"task {self.id!r}: fault_id is set exactly for fault tasks")


@dataclass(frozen=True)
class TaskOutcome:
    """One task, condition and repeat (one line of ``outcomes.jsonl``). ``repeat`` is 0-based."""

    task_id: str
    condition: Condition
    repeat: int
    fixed: bool
    verified_by: VerifiedBy
    skip_reason: str | None
    tool_calls: int
    response_tokens: int
    unwanted_changes: int
    false_fix: bool
    tools_used: list[str]
    intended_tool_used: bool | None
    top_candidate_edited: bool | None
    top_candidate_correct: bool | None
    transcript_path: str
    first_edit_correct: bool | None = None
    finished_at: str | None = None
    status: Status = "completed"
    status_reason: str | None = None
    returncode: int | None = None
    timed_out: bool = False
    result_subtype: str | None = None
    result_is_error: bool | None = None
    num_turns: int | None = None
    mcp_connected: bool | None = None
    mcp_tools: int | None = None
    attempts: int = 1
    condition_order: int | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    cache_creation_tokens: int = 0
    cache_read_tokens: int = 0
    cost_usd: float | None = None
    answer: str | None = None
    answer_reason: str | None = None
    false_fix_reported: bool | None = None
    session_path: str = ""

    def __post_init__(self) -> None:
        _check_literal(self.condition, Condition, "TaskOutcome.condition")
        _check_literal(self.verified_by, VerifiedBy, "TaskOutcome.verified_by")
        _check_literal(self.status, Status, "TaskOutcome.status")
        if self.repeat < 0:
            raise ValueError(f"repeat must be 0-based, got {self.repeat}")
        if self.verified_by == "skipped" and not self.skip_reason:
            raise ValueError(f"outcome {self.task_id!r}: skip_reason is required when skipped")

    @property
    def skipped(self) -> bool:
        return self.verified_by == "skipped"

    @property
    def infra_error(self) -> bool:
        return self.status == "infra_error"

    @property
    def scored(self) -> bool:
        """The session ran and its result says something about the agent: not skipped, not an infrastructure error."""
        return not self.skipped and not self.infra_error

    @property
    def key(self) -> tuple[str, Condition, int]:
        return (self.task_id, self.condition, self.repeat)

    def to_dict(self) -> dict[str, object]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Mapping[str, object]) -> TaskOutcome:
        return cls(
            task_id=_req(data, "task_id", str),
            condition=cast(Condition, _req(data, "condition", str)),
            repeat=_req(data, "repeat", int),
            fixed=_req(data, "fixed", bool),
            verified_by=cast(VerifiedBy, _req(data, "verified_by", str)),
            skip_reason=_opt(data, "skip_reason", str),
            tool_calls=_req(data, "tool_calls", int),
            response_tokens=_req(data, "response_tokens", int),
            unwanted_changes=_req(data, "unwanted_changes", int),
            false_fix=_req(data, "false_fix", bool),
            tools_used=_str_list(data, "tools_used"),
            intended_tool_used=_opt(data, "intended_tool_used", bool),
            top_candidate_edited=_opt(data, "top_candidate_edited", bool),
            top_candidate_correct=_opt(data, "top_candidate_correct", bool),
            transcript_path=_req(data, "transcript_path", str),
            first_edit_correct=_opt(data, "first_edit_correct", bool),
            finished_at=_opt(data, "finished_at", str),
            status=cast(Status, _opt(data, "status", str) or "completed"),
            status_reason=_opt(data, "status_reason", str),
            returncode=_opt(data, "returncode", int),
            timed_out=_opt(data, "timed_out", bool) or False,
            result_subtype=_opt(data, "result_subtype", str),
            result_is_error=_opt(data, "result_is_error", bool),
            num_turns=_opt(data, "num_turns", int),
            mcp_connected=_opt(data, "mcp_connected", bool),
            mcp_tools=_opt(data, "mcp_tools", int),
            attempts=_opt(data, "attempts", int) or 1,
            condition_order=_opt(data, "condition_order", int),
            input_tokens=_opt(data, "input_tokens", int) or 0,
            output_tokens=_opt(data, "output_tokens", int) or 0,
            cache_creation_tokens=_opt(data, "cache_creation_tokens", int) or 0,
            cache_read_tokens=_opt(data, "cache_read_tokens", int) or 0,
            cost_usd=_opt_float(data, "cost_usd"),
            answer=_opt(data, "answer", str),
            answer_reason=_opt(data, "answer_reason", str),
            false_fix_reported=_opt(data, "false_fix_reported", bool),
            session_path=_opt(data, "session_path", str) or "",
        )


def can_decide_gate(baseline_kind: BaselineKind, *, ablation: bool) -> bool:
    """Whether a run may decide SC-009: only a ``feature_off`` baseline, and never an ablation run."""
    return baseline_kind == DECIDING_BASELINE_KIND and not ablation


@dataclass(frozen=True)
class EvaluationRun:
    """One evaluation run (``run.json``; the outcomes are written to ``outcomes.jsonl``)."""

    run_id: str
    started_at: str
    runner_command: str
    model_identifier: str
    baseline_kind: BaselineKind
    baseline_sha: str
    baseline_idfkit: str
    treatment_revision: str
    disallowed_tools: list[str]
    repeats: int
    bootstrap_seed: int
    bootstrap_resamples: int
    outcomes: list[TaskOutcome] = field(default_factory=list[TaskOutcome])
    finished_at: str | None = None
    held_out_invalid: list[str] = field(default_factory=list[str])
    baseline_command: str | None = None
    treatment_command: str | None = None
    provenance: dict[str, object] | None = None
    schedule_seed: int | None = None
    jobs: int = 1
    complete: bool = True
    incomplete_reason: str | None = None
    max_cost_usd: float | None = None
    total_cost_usd: float | None = None
    restricted_to_baseline_hard: bool = False
    weather: str | None = None
    withheld_tools: list[str] = field(default_factory=list[str])
    """Server tools neither condition could call (the runner's ``withheld_tools``)."""

    def __post_init__(self) -> None:
        _check_literal(self.baseline_kind, BaselineKind, "EvaluationRun.baseline_kind")
        if self.repeats < MIN_REPEATS:
            raise ValueError(f"repeats must be at least {MIN_REPEATS} (FR-042a), got {self.repeats}")

    @property
    def ablation(self) -> bool:
        """Ablation runs disallow tools on the agent side (R-31) and never decide SC-009."""
        return bool(self.disallowed_tools)

    @property
    def decides_gate(self) -> bool:
        """Whether this run may decide SC-009 (``can_decide_gate``)."""
        return can_decide_gate(self.baseline_kind, ablation=self.ablation)

    def to_dict(self, *, include_outcomes: bool = False) -> dict[str, object]:
        data = asdict(self)
        data["ablation"] = self.ablation
        if not include_outcomes:
            del data["outcomes"]
        return data

    @classmethod
    def from_dict(cls, data: Mapping[str, object], outcomes: Iterable[TaskOutcome] = ()) -> EvaluationRun:
        return cls(
            run_id=_req(data, "run_id", str),
            started_at=_req(data, "started_at", str),
            runner_command=_req(data, "runner_command", str),
            model_identifier=_req(data, "model_identifier", str),
            baseline_kind=cast(BaselineKind, _req(data, "baseline_kind", str)),
            baseline_sha=_req(data, "baseline_sha", str),
            baseline_idfkit=_req(data, "baseline_idfkit", str),
            treatment_revision=_req(data, "treatment_revision", str),
            disallowed_tools=_str_list(data, "disallowed_tools"),
            repeats=_req(data, "repeats", int),
            bootstrap_seed=_req(data, "bootstrap_seed", int),
            bootstrap_resamples=_req(data, "bootstrap_resamples", int),
            outcomes=list(outcomes),
            finished_at=_opt(data, "finished_at", str),
            held_out_invalid=_str_list(data, "held_out_invalid") if "held_out_invalid" in data else [],
            baseline_command=_opt(data, "baseline_command", str),
            treatment_command=_opt(data, "treatment_command", str),
            provenance=_opt_object(data, "provenance"),
            schedule_seed=_opt(data, "schedule_seed", int),
            jobs=_opt(data, "jobs", int) or 1,
            complete=True if data.get("complete") is None else _req(data, "complete", bool),
            incomplete_reason=_opt(data, "incomplete_reason", str),
            max_cost_usd=_opt_float(data, "max_cost_usd"),
            total_cost_usd=_opt_float(data, "total_cost_usd"),
            restricted_to_baseline_hard=_opt(data, "restricted_to_baseline_hard", bool) or False,
            weather=_opt(data, "weather", str),
            withheld_tools=_str_list(data, "withheld_tools") if "withheld_tools" in data else [],
        )


@dataclass(frozen=True)
class Comparison:
    """One metric over one scope, from paired task means (R-32). ``difference`` is treatment minus baseline.

    ``ci_low``/``ci_high`` is the task-level bootstrap interval (tasks resampled as if independent);
    ``cluster_ci_low``/``cluster_ci_high`` is the clustered one (fault types resampled, then tasks within type),
    over ``clusters`` clusters, and is the one every verdict reads. ``pairs`` is set for comparisons restricted to
    (task, repeat) pairs, such as tool calls on pairs solved in both conditions.
    """

    scope: str
    metric: Metric
    tasks: int
    baseline: float
    treatment: float
    difference: float
    ci_low: float
    ci_high: float
    descriptive_only: bool
    cluster_ci_low: float | None = None
    cluster_ci_high: float | None = None
    clusters: int | None = None
    pairs: int | None = None

    @property
    def verdict_low(self) -> float:
        """Lower bound a verdict reads: the clustered one, the task-level one when no clustering was computed."""
        return self.ci_low if self.cluster_ci_low is None else self.cluster_ci_low

    @property
    def verdict_high(self) -> float:
        return self.ci_high if self.cluster_ci_high is None else self.cluster_ci_high

    def __post_init__(self) -> None:
        _check_literal(self.metric, Metric, "Comparison.metric")

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass(frozen=True)
class GateVerdict:
    """The SC-009 decision for one layer, with each clause.

    ``tool_calls_clause`` is the "fewer tool calls at no lower fix rate" clause on the (task, repeat) pairs solved
    in both conditions: ``"insufficient pairs"`` when fewer than ``stats.MIN_BOTH_SOLVED_PAIRS`` exist, in which
    case it neither passes nor fails and cannot be the effect. ``details`` holds the numbers behind the clauses
    (estimates, clustered intervals, margins) for the report.
    """

    effect: Effect | None
    ci_excludes_zero: bool
    held_out_direction: bool
    no_more_unwanted_changes: bool
    no_more_false_fixes: bool
    wrong_top_candidate_ok: bool | None
    valid: bool
    passes: bool
    tool_calls_clause: ToolCallClause = "insufficient pairs"
    details: dict[str, str] = field(default_factory=dict[str, str])

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


def make_task_id(spec_id: str, model_id: str) -> str:
    """The id of the task applying fault or task spec ``spec_id`` to reference model ``model_id``."""
    if TASK_ID_SEPARATOR in spec_id or TASK_ID_SEPARATOR in model_id:
        raise ValueError(f"ids must not contain {TASK_ID_SEPARATOR!r}: {spec_id!r}, {model_id!r}")
    return f"{spec_id}{TASK_ID_SEPARATOR}{model_id}"


def split_task_id(task_id: str) -> tuple[str, str]:
    """Inverse of ``make_task_id``: ``(spec_id, model_id)``."""
    spec_id, sep, model_id = task_id.partition(TASK_ID_SEPARATOR)
    if not sep:
        raise ValueError(f"not a task id: {task_id!r}")
    return spec_id, model_id


def save_run(run: EvaluationRun, out_dir: Path) -> None:
    """Write ``run.json`` and ``outcomes.jsonl`` into ``out_dir`` (created if missing)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    write_run_file(run, out_dir)
    lines = [json.dumps(outcome.to_dict()) for outcome in run.outcomes]
    _replace_text(out_dir / OUTCOMES_FILE, "".join(f"{line}\n" for line in lines))


def write_run_file(run: EvaluationRun, out_dir: Path) -> None:
    """Write ``run.json`` alone (a run in progress appends its outcomes itself)."""
    _replace_text(out_dir / RUN_FILE, json.dumps(run.to_dict(), indent=2) + "\n")


def _replace_text(path: Path, text: str) -> None:
    """Write through a temporary file and a rename, so an interrupted write never leaves half a file."""
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(text, encoding="utf-8")
    temporary.replace(path)


def load_run(run_dir: Path) -> EvaluationRun:
    """Read a run directory written by ``save_run``. ``outcomes.jsonl`` may be absent (it is not committed)."""
    raw: object = json.loads((run_dir / RUN_FILE).read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise TypeError(f"{run_dir / RUN_FILE}: expected a JSON object")
    return EvaluationRun.from_dict(cast(dict[str, object], raw), read_outcomes(run_dir / OUTCOMES_FILE))


def read_outcomes(path: Path) -> list[TaskOutcome]:
    """The outcomes of ``outcomes.jsonl``, in file order; empty when the file is absent.

    The file is appended one line per outcome while a run is in progress, so a run killed mid-write can leave a
    last line that is not complete JSON: that line alone is dropped (its session is run again on resume). A later
    line for the same (task, condition, repeat) replaces an earlier one, in the earlier one's position.
    """
    if not path.is_file():
        return []
    lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    found: dict[tuple[str, str, int], TaskOutcome] = {}
    for number, line in enumerate(lines, start=1):
        try:
            item: object = json.loads(line)
        except ValueError:
            if number == len(lines):
                break
            raise
        if not isinstance(item, dict):
            raise TypeError(f"{path}: expected one JSON object per line")
        outcome = TaskOutcome.from_dict(cast(dict[str, object], item))
        found[outcome.key] = outcome
    return list(found.values())


_T = TypeVar("_T", str, int, bool)


def _req(data: Mapping[str, object], key: str, kind: type[_T]) -> _T:
    if key not in data:
        raise KeyError(key)
    value = data[key]
    # bool is a subclass of int: an int field must not accept True/False.
    if not isinstance(value, kind) or (kind is int and isinstance(value, bool)):
        raise TypeError(f"{key}: expected {kind.__name__}, got {type(value).__name__}")
    return value


def _opt(data: Mapping[str, object], key: str, kind: type[_T]) -> _T | None:
    if data.get(key) is None:
        return None
    return _req(data, key, kind)


def _opt_object(data: Mapping[str, object], key: str) -> dict[str, object] | None:
    value = data.get(key)
    if value is None:
        return None
    if not isinstance(value, dict):
        raise TypeError(f"{key} must be an object, got {type(value).__name__}")
    return cast("dict[str, object]", value)


def _opt_float(data: Mapping[str, object], key: str) -> float | None:
    value = data.get(key)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{key}: expected a number, got {type(value).__name__}")
    return float(value)


def _str_list(data: Mapping[str, object], key: str) -> list[str]:
    value = data.get(key)
    if not isinstance(value, list):
        raise TypeError(f"{key}: expected a list of strings")
    items = cast(list[object], value)
    if not all(isinstance(item, str) for item in items):
        raise TypeError(f"{key}: expected a list of strings")
    return cast(list[str], items)


def _check_literal(value: str, literal: object, name: str) -> None:
    allowed = get_args(literal)
    if value not in allowed:
        raise ValueError(f"{name} must be one of {allowed}, got {value!r}")
