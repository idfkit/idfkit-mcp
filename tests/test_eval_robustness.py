"""Tests of what makes a long evaluation run trustworthy and resumable. No LLM and no real agent CLI: the
end-to-end runs use the fake agent of ``tests/fixtures/eval/fake_agent.py``, which can fail on demand.

Sections: session status and infrastructure errors; scheduling; resume, cost limit and interruption; kept sessions
and rescore; parallel units; the analysis set, the clustered bootstrap and the tool-call clause; the restricted
(``--skip-solved``) report; control false fixes and repair scopes; the answer instruction in the prompt lint.
"""

from __future__ import annotations

import itertools
import json
import os
import signal
import sys
import threading
import time
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any, cast

import pytest
from idfkit.document import AnyIDFDocument

from eval import __main__ as cli
from eval import execute
from eval.answers import ANSWER_INSTRUCTION, LIST_INSTRUCTION, question_suffix
from eval.diff import diff, false_fix, snapshot, unwanted_changes
from eval.execute import MODEL_NOTE, PreparedTask, VerifyEnv, condition_order, final_prompt, schedule_units
from eval.lint import lint_prompt, lint_template
from eval.model import (
    Condition,
    EvaluationRun,
    GateVerdict,
    ObjectKey,
    TaskOutcome,
    load_run,
    read_outcomes,
    save_run,
)
from eval.parsers import ParsedTranscript, claude_stream_json
from eval.registry import PlannedTask, Registry, discover
from eval.report import render_summary
from eval.runner import AgentRun, run_agent
from eval.sessions import SessionMeta, classify, read_task, session_dir
from eval.stats import (
    MIN_BOTH_SOLVED_PAIRS,
    TaskInfo,
    analysis_set,
    bootstrap_interval,
    both_solved_tool_calls,
    cluster_bootstrap_interval,
    compare,
    layer_gate,
    metric_value,
    task_clusters,
)
from tests.test_eval_definitions import _fault_cases as fault_cases
from tests.test_eval_definitions import _fresh as fresh_model
from tests.test_eval_definitions import _model as reference_model
from tests.test_eval_definitions import _registry as real_registry
from tests.test_eval_definitions import needs_models
from tests.test_eval_harness import FIXTURES, _e2e_args, _e2e_eval_dir, _outcome, _run
from tests.test_eval_harness import _fake_surroundings as fake_surroundings

SESSIONS = 18


@pytest.fixture(autouse=True)
def _surroundings(monkeypatch: pytest.MonkeyPatch) -> None:  # pyright: ignore[reportUnusedFunction]
    """The checkout reads as clean and no server is started to list its tools, as in test_eval_harness."""
    fake_surroundings(monkeypatch)


"""Agent sessions of the end-to-end plan: 3 runnable tasks, 3 repeats, 2 conditions. A fourth task is skipped."""
RUNNABLE = ["control_review@a", "first_zone@a", "zone_multiplier@a"]
CONDITIONS: list[Condition] = ["baseline", "treatment"]


REPAIR_ADDS_AN_OBJECT = {
    "packaged_unit_availability_off",
    "wrong_heating_setpoint_schedule",
    "uninsulated_exterior_wall",
}
"""Designed faults with a ``repair_scope``: ``verify`` accepts a repair that adds a schedule or a construction."""


# --- helpers ---------------------------------------------------------------------------------------------------------


def _harness(
    root: Path, monkeypatch: pytest.MonkeyPatch, *extra: str, failures: Sequence[str] = ()
) -> tuple[int, Path, list[dict[str, object]]]:
    """Run ``eval run`` in ``root`` with the fake agent; return the exit code, the run directory and the whole
    agent log so far. Calling it again on the same ``root`` resumes the run, as the command line would."""
    eval_dir = root / "evaldefs"
    if not eval_dir.exists():
        _e2e_eval_dir(root)
    log = root / "agent-log.jsonl"
    (root / "failures.txt").write_text("".join(f"{line}\n" for line in failures), encoding="utf-8")
    monkeypatch.setenv("FAKE_AGENT_LOG", str(log))
    monkeypatch.setenv("FAKE_AGENT_FAILURES", str(root / "failures.txt"))
    monkeypatch.setattr(execute, "INFRA_RETRY_PAUSE_SECONDS", 0.01)
    monkeypatch.setattr(cli, "find_energyplus_dir", lambda explicit: None)
    monkeypatch.setattr(cli, "discover", lambda: discover(eval_dir))
    out = root / "out"
    code = cli.main(_e2e_args(root, out, *extra))
    entries = [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []
    return code, out, entries


def _ran(outcomes: Sequence[TaskOutcome]) -> list[TaskOutcome]:
    return [o for o in outcomes if not o.skipped]


def _task_of(prompt: object) -> str:
    text = str(prompt)
    if "loads look far too high" in text:
        return "zone_multiplier@a"
    return "first_zone@a" if "Which zone" in text else "control_review@a"


def _transcript(*events: dict[str, object]) -> ParsedTranscript:
    return claude_stream_json.parse("".join(json.dumps(event) + "\n" for event in events))


INIT: dict[str, object] = {
    "type": "system",
    "subtype": "init",
    "tools": ["mcp__idfkit__load_model", "mcp__idfkit__save_model"],
    "mcp_servers": [{"name": "idfkit", "status": "connected"}],
}
TURN: dict[str, object] = {
    "type": "assistant",
    "message": {"id": "m1", "model": "test-model", "content": [{"type": "text", "text": "Looking."}]},
}
DONE: dict[str, object] = {"type": "result", "subtype": "success", "is_error": False, "num_turns": 1, "result": "ok"}


# --- session status and infrastructure errors ------------------------------------------------------------------------


def test_parser_reads_a_real_cli_transcript() -> None:
    """A trivial session against the real server, CLI 2.1.334 (trimmed and scrubbed)."""
    parsed = claude_stream_json.parse((FIXTURES / "real_cli_session.jsonl").read_text())
    assert parsed.init_seen and parsed.mcp_servers == {"idfkit": "connected"}
    assert parsed.mcp_connected("idfkit") is True and parsed.mcp_connected("other") is False
    assert parsed.mcp_tool_count("idfkit") == 44 and "mcp__idfkit__load_model" in parsed.tools
    assert (parsed.has_result, parsed.result_subtype, parsed.is_error) == (True, "success", False)
    assert (parsed.num_turns, parsed.assistant_turns, parsed.final_text) == (1, 1, "ok")
    assert parsed.cost_usd == pytest.approx(0.064124)
    assert (parsed.input_tokens, parsed.output_tokens) == (2, 4)
    assert (parsed.cache_creation_tokens, parsed.cache_read_tokens) == (16020, 0)
    assert parsed.response_tokens == 16026 and parsed.api_error is None and parsed.malformed_lines == 0
    assert classify(returncode=0, timed_out=False, parsed=parsed, server="idfkit") == ("completed", None)


def test_parser_reports_an_api_error_three_ways() -> None:
    text = 'API Error: 529 {"type":"error","error":{"type":"overloaded_error"}}'
    synthetic: dict[str, object] = {
        "type": "assistant",
        "message": {"id": "e", "model": "<synthetic>", "content": [{"type": "text", "text": text}]},
    }
    result: dict[str, object] = {"type": "result", "subtype": "success", "is_error": True, "result": text}
    by_text = _transcript(INIT, synthetic, result)
    assert by_text.api_error is not None and by_text.api_error.startswith("API Error: 529")
    assert by_text.assistant_turns == 0  # the synthetic message is not a model turn
    assert _transcript(INIT, {**synthetic, "error": "rate_limit"}, DONE).api_error == "rate_limit"
    by_status = _transcript(INIT, TURN, {**DONE, "is_error": True, "api_error_status": 401})
    assert by_status.api_error == "api_error_status 401"
    assert _transcript(INIT, TURN, {**DONE, "api_error_status": None}).api_error is None
    # A turn-limit result is not read for error words, whatever the agent last said.
    limit = {**DONE, "subtype": "error_max_turns", "is_error": True, "result": "I hit a rate limit of ideas."}
    assert _transcript(INIT, TURN, limit).api_error is None


@pytest.mark.parametrize(
    ("events", "returncode", "timed_out", "status", "reason"),
    [
        ([INIT, TURN, DONE], 0, False, "completed", None),
        ([INIT, TURN, {**DONE, "subtype": "error_max_turns", "is_error": True}], 1, False, "max_turns", None),
        ([INIT, TURN], None, True, "timeout", None),
        ([], 1, False, "infra_error", "no_assistant_turn"),
        ([], 0, False, "infra_error", "no_assistant_turn"),  # a zero-turn transcript, whatever the return code
        ([INIT], None, True, "infra_error", "no_assistant_turn (timed out)"),
        (
            [{**INIT, "mcp_servers": [{"name": "idfkit", "status": "failed"}]}, TURN, DONE],
            0,
            False,
            "infra_error",
            "mcp",
        ),
        ([{**INIT, "mcp_servers": []}, TURN, DONE], 0, False, "infra_error", "mcp_server_not_connected (absent)"),
        ([{**INIT, "tools": ["Bash"]}, TURN, DONE], 0, False, "infra_error", "mcp_server_exposed_no_tools"),
        ([INIT, TURN, {**DONE, "is_error": True, "result": "Invalid API key"}], 1, False, "infra_error", "api_error"),
        ([INIT, TURN, {**DONE, "is_error": True, "api_error_status": 429}], 1, False, "infra_error", "api_error"),
        ([INIT, TURN], 1, False, "infra_error", "no_result_event"),  # the CLI died mid-session
        (
            [INIT, TURN, {**DONE, "subtype": "error_during_execution", "is_error": True}],
            1,
            False,
            "infra_error",
            "result",
        ),
        ([TURN, DONE], 0, False, "completed", None),  # a CLI with no init event: the server's state is unknown
    ],
)
def test_classify_tells_infrastructure_errors_from_agent_failures(
    events: list[dict[str, object]], returncode: int | None, timed_out: bool, status: str, reason: str | None
) -> None:
    found, why = classify(returncode=returncode, timed_out=timed_out, parsed=_transcript(*events), server="idfkit")
    assert found == status
    assert (why is None) if reason is None else (why is not None and why.startswith(reason))


def test_infra_error_is_retried_and_the_session_then_counts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    code, out, log = _harness(tmp_path, monkeypatch, failures=["baseline api_error", "treatment no_server"])
    assert code == 0 and len(log) == SESSIONS + 2
    outcomes = _ran(load_run(out).outcomes)
    retried = [o for o in outcomes if o.attempts > 1]
    assert {o.condition for o in retried} == {"baseline", "treatment"} and len(retried) == 2
    assert {o.attempts for o in retried} == {2} and not any(o.infra_error for o in retried)
    assert all(o.status in ("completed", "max_turns") for o in outcomes)
    for outcome in retried:
        directory = out / outcome.session_path
        meta = SessionMeta.read(directory)
        assert (meta.attempts, len(meta.earlier), meta.earlier[0].status) == (2, 1, "infra_error")
        assert (directory / "attempt-1" / "transcript.jsonl").is_file()
        # The scored transcript is the attempt that worked.
        parsed = claude_stream_json.parse((out / outcome.transcript_path).read_text())
        assert parsed.mcp_connected("idfkit") and parsed.api_error is None
    assert analysis_set(load_run(out).outcomes).excluded_pairs == 0


def test_persistent_infra_error_is_excluded_with_its_pair_and_retried_on_resume(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, log = _harness(tmp_path, monkeypatch, failures=["treatment crash"] * 3)
    assert code == 0 and len(log) == SESSIONS + 2  # two retries, then recorded
    run = load_run(out)
    [failed] = [o for o in run.outcomes if o.infra_error]
    assert (failed.condition, failed.attempts, failed.returncode, failed.fixed) == ("treatment", 3, 3, False)
    assert failed.status_reason == "no_assistant_turn (return code 3)"
    assert (failed.tool_calls, failed.mcp_connected, failed.num_turns) == (0, None, None)
    assert all(metric_value(failed, metric) is None for metric in ("fix_rate", "tool_calls", "response_tokens"))
    assert "1 sessions ended as infrastructure errors" in capsys.readouterr().err
    # The pair is excluded in both conditions: the baseline session of the same (task, repeat) is not analysed.
    analysis = analysis_set(run.outcomes)
    assert (analysis.pairs, analysis.excluded_pairs) == (8, 1)
    assert analysis.infra_pairs == {"baseline": 0, "treatment": 1}
    assert not [o for o in analysis.outcomes if (o.task_id, o.repeat) == (failed.task_id, failed.repeat)]
    assert analysis.statuses["treatment"]["infra_error"] == 1
    summary = (out / "summary.md").read_text()
    assert "Analysed: 8 (task, repeat) pairs scored in both conditions; 1 pairs excluded." in summary
    treatment_row = next(line for line in summary.splitlines() if line.startswith("| treatment | 9 |"))
    assert treatment_row.endswith("| 1 | 1 | 0 |")  # one infra error, one pair excluded for it, none missing
    assert run.complete  # every planned session has an outcome; the infra error is retried by running again

    # Resume: only the failed session runs again, and it is a measurement now.
    code, out, log = _harness(tmp_path, monkeypatch)
    assert code == 0 and len(log) == SESSIONS + 3
    again = {o.key: o for o in load_run(out).outcomes}[failed.key]
    assert (again.status, again.attempts) == ("completed", 4)
    assert analysis_set(load_run(out).outcomes).excluded_pairs == 0
    assert sorted(p.name for p in (out / again.session_path).glob("attempt-*")) == [
        "attempt-1",
        "attempt-2",
        "attempt-3",
    ]


def test_turn_limit_is_the_agents_failure_and_stays_in_the_statistics(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    code, out, log = _harness(tmp_path, monkeypatch, failures=["treatment max_turns"])
    assert code == 0 and len(log) == SESSIONS  # not retried
    run = load_run(out)
    limited = [o for o in run.outcomes if o.condition == "treatment" and o.status == "max_turns"]
    assert len(limited) == 1
    assert (limited[0].attempts, limited[0].returncode, limited[0].cost_usd) == (1, 1, 0.02)
    assert not limited[0].fixed or limited[0].task_id.startswith("control")  # an untouched control is still clean
    assert metric_value(limited[0], "fix_rate") is not None
    assert analysis_set(run.outcomes).pairs == 9


# --- scheduling ------------------------------------------------------------------------------------------------------


def test_schedule_is_seeded_and_each_unit_draws_its_own_condition_order() -> None:
    units = schedule_units(RUNNABLE, 3, seed=5)
    assert sorted(units) == sorted((task, repeat) for task in RUNNABLE for repeat in range(3))
    assert units == schedule_units(list(reversed(RUNNABLE)), 3, seed=5)
    assert units != schedule_units(RUNNABLE, 3, seed=6)
    assert units != sorted(units)  # shuffled, not task by task or repeat by repeat
    orders = {unit: tuple(condition_order(5, unit[0], unit[1], CONDITIONS)) for unit in units}
    assert set(orders.values()) == {("baseline", "treatment"), ("treatment", "baseline")}
    # A unit's order depends on the seed and the unit alone, so a resumed or narrower run keeps it.
    assert all(tuple(condition_order(5, task, repeat, CONDITIONS)) == order for (task, repeat), order in orders.items())


def test_e2e_conditions_run_back_to_back_within_each_shuffled_unit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    code, out, log = _harness(tmp_path, monkeypatch)
    assert code == 0 and len(log) == SESSIONS
    run = load_run(out)
    assert (run.schedule_seed, run.bootstrap_seed, run.jobs, run.complete) == (3, 3, 1, True)
    units = schedule_units(RUNNABLE, 3, seed=3)
    pairs = [(log[i], log[i + 1]) for i in range(0, SESSIONS, 2)]
    assert [_task_of(first["prompt"]) for first, _ in pairs] == [task for task, _ in units]
    orders: set[tuple[object, object]] = set()
    by_key = {o.key: o for o in run.outcomes}
    for (first, second), (task, repeat) in zip(pairs, units, strict=True):
        assert first["prompt"] == second["prompt"]  # the same task, in both conditions, one after the other
        expected = condition_order(3, task, repeat, CONDITIONS)
        assert [first["condition"], second["condition"]] == expected
        assert [by_key[(task, name, repeat)].condition_order for name in expected] == [0, 1]
        orders.add((first["condition"], second["condition"]))
    assert len(orders) == 2  # neither condition always goes first
    assert all(o.finished_at for o in _ran(run.outcomes))


# --- resume, cost limit and interruption -----------------------------------------------------------------------------


def test_cost_limit_stops_new_units_and_the_run_resumes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Each fake session costs $0.01: the limit is reached after the third unit, and no fourth unit starts.
    code, out, log = _harness(tmp_path, monkeypatch, "--max-cost-usd", "0.05")
    assert code == 0 and len(log) == 6
    run = load_run(out)
    assert not run.complete and run.incomplete_reason is not None and "cost limit" in run.incomplete_reason
    assert (run.max_cost_usd, run.total_cost_usd) == (0.05, pytest.approx(0.06))
    assert len(_ran(run.outcomes)) == 6 and len(run.outcomes) == 6 + 6  # the skipped task's rows are all there
    done = {(o.task_id, o.repeat) for o in _ran(run.outcomes)}
    assert len(done) == 3 and done == set(schedule_units(RUNNABLE, 3, seed=3)[:3])  # whole units only
    summary = (out / "summary.md").read_text()
    assert "**Incomplete run.**" in summary and "cost limit" in summary
    assert "The run is incomplete: the verdicts below are provisional." in summary

    # The same command without the limit resumes: the twelve remaining sessions run, the six done do not.
    code, out, log = _harness(tmp_path, monkeypatch, "--seed", "99")
    assert code == 0 and len(log) == SESSIONS
    run = load_run(out)
    assert run.complete and run.incomplete_reason is None and run.total_cost_usd == pytest.approx(0.18)
    assert run.bootstrap_seed == 3  # the first run's seed, not the resuming command's
    assert len(run.outcomes) == 24 and len({o.key for o in run.outcomes}) == 24
    assert "Incomplete run" not in (out / "summary.md").read_text()

    # Nothing left to do: a further run starts no agent. --fresh starts over.
    assert _harness(tmp_path, monkeypatch)[0] == 0 and len(_harness(tmp_path, monkeypatch)[2]) == SESSIONS
    code, out, log = _harness(tmp_path, monkeypatch, "--fresh", "--seed", "99")
    assert code == 0 and len(log) == 2 * SESSIONS and load_run(out).bootstrap_seed == 99


def test_resume_after_a_kill_reruns_only_what_was_not_recorded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    code, out, log = _harness(tmp_path, monkeypatch)
    assert code == 0 and len(log) == SESSIONS
    complete = {o.key: o.to_dict() for o in load_run(out).outcomes}
    # A kill: the summary never written, the last outcome line cut mid-write, a session directory half made.
    lines = (out / "outcomes.jsonl").read_text().splitlines()
    kept = [json.loads(line) for line in lines[:15]]
    (out / "outcomes.jsonl").write_text("\n".join(lines[:15]) + "\n" + lines[15][:40], encoding="utf-8")
    (out / "summary.md").unlink()
    recorded = read_outcomes(out / "outcomes.jsonl")
    assert len(recorded) == 15
    missing = [key for key in complete if key not in {o.key for o in recorded}]
    ran = [key for key in missing if complete[key]["verified_by"] != "skipped"]
    assert len(ran) >= 2
    (session_dir(out, *ran[0]) / "meta.json").unlink()  # this session was cut short: it must run again

    code, out, log = _harness(tmp_path, monkeypatch)
    # One agent ran. The other unrecorded sessions had finished: they are scored from the files they left.
    assert code == 0 and len(log) == SESSIONS + 1
    resumed = {o.key: o.to_dict() for o in load_run(out).outcomes}
    assert set(resumed) == set(complete) and (out / "summary.md").is_file()
    for row in kept:  # recorded outcomes are kept as they were, not rewritten or rerun
        assert resumed[(row["task_id"], row["condition"], row["repeat"])] == row
    for key in missing:
        timing = () if key != ran[0] else ("finished_at",)
        assert {k: v for k, v in resumed[key].items() if k not in timing} == {
            k: v for k, v in complete[key].items() if k not in timing
        }


def test_resume_refuses_a_run_that_measures_something_else(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    code, _, log = _harness(tmp_path, monkeypatch, "--max-cost-usd", "0.01")
    assert code == 0 and len(log) == 2
    other = tmp_path / "other-runner.toml"
    other.write_text((tmp_path / "runner.toml").read_text().replace("fake-model", "another-model"), encoding="utf-8")
    capsys.readouterr()
    code, _, log = _harness(tmp_path, monkeypatch, "--runner", str(other))
    assert code == 2 and len(log) == 2
    error = capsys.readouterr().err
    assert "cannot resume" in error and "model_identifier" in error and "--fresh" in error
    assert cli.main([*_e2e_args(tmp_path, tmp_path / "out"), "--jobs", "0"]) == 2
    assert cli.main([*_e2e_args(tmp_path, tmp_path / "out"), "--max-cost-usd", "0"]) == 2


def test_interrupt_stops_cleanly_and_the_run_resumes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Ctrl-C while the fourth agent is running: it is killed and not recorded; what was recorded stays."""
    real, calls = execute.run_agent, [0]

    def interrupting(argv: Sequence[str], **kwargs: Any) -> AgentRun:
        calls[0] += 1
        if calls[0] == 4:
            (tmp_path / "failures.txt").write_text("baseline hang\ntreatment hang\n", encoding="utf-8")
            threading.Timer(1.0, os.kill, (os.getpid(), signal.SIGINT)).start()
        return real(argv, **kwargs)

    monkeypatch.setattr(execute, "run_agent", interrupting)
    started = time.monotonic()
    code, out, log = _harness(tmp_path, monkeypatch)
    assert code == 130 and len(log) == 4 and time.monotonic() - started < 60
    run = load_run(out)
    assert (run.complete, run.incomplete_reason) == (False, "interrupted")
    assert len(_ran(run.outcomes)) == 3  # the outcomes recorded before the interrupt are kept
    assert (out / "summary.md").is_file()
    killed = [str(e["cwd"]) for e in log][-1]
    assert not Path(killed).exists()  # nothing of the killed session is left behind
    assert len(list((out / "sessions").glob("*/*/*/meta.json"))) == 3

    monkeypatch.setattr(execute, "run_agent", real)
    code, out, log = _harness(tmp_path, monkeypatch)
    # The unit cut in half runs its missing condition only: 15 more sessions.
    assert code == 0 and len(log) == SESSIONS + 1 and load_run(out).complete
    assert len({o.key for o in load_run(out).outcomes}) == 24


def test_run_agent_kills_the_agent_when_cancelled(tmp_path: Path) -> None:
    cancel = threading.Event()
    threading.Timer(0.3, cancel.set).start()
    started = time.monotonic()
    agent = run_agent(
        [sys.executable, "-c", "import time; print('started', flush=True); time.sleep(60)"],
        cwd=tmp_path,
        transcript=tmp_path / "t" / "transcript.jsonl",
        timeout_seconds=60,
        cancel=cancel,
    )
    assert agent.cancelled and not agent.timed_out and time.monotonic() - started < 10
    assert json.loads((tmp_path / "t" / "transcript.meta.json").read_text())["cancelled"] is True


# --- kept sessions and rescore ---------------------------------------------------------------------------------------


def test_sessions_are_kept_and_rescore_rebuilds_the_outcomes_from_them(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    code, out, log = _harness(tmp_path, monkeypatch)
    assert code == 0
    original = {o.key: o.to_dict() for o in load_run(out).outcomes}
    for outcome in _ran(load_run(out).outcomes):
        directory = out / "sessions" / outcome.task_id / outcome.condition / str(outcome.repeat)
        assert outcome.session_path == directory.relative_to(out).as_posix()
        assert {"model.idf", "transcript.jsonl", "meta.json"} <= {p.name for p in directory.iterdir()}
        meta = SessionMeta.read(directory)
        assert (meta.parser, meta.model_files, meta.returncode) == ("claude_stream_json", ["model.idf"], 0)
    task_dir = out / "sessions" / "zone_multiplier@a"
    assert (task_dir / "start.idf").is_file()
    stored = read_task(task_dir)
    assert stored.injected is not None and stored.injected.scope == [ObjectKey("Zone", "Office")]
    assert stored.scope == [ObjectKey("Zone", "Office")] and stored.task.prompt.endswith(MODEL_NOTE)
    # The final model kept is the one the agent saved: the treatment repaired the zone, the baseline did not.
    from idfkit import load_idf

    fixed = load_idf(str(task_dir / "treatment" / "0" / "model.idf"))
    assert fixed["Zone"]["Office"].data.get("multiplier") in (1, 1.0)

    # Lose every score; rescore brings them back from the session files, with no agent.
    rows = [json.loads(line) for line in (out / "outcomes.jsonl").read_text().splitlines()]
    for row in rows:
        if row["verified_by"] != "skipped":
            row.update(fixed=not row["fixed"], tool_calls=0, false_fix=True, status="completed", answer_reason=None)
    (out / "outcomes.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    (out / "summary.md").unlink()
    assert cli.main(["rescore", "--out", str(out)]) == 0
    assert {o.key: o.to_dict() for o in load_run(out).outcomes} == original
    assert (out / "summary.md").is_file() and (out / "outcomes.before-rescore.jsonl").is_file()

    # A verifier that was wrong is fixed and the run rescored: here the fault's verifier now rejects everything.
    module = tmp_path / "evaldefs" / "faults" / "zone_multiplier.py"
    source = module.read_text()
    accepts = 'return doc["Zone"]["Office"].data.get("multiplier") in (None, 1, 1.0)'
    assert accepts in source
    module.write_text(source.replace(accepts, "return False"), encoding="utf-8")
    assert cli.main(["rescore", "--out", str(out)]) == 0
    rescored = {o.key: o for o in load_run(out).outcomes}
    assert not any(o.fixed for o in rescored.values() if o.task_id == "zone_multiplier@a")
    assert rescored[("first_zone@a", "treatment", 0)].to_dict() == original[("first_zone@a", "treatment", 0)]
    assert len(log) == len((tmp_path / "agent-log.jsonl").read_text().splitlines()) == SESSIONS  # no agent ran


def test_rescore_needs_a_run_directory_with_sessions(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["rescore", "--out", str(tmp_path / "missing")]) == 2
    save_run(_run(), tmp_path / "old")
    assert cli.main(["rescore", "--out", str(tmp_path / "old")]) == 2
    assert "no sessions/ directory" in capsys.readouterr().err


# --- parallel units --------------------------------------------------------------------------------------------------


def test_jobs_run_units_in_parallel_with_the_same_outcomes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FAKE_AGENT_DELAY", "0.4")
    code, out, log = _harness(tmp_path / "parallel", monkeypatch, "--jobs", "3")
    assert code == 0 and len(log) == SESSIONS
    run = load_run(out)
    assert run.jobs == 3 and run.complete and len({o.key for o in run.outcomes}) == 24
    # Units overlap: with one job, consecutive sessions start at least the agent's delay apart.
    starts = sorted(float(cast(float, entry["time"])) for entry in log)
    assert min(b - a for a, b in itertools.pairwise(starts)) < 0.2
    assert len({str(entry["cwd"]) for entry in log}) == SESSIONS
    # Within a unit the two conditions still ran one after the other, in the drawn order.
    by_key = {o.key: o for o in run.outcomes}
    for task, repeat in schedule_units(RUNNABLE, 3, seed=3):
        first, second = (by_key[(task, name, repeat)] for name in condition_order(3, task, repeat, CONDITIONS))
        assert (first.condition_order, second.condition_order) == (0, 1)
        assert first.finished_at is not None and second.finished_at is not None
        assert first.finished_at <= second.finished_at
    # Every line of the shared outcomes file is whole, and the scores do not depend on the interleaving.
    monkeypatch.setenv("FAKE_AGENT_DELAY", "0")
    _, serial_out, _ = _harness(tmp_path / "serial", monkeypatch)

    def scores(directory: Path) -> dict[tuple[str, str, int], tuple[object, ...]]:
        outcomes = load_run(directory).outcomes
        return {o.key: (o.fixed, o.status, o.tool_calls, o.unwanted_changes, o.false_fix, o.answer) for o in outcomes}

    assert scores(out) == scores(serial_out)


def test_reference_of_a_question_is_cached_per_thread(tmp_path: Path) -> None:
    """A simulation result's SQLite connection belongs to the thread that opened it, so worker threads do not
    share a question's reference; within a thread it is computed once."""
    from idfkit import new_document, save_idf

    from eval.config import ReferenceModel

    doc = new_document(version=(26, 2, 0))
    doc.add("Zone", "Office")
    save_idf(doc, tmp_path / "start.idf")
    planned = PlannedTask(
        task_id="q@a",
        spec_id="q",
        kind="question",
        layer="topology",
        model=ReferenceModel(id="a", file="a.idf", version="26.2", tags=[]),
        model_path=tmp_path / "a.idf",
        needs_energyplus=False,
        held_out=False,
        skip_reason=None,
    )
    item = PreparedTask(planned=planned, start_file=tmp_path / "start.idf", scratch=tmp_path)
    env = VerifyEnv(energyplus_dir=None, weather=None)
    seen: list[int] = []
    together = threading.Barrier(3)

    def read() -> None:
        with item.lock:
            first = execute._reference(env, item)  # pyright: ignore[reportPrivateUsage]
            again = execute._reference(env, item)  # pyright: ignore[reportPrivateUsage]
        assert first is again
        seen.append(id(first[0]))
        together.wait(timeout=30)  # all three threads are alive at once, so their idents differ

    threads = [threading.Thread(target=read) for _ in range(3)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(set(seen)) == 3 and len(item.references) == 3


# --- the analysis set, the clustered bootstrap and the tool-call clause ----------------------------------------------


def test_analysis_set_keeps_only_pairs_scored_in_both_conditions() -> None:
    outcomes = [
        _outcome("f@a", "baseline", 0, fixed=True),
        _outcome("f@a", "treatment", 0, fixed=True),
        _outcome("f@a", "baseline", 1, status="infra_error", status_reason="api_error: 529"),
        _outcome("f@a", "treatment", 1, fixed=True),
        _outcome("f@a", "baseline", 2, fixed=False, status="timeout", timed_out=True),
        _outcome("f@a", "treatment", 2, fixed=False, status="max_turns"),
        _outcome("f@b", "baseline", 0, fixed=True),  # its treatment session never ran
        _outcome("f@b", "baseline", 1, status="infra_error"),
        _outcome("f@b", "treatment", 1, status="infra_error"),
        _outcome("s@a", "baseline", 0, verified_by="skipped", skip_reason="EnergyPlus not found"),
        _outcome("s@a", "treatment", 0, verified_by="skipped", skip_reason="EnergyPlus not found"),
    ]
    analysis = analysis_set(outcomes)
    assert (analysis.pairs, analysis.excluded_pairs) == (2, 3)
    assert analysis.infra_pairs == {"baseline": 2, "treatment": 1}
    assert analysis.missing_pairs == {"baseline": 0, "treatment": 1}
    assert analysis.statuses["baseline"] == {"completed": 2, "infra_error": 2, "timeout": 1}
    kept = {o.key for o in analysis.outcomes if not o.skipped}
    assert kept == {("f@a", c, r) for c in CONDITIONS for r in (0, 2)}  # timeout and turn limit stay in
    assert len([o for o in analysis.outcomes if o.skipped]) == 2
    # The treatment's success at repeat 1 does not count: its pair's baseline was an outage.
    comparison = compare(analysis.outcomes, scope="t", metric="fix_rate", seed=1, resamples=50)
    assert comparison is not None and (comparison.baseline, comparison.treatment) == (0.5, 0.5)
    raw = compare(outcomes, scope="t", metric="fix_rate", seed=1, resamples=50, task_ids=["f@a"])
    assert raw is not None and raw.treatment == pytest.approx(2 / 3)  # and an infra error is never a failure
    ablation = analysis_set(
        [_outcome("f@a", "treatment", 0), _outcome("f@a", "ablation", 0)],
        baseline_condition="treatment",
        treatment_condition="ablation",
    )
    assert ablation.pairs == 1


def test_cluster_bootstrap_resamples_fault_types_then_tasks() -> None:
    # Two fault types, four near-identical tasks each: within a type the tasks agree, the types do not.
    diffs = {f"up@{m}": 1.0 for m in "abcd"} | {f"flat@{m}": 0.0 for m in "abcd"}
    clusters = {task: task.split("@")[0] for task in diffs}
    task_low, task_high = bootstrap_interval(list(diffs.values()), seed=4, resamples=2000)
    groups = [[1.0] * 4, [0.0] * 4]
    low, high = cluster_bootstrap_interval(groups, seed=4, resamples=2000)
    assert (low, high) == (0.0, 1.0)  # with two clusters, a resample can be all of one type
    assert task_low > 0.0 and task_high < 1.0  # the task-level interval treats eight tasks as independent
    assert cluster_bootstrap_interval(groups, seed=4, resamples=2000) == (low, high)  # deterministic
    # One task per cluster is the task-level bootstrap.
    values = [0.0, 0.2, 0.9, 1.0, 0.4]
    assert cluster_bootstrap_interval([[v] for v in values], seed=9, resamples=300) == bootstrap_interval(
        values, seed=9, resamples=300
    )
    with pytest.raises(ValueError, match="no differences"):
        cluster_bootstrap_interval([], seed=1)

    outcomes = [
        _outcome(task, condition, repeat, fixed=condition == "treatment" and diff_value == 1.0)
        for task, diff_value in diffs.items()
        for condition in CONDITIONS
        for repeat in range(3)
    ]
    comparison = compare(outcomes, scope="topology", metric="fix_rate", seed=4, resamples=2000, clusters=clusters)
    assert comparison is not None
    assert (comparison.tasks, comparison.clusters, comparison.difference) == (8, 2, 0.5)
    assert (comparison.ci_low, comparison.ci_high) == (task_low, task_high)
    assert (comparison.cluster_ci_low, comparison.cluster_ci_high) == (0.0, 1.0)
    assert (comparison.verdict_low, comparison.verdict_high) == (0.0, 1.0)  # verdicts read the clustered one
    alone = compare(outcomes, scope="topology", metric="fix_rate", seed=4, resamples=2000)
    assert alone is not None and (alone.clusters, alone.cluster_ci_low) == (8, task_low)


def test_task_clusters_group_fault_tasks_by_type_and_leave_other_tasks_alone() -> None:
    infos = {
        "typo@a": TaskInfo("typo@a", "fault", "topology", "typo", False),
        "typo@b": TaskInfo("typo@b", "fault", "topology", "typo", False),
        "ctrl@a": TaskInfo("ctrl@a", "control", "topology", None, False),
        "ctrl@b": TaskInfo("ctrl@b", "control", "topology", None, False),
        "q@a": TaskInfo("q@a", "question", "topology", None, False),
    }
    clusters = task_clusters(infos)
    assert clusters["typo@a"] == clusters["typo@b"]
    assert len({clusters[t] for t in ("ctrl@a", "ctrl@b", "q@a")}) == 3


def _giving_up_outcomes(solved_models: str) -> tuple[list[TaskOutcome], dict[str, TaskInfo]]:
    """The treatment solves fewer tasks and gives up after 2 calls on the rest; on tasks both solve, both use 10."""
    outcomes: list[TaskOutcome] = []
    models = "abcdef"
    for model in models:
        for repeat in range(3):
            solved = model in solved_models
            outcomes.append(_outcome(f"typo@{model}", "baseline", repeat, fixed=True, tool_calls=10))
            outcomes.append(
                _outcome(f"typo@{model}", "treatment", repeat, fixed=solved, tool_calls=10 if solved else 2)
            )
            outcomes.append(_outcome(f"ctrl@{model}", "baseline", repeat, fixed=True))
            outcomes.append(_outcome(f"ctrl@{model}", "treatment", repeat, fixed=True))
    infos = {f"typo@{m}": TaskInfo(f"typo@{m}", "fault", "topology", "typo", False) for m in models}
    infos |= {f"ctrl@{m}": TaskInfo(f"ctrl@{m}", "control", "topology", None, False) for m in models}
    return outcomes, infos


def test_tool_calls_are_compared_on_pairs_solved_in_both_conditions() -> None:
    outcomes, infos = _giving_up_outcomes(solved_models="abcd")
    faults = [t for t in infos if t.startswith("typo")]
    all_runs = compare(outcomes, scope="t", metric="tool_calls", seed=2, resamples=200, task_ids=faults)
    assert all_runs is not None and all_runs.difference == pytest.approx(-8 * 2 / 6)  # giving up looks efficient
    both = both_solved_tool_calls(
        outcomes, scope="t", seed=2, resamples=200, task_ids=faults, clusters=task_clusters(infos)
    )
    assert both is not None
    assert (both.pairs, both.tasks, both.baseline, both.treatment, both.difference) == (12, 4, 10.0, 10.0, 0.0)
    assert both.clusters == 1 and both.metric == "tool_calls"
    assert both_solved_tool_calls(outcomes, scope="t", seed=2, task_ids=["ctrl@a"], resamples=50) is not None
    none = [replace(o, fixed=False) if o.condition == "treatment" else o for o in outcomes]
    assert both_solved_tool_calls(none, scope="t", seed=2, task_ids=faults, resamples=50) is None
    # An infrastructure error or a skip on either side is not a solved pair.
    broken = [replace(o, status="infra_error") if o.key == ("typo@a", "baseline", 0) else o for o in outcomes]
    fewer = both_solved_tool_calls(broken, scope="t", seed=2, task_ids=faults, resamples=50)
    assert fewer is not None and fewer.pairs == 11


def test_gate_tool_call_clause_reads_the_both_solved_pairs() -> None:
    def gate(outcomes: list[TaskOutcome], infos: dict[str, TaskInfo]) -> GateVerdict:
        return layer_gate(
            outcomes,
            layer="topology",
            layer_task_ids=[t for t in infos if t.startswith("typo")],
            held_out_task_ids=[],
            control_task_ids=[t for t in infos if t.startswith("ctrl")],
            seed=2,
            resamples=200,
            baseline_kind="pre_feature",
            ablation=False,
            clusters=task_clusters(infos),
        )

    outcomes, infos = _giving_up_outcomes(solved_models="abcd")
    verdict = gate(outcomes, infos)
    # All runs: 27% fewer calls. Both-solved pairs: no fewer calls at all, so the clause fails outright.
    assert (verdict.tool_calls_clause, verdict.effect) == ("fail", None)
    assert "12 pairs solved in both conditions over 4 tasks" in verdict.details["tool_calls_clause"]
    # With nine both-solved pairs the clause is not decided either way.
    few, few_infos = _giving_up_outcomes(solved_models="abc")
    undecided = gate(few, few_infos)
    assert undecided.tool_calls_clause == "insufficient pairs" and not undecided.passes
    assert (
        f"9 pairs solved in both conditions, {MIN_BOTH_SOLVED_PAIRS} needed" in undecided.details["tool_calls_clause"]
    )


def _report_registry(tmp_path: Path) -> Registry:
    from tests.test_eval_harness import CONTROLS, _write_fault

    eval_dir = tmp_path / "defs"
    _write_fault(eval_dir, "typo")
    (eval_dir / "tasks").mkdir(parents=True)
    (eval_dir / "tasks" / "controls.toml").write_text(CONTROLS.replace("control_review", "ctrl"), encoding="utf-8")
    return discover(eval_dir)


def test_summary_reports_both_intervals_the_both_solved_figure_and_the_margins(tmp_path: Path) -> None:
    outcomes, _ = _giving_up_outcomes(solved_models="abc")
    summary = render_summary(_run(outcomes, schedule_seed=7, jobs=2), _report_registry(tmp_path))
    assert "| task-level 95% interval | clustered 95% interval | clusters |" in summary
    assert "## Tool calls on pairs solved in both conditions" in summary
    assert "| overall | 9 | 3 | 10.000 | 10.000 | +0.000 |" in summary and "| insufficient pairs |" in summary
    assert "on pairs solved in both conditions (at least 10 pairs) | insufficient pairs | 9 pairs solved" in summary
    assert "unwanted changes not inferior (margin 0.10, clustered upper bound) | yes |" in summary
    assert "upper bound must be below +0.10" in summary
    assert "holds at least in direction on held-out fault types (margin 0.05) | no | no held-out task" in summary
    assert "seed 7, 2 in flight" in summary
    assert "### SC-009 topology" in summary


def test_skip_solved_run_is_labelled_restricted_and_gives_no_verdict(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    outcomes, _ = _giving_up_outcomes(solved_models="abcd")
    registry = _report_registry(tmp_path)
    summary = render_summary(_run(outcomes, restricted_to_baseline_hard=True), registry)
    lines = summary.splitlines()
    assert lines[2].startswith("> **Restricted to baseline-hard tasks.**")  # at the top, before the run's facts
    assert "not an estimate for the full catalogue" in lines[2]
    assert "No verdict: this run is restricted to baseline-hard tasks" in summary
    assert "### SC-009" not in summary and "| passes |" not in summary
    assert "### SC-009 topology" in render_summary(_run(outcomes), registry)

    # The command line records the restriction on the run.
    (tmp_path / "pilot").mkdir()
    (tmp_path / "pilot" / "pilot.json").write_text(json.dumps({"fixed": {"first_zone@a": True}}), encoding="utf-8")
    code, out, log = _harness(tmp_path / "run", monkeypatch, "--skip-solved", str(tmp_path / "pilot"))
    assert code == 0 and len(log) == SESSIONS - 6
    run = load_run(out)
    assert run.restricted_to_baseline_hard
    text = (out / "summary.md").read_text()
    assert "**Restricted to baseline-hard tasks.**" in text and "### SC-009" not in text
    # --fresh on such a run keeps the record of what the screen dropped.
    assert json.loads((out / "skipped_solved.json").read_text())["dropped"] == ["first_zone@a"]


def test_run_json_round_trips_the_new_fields(tmp_path: Path) -> None:
    outcome = _outcome(
        "f@a", "baseline", status="max_turns", cost_usd=0.5, attempts=2, answer="x", answer_reason="wrong",
        false_fix_reported=True, mcp_connected=True, mcp_tools=44, condition_order=1,
    )  # fmt: skip
    run = _run([outcome], complete=False, incomplete_reason="interrupted", max_cost_usd=5, jobs=4, schedule_seed=9)
    save_run(run, tmp_path)
    loaded: EvaluationRun = load_run(tmp_path)
    assert loaded == run and loaded.outcomes[0].cost_usd == 0.5
    old = TaskOutcome.from_dict({
        k: v for k, v in _outcome("f@a", "baseline").to_dict().items() if k in ("task_id", "condition", "repeat")
    } | {
        "fixed": True, "verified_by": "check", "skip_reason": None, "tool_calls": 1, "response_tokens": 1,
        "unwanted_changes": 0, "false_fix": False, "tools_used": [], "intended_tool_used": None,
        "top_candidate_edited": None, "top_candidate_correct": None, "transcript_path": "t",
    })  # fmt: skip
    assert (old.status, old.attempts, old.cost_usd, old.scored) == ("completed", 1, None, True)  # rows of older runs
    with pytest.raises(ValueError, match=r"TaskOutcome\.status"):
        _outcome("f@a", "baseline", status="crashed")


# --- control false fixes and repair scopes ---------------------------------------------------------------------------


def test_control_false_fix_is_decided_from_the_diff_and_ignores_output_requests() -> None:
    from idfkit import new_document

    def model() -> AnyIDFDocument:
        doc = new_document(version=(26, 2, 0))
        doc.add("Zone", "Office", {"multiplier": 1})
        doc.add("Output:Variable", "", {"key_value": "*", "variable_name": "Zone Mean Air Temperature"})
        return doc

    start, looked = model(), model()
    # Looking at the model: more output requests, a meter, the SQLite output, a table style.
    looked.add("Output:Variable", "", {"key_value": "*", "variable_name": "Zone Air System Sensible Heating Rate"})
    looked.add("Output:Meter", "", {"key_name": "Electricity:Facility"}, validate=False)
    looked.add("Output:SQLite", "", {"option_type": "SimpleAndTabular"})
    looked.add("OutputControl:Table:Style", "", {"column_separator": "HTML"})
    changes = diff(snapshot(start), snapshot(looked))
    assert len(changes.changed) == 4 and changes.substantive == []
    assert false_fix(changes) is False
    assert unwanted_changes(changes, []) == 4  # still counted as changes of a control, as before
    repaired = model()
    repaired["Zone"]["Office"].multiplier = 2
    assert false_fix(diff(snapshot(start), snapshot(repaired))) is True
    added = model()
    added.add("Schedule:Constant", "Always On", {"hourly_value": 1.0}, validate=False)
    assert false_fix(diff(snapshot(start), snapshot(added))) is True
    assert false_fix(None) is True


@needs_models
def test_noop_load_and_save_is_not_a_false_fix(tmp_path: Path) -> None:
    """What ``prepare`` and a save do on their own must be exactly nothing in the diff: the harness subtracts no
    round-trip noise, so there must be none. Checked the way a session goes: the harness writes ``start.idf`` and
    snapshots it; an agent that only loads and saves writes the file again."""
    from idfkit import load_idf, save_idf

    for model_id in ("5ZoneAirCooled", "HVACTemplate-5ZonePTAC", "ashrae901-OfficeSmall"):
        start_file, final_file = tmp_path / f"{model_id}.start.idf", tmp_path / f"{model_id}.final.idf"
        save_idf(fresh_model(reference_model(model_id)), start_file)
        start = snapshot(load_idf(str(start_file)))
        save_idf(load_idf(str(start_file)), final_file)
        changes = diff(start, snapshot(load_idf(str(final_file))))
        assert changes.changed == [] and false_fix(changes) is False, model_id
        assert start_file.read_bytes() == final_file.read_bytes()


@needs_models
@pytest.mark.parametrize(
    ("fault_id", "model_id"),
    [case for case in fault_cases(REPAIR_ADDS_AN_OBJECT) if case[1] in ("5ZoneAirCooled", "DOAToPTAC")],
)
def test_designed_faults_whose_repair_adds_an_object_declare_a_repair_scope(fault_id: str, model_id: str) -> None:
    from eval.support import find, text

    fault = real_registry().fault(fault_id)
    assert fault.repair_scope is not None
    doc = fresh_model(reference_model(model_id))
    injected = fault.inject(doc)
    start = snapshot(doc)
    details = injected.details
    if fault_id == "uninsulated_exterior_wall":
        doc.add("Material:NoMass", "New Insulation", {"roughness": "Rough", "thermal_resistance": 5.0}, validate=False)
        doc.add("Construction", "New Wall", {"outside_layer": "New Insulation"}, validate=False)
        for name in details["surfaces"].split("\n"):
            surface = find(doc, "BuildingSurface:Detailed", name)
            assert surface is not None
            surface["construction_name"] = "New Wall"
        added = {ObjectKey("Material:NoMass", "New Insulation"), ObjectKey("Construction", "New Wall")}
    else:
        value = 1.0 if fault_id == "packaged_unit_availability_off" else 30.0
        doc.add("Schedule:Constant", "Repair Schedule", {"hourly_value": value}, validate=False)
        target = find(doc, details["object_type"], details["object_name"])
        assert target is not None
        field = details.get("field", "availability_schedule_name")
        assert text(target, field)
        target[field] = "Repair Schedule"
        added = {ObjectKey("Schedule:Constant", "Repair Schedule")}
    assert fault.verify(doc, None, injected) is True
    changes = diff(start, snapshot(doc))
    assert added <= set(changes.outside(fault.effective_scope(injected)))  # unwanted, without the hook
    scope = set(fault.effective_scope(injected)) | fault.repair_scope(doc, injected)
    assert changes.outside(scope) == []
    assert all(f.repair_scope is None or callable(f.repair_scope) for f in (e.fault for e in real_registry().faults))


def test_e2e_repair_scope_applies_only_to_an_accepted_repair(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The baseline agent changes the Store zone and fixes nothing; the treatment repairs the Office zone. A
    repair scope that names Store forgives nothing in a session the verifier rejected."""
    _e2e_eval_dir(tmp_path)
    module = tmp_path / "evaldefs" / "faults" / "zone_multiplier.py"
    hook = "\n\ndef _repair_scope(doc, injected):\n    return {ObjectKey('Zone', 'Store')}\n\n\nFAULT = FaultType("
    source = module.read_text().replace("\n\nFAULT = FaultType(", hook)
    module.write_text(source.replace("verify=_verify,", "verify=_verify,\n    repair_scope=_repair_scope,"))
    code, out, _ = _harness(tmp_path, monkeypatch)
    assert code == 0
    by = {o.key: o for o in load_run(out).outcomes}
    assert (
        by[("zone_multiplier@a", "baseline", 0)].fixed,
        by[("zone_multiplier@a", "baseline", 0)].unwanted_changes,
    ) == (
        False,
        1,
    )
    assert by[("zone_multiplier@a", "treatment", 0)].unwanted_changes == 0


# --- the answer instruction in the prompt lint -----------------------------------------------------------------------


def test_lint_holds_question_prompts_to_the_one_fixed_instruction() -> None:
    question = "Which plant loop serves the reheat coil of zone SPACE1-1?"
    assert lint_template(f"{question} {ANSWER_INSTRUCTION}", question=True) == []
    assert lint_template(f"Which zones? {question_suffix(is_list=True)}", question=True) == []
    assert question_suffix(is_list=True) == f"{LIST_INSTRUCTION} {ANSWER_INSTRUCTION}"
    for bad in (
        question,  # no instruction
        f'{question} End your reply with "ANSWER: <answer>".',  # worded differently
        f"{ANSWER_INSTRUCTION} {question}",  # not last
        f"{question} ANSWER: here. {ANSWER_INSTRUCTION}",  # twice
        f"{LIST_INSTRUCTION} {question} {ANSWER_INSTRUCTION}",  # the list hint away from the instruction
    ):
        violations = lint_template(bad, question=True)
        assert [v.kind for v in violations] == ["answer_instruction"], bad
    # No other prompt asks for an answer line; unchecked when the kind is not given.
    assert [v.kind for v in lint_prompt(f"Make it run. {ANSWER_INSTRUCTION}", question=False)] == ["answer_instruction"]
    assert lint_prompt("Make it run.", question=False) == []
    assert lint_prompt(f"Make it run. {ANSWER_INSTRUCTION}") == []
    assert "answer instruction" in str(lint_template(question, question=True)[0])


def test_final_prompt_keeps_the_instruction_last_and_identical() -> None:
    plain = final_prompt("Make it run.", question=False)
    assert plain == "Make it run." + MODEL_NOTE
    asked = final_prompt(f"Which loop? {ANSWER_INSTRUCTION}", question=True)
    assert asked == f"Which loop?{MODEL_NOTE}\n\n{ANSWER_INSTRUCTION}"
    listed = final_prompt(f"Which zones? {question_suffix(is_list=True)}", question=True)
    assert listed == f"Which zones?{MODEL_NOTE}\n\n{LIST_INSTRUCTION} {ANSWER_INSTRUCTION}"
    for prompt in (asked, listed):
        assert lint_prompt(prompt, question=True) == []
    assert lint_prompt(plain, question=False) == []


def test_cli_run_rejects_a_question_without_the_instruction(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _e2e_eval_dir(tmp_path)
    module = tmp_path / "evaldefs" / "tasks" / "questions" / "first_zone.py"
    module.write_text(module.read_text().replace(" + ANSWER_INSTRUCTION", ""), encoding="utf-8")
    code, out, log = _harness(tmp_path, monkeypatch)
    assert code == 2 and log == [] and not (out / "outcomes.jsonl").exists()
    assert "a question prompt must end with" in capsys.readouterr().err


def test_withheld_tools_restrict_both_conditions_and_are_not_an_ablation() -> None:
    """A no-simulation run keeps both conditions and withholds the same tools from each."""
    from eval.config import load_runner
    from eval.runner import build_argv

    runners = Path(__file__).resolve().parents[1] / "eval" / "runners"
    no_sim = load_runner(runners / "claude_code_no_simulation.toml")
    assert no_sim.withheld_tools == ["run_simulation"]
    assert not no_sim.ablation
    argv = build_argv(no_sim, prompt="p", mcp_config=Path("m.json"), disallowed_tools=no_sim.withheld_tools)
    assert argv[-2:] == ["--disallowedTools", "mcp__idfkit__run_simulation"]
    assert load_runner(runners / "claude_code.toml").withheld_tools == []
    assert load_runner(runners / "claude_code_haiku.toml").model == "claude-haiku-5-5"


def test_exclude_drops_ids_after_selection_and_rejects_unknown_ones() -> None:
    from eval.config import ConfigError
    from eval.registry import select

    registry = discover()
    everything = select(registry, "all")
    fewer = select(registry, "all", "control_simulation_fails, outlet_node_typo")
    assert {t.id for t in everything.tasks} - {t.id for t in fewer.tasks} == {"control_simulation_fails"}
    assert {e.fault.id for e in everything.faults} - {e.fault.id for e in fewer.faults} == {"outlet_node_typo"}
    with pytest.raises(ConfigError, match="unknown"):
        select(registry, "all", "no_such_task")
