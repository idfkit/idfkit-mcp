"""What a run keeps of each agent session, and how a session's ending is classified.

**Layout** (under the run's ``--out`` directory)::

    sessions/<task id>/task.json                       the rendered task: prompt, injected fault, scope
    sessions/<task id>/start.idf                       the model the agent started from
    sessions/<task id>/<condition>/<repeat>/
        model.idf                                      the final model (and any other model file the agent saved)
        transcript.jsonl                               the agent CLI's output; .stderr.txt and .meta.json beside it
        meta.json                                      how the session ran (see ``SessionMeta``)
        attempt-<n>/                                   the transcript of an attempt retried as an infrastructure error

Everything scoring needs is here, so ``python -m eval rescore --out <dir>`` recomputes ``outcomes.jsonl`` and
``summary.md`` from these files with the current verifiers, without running an agent.

**Status** (``classify``). ``infra_error`` means the session says nothing about the agent:

- the MCP server did not connect, or exposed no tool (the ``system/init`` event);
- the CLI reported a model API failure: authentication, rate limit, overload (``ParsedTranscript.api_error``);
- no model turn at all, whatever the return code (a CLI that crashed at start-up, an empty transcript);
- the transcript has no final ``result`` event and the session did not time out (a CLI that crashed mid-session);
- the ``result`` event reports an error other than the turn limit (``error_during_execution``).

Otherwise ``timeout`` (the wall-clock limit hit after at least one model turn) and ``max_turns`` (the CLI's turn
limit) are the agent's failures, and anything else is ``completed``. The checks run in that order, so an outage
during a session that would also have timed out is an infrastructure error.
"""

from __future__ import annotations

import json
import shutil
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import cast, get_args

from eval.config import ReferenceModel
from eval.model import (
    LAYERS,
    SESSIONS_DIR,
    Condition,
    EvaluationTask,
    InjectedFault,
    Layer,
    ObjectKey,
    Status,
    TaskKind,
)
from eval.parsers import ParsedTranscript
from eval.registry import PlannedTask

TASK_FILE = "task.json"
START_FILE = "start.idf"
META_FILE = "meta.json"
TRANSCRIPT_FILE = "transcript.jsonl"
MODEL_SUFFIXES = (".idf", ".epjson")
"""Top-level files of the agent's working directory kept as the session's models."""


def task_dir(out_dir: Path, task_id: str) -> Path:
    return out_dir / SESSIONS_DIR / task_id


def session_dir(out_dir: Path, task_id: str, condition: str, repeat: int) -> Path:
    return task_dir(out_dir, task_id) / condition / str(repeat)


@dataclass(frozen=True)
class Attempt:
    """One attempt of a session that ended as an infrastructure error and was retried."""

    status: Status
    reason: str | None
    returncode: int | None
    timed_out: bool
    cost_usd: float | None


@dataclass(frozen=True)
class SessionMeta:
    """``meta.json`` of one session: the facts scoring cannot read from the transcript or the model.

    Attributes:
        parser: The transcript parser's name (``RunnerConfig.parse``), so a rescore reads it the same way.
        condition_order: 0 when this condition ran first of its (task, repeat) unit, 1 when second.
        attempts: Attempts made; more than one when earlier ones were infrastructure errors.
        earlier: Those earlier attempts. Their cost counts toward the session's.
        returncode, timed_out, duration_seconds: Of the last attempt.
        model_files: The model files kept, relative to the session directory; ``model.idf`` is the one scored.
        finished_at: When the last attempt ended (UTC, ISO 8601).
    """

    task_id: str
    condition: Condition
    repeat: int
    parser: str
    condition_order: int | None
    attempts: int
    returncode: int | None
    timed_out: bool
    duration_seconds: float
    finished_at: str
    earlier: list[Attempt] = field(default_factory=list[Attempt])
    model_files: list[str] = field(default_factory=list[str])

    @property
    def earlier_cost_usd(self) -> float:
        return sum(a.cost_usd or 0.0 for a in self.earlier)

    def write(self, directory: Path) -> None:
        (directory / META_FILE).write_text(json.dumps(asdict(self), indent=2) + "\n", encoding="utf-8")

    @classmethod
    def read(cls, directory: Path) -> SessionMeta:
        data = _object(directory / META_FILE)
        earlier = [
            Attempt(
                status=cast(Status, str(a["status"])),
                reason=None if a.get("reason") is None else str(a["reason"]),
                returncode=_int(a.get("returncode")),
                timed_out=a.get("timed_out") is True,
                cost_usd=_float(a.get("cost_usd")),
            )
            for a in _objects(data.get("earlier"))
        ]
        return cls(
            task_id=str(data["task_id"]),
            condition=cast(Condition, str(data["condition"])),
            repeat=int(cast(int, data["repeat"])),
            parser=str(data["parser"]),
            condition_order=_int(data.get("condition_order")),
            attempts=_int(data.get("attempts")) or 1,
            returncode=_int(data.get("returncode")),
            timed_out=data.get("timed_out") is True,
            duration_seconds=_float(data.get("duration_seconds")) or 0.0,
            finished_at=str(data.get("finished_at") or ""),
            earlier=earlier,
            model_files=[str(f) for f in cast(list[object], data.get("model_files") or [])],
        )


def classify(
    *, returncode: int | None, timed_out: bool, parsed: ParsedTranscript, server: str
) -> tuple[Status, str | None]:
    """``(status, reason)`` of one attempt; see the module docstring for the rules and their order."""
    if parsed.mcp_connected(server) is False:
        state = parsed.mcp_servers.get(server, "absent")
        return "infra_error", f"mcp_server_not_connected ({state})"
    if parsed.mcp_tool_count(server) == 0:
        return "infra_error", "mcp_server_exposed_no_tools"
    if parsed.api_error is not None:
        return "infra_error", f"api_error: {parsed.api_error}"
    if parsed.assistant_turns == 0:
        how = "timed out" if timed_out else f"return code {returncode}"
        return "infra_error", f"no_assistant_turn ({how})"
    if timed_out:
        return "timeout", None
    if parsed.result_subtype == "error_max_turns":
        return "max_turns", None
    if not parsed.has_result:
        return "infra_error", f"no_result_event (return code {returncode})"
    if parsed.is_error:
        return "infra_error", f"result_error: {parsed.result_subtype}"
    return "completed", None


def archive_attempt(directory: Path, number: int) -> None:
    """Move the transcript files of attempt ``number`` into ``attempt-<number>/`` before the next attempt."""
    target = directory / f"attempt-{number}"
    target.mkdir(parents=True, exist_ok=True)
    for path in directory.glob("transcript.*"):
        path.replace(target / path.name)


def keep_models(workdir: Path, directory: Path) -> list[str]:
    """Copy the model files at the top of the agent's working directory into the session directory."""
    kept: list[str] = []
    for path in sorted(workdir.iterdir()):
        if path.is_file() and path.suffix.casefold() in MODEL_SUFFIXES:
            shutil.copyfile(path, directory / path.name)
            kept.append(path.name)
    return kept


# --- task.json -------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class StoredTask:
    """``task.json``: what a rescore needs to rebuild a prepared task without the reference model."""

    planned: PlannedTask
    task: EvaluationTask
    injected: InjectedFault | None
    scope: list[ObjectKey]


def write_task(directory: Path, stored: StoredTask) -> None:
    injected = stored.injected
    data: dict[str, object] = {
        "planned": {
            "task_id": stored.planned.task_id,
            "spec_id": stored.planned.spec_id,
            "kind": stored.planned.kind,
            "layer": stored.planned.layer,
            "model": asdict(stored.planned.model),
            "model_path": str(stored.planned.model_path),
            "needs_energyplus": stored.planned.needs_energyplus,
            "held_out": stored.planned.held_out,
        },
        "task": asdict(stored.task),
        "injected": None
        if injected is None
        else {
            "scope": _keys(injected.scope),
            "object_names": injected.object_names,
            "field_names": injected.field_names,
            "prompt_values": injected.prompt_values,
            "details": injected.details,
        },
        "scope": _keys(stored.scope),
    }
    directory.mkdir(parents=True, exist_ok=True)
    (directory / TASK_FILE).write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def read_task(directory: Path) -> StoredTask:
    data = _object(directory / TASK_FILE)
    planned = cast(dict[str, object], data["planned"])
    model = cast(dict[str, object], planned["model"])
    task = cast(dict[str, object], data["task"])
    raw_injected = data.get("injected")
    injected: InjectedFault | None = None
    if isinstance(raw_injected, dict):
        inj = cast(dict[str, object], raw_injected)
        injected = InjectedFault(
            scope=_object_keys(inj.get("scope")),
            object_names=_strings(inj.get("object_names")),
            field_names=_strings(inj.get("field_names")),
            prompt_values=_string_map(inj.get("prompt_values")),
            details=_string_map(inj.get("details")),
        )
    return StoredTask(
        planned=PlannedTask(
            task_id=str(planned["task_id"]),
            spec_id=str(planned["spec_id"]),
            kind=_kind(planned["kind"]),
            layer=_layer(planned["layer"]),
            model=ReferenceModel(
                id=str(model["id"]),
                file=str(model["file"]),
                version=str(model["version"]),
                tags=_strings(model["tags"]),
            ),
            model_path=Path(str(planned["model_path"])),
            needs_energyplus=planned["needs_energyplus"] is True,
            held_out=planned["held_out"] is True,
            skip_reason=None,
        ),
        task=EvaluationTask(
            id=str(task["id"]),
            kind=_kind(task["kind"]),
            fault_id=None if task.get("fault_id") is None else str(task["fault_id"]),
            model_file=str(task["model_file"]),
            prompt=str(task["prompt"]),
            answer_key=None if task.get("answer_key") is None else str(task["answer_key"]),
            success=str(task["success"]),
            intended_tools=_strings(task.get("intended_tools")),
        ),
        injected=injected,
        scope=_object_keys(data.get("scope")),
    )


def _kind(value: object) -> TaskKind:
    if value not in get_args(TaskKind):
        raise ValueError(f"not a task kind: {value!r}")
    return cast(TaskKind, value)


def _layer(value: object) -> Layer:
    if value not in LAYERS:
        raise ValueError(f"not a layer: {value!r}")
    return value


def _keys(keys: list[ObjectKey]) -> list[list[str]]:
    return [[key.object_type, key.name] for key in keys]


def _object_keys(value: object) -> list[ObjectKey]:
    pairs = cast(list[list[object]], value) if isinstance(value, list) else []
    return [ObjectKey(str(pair[0]), str(pair[1])) for pair in pairs]


def _strings(value: object) -> list[str]:
    return [str(item) for item in cast(list[object], value)] if isinstance(value, list) else []


def _string_map(value: object) -> dict[str, str]:
    return {str(k): str(v) for k, v in cast(Mapping[object, object], value).items()} if isinstance(value, dict) else {}


def _object(path: Path) -> dict[str, object]:
    raw: object = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise TypeError(f"{path}: expected a JSON object")
    return cast(dict[str, object], raw)


def _objects(value: object) -> list[dict[str, object]]:
    if not isinstance(value, list):
        return []
    return [cast(dict[str, object], item) for item in cast(list[object], value) if isinstance(item, dict)]


def _int(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _float(value: object) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None
