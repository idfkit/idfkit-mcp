"""A stand-in for an agent CLI, for the evaluation harness's end-to-end test (T063). No model, no network.

Invoked as ``fake_agent.py <prompt> <mcp_config> [flags...]`` in the task's working directory. It reads which
condition it serves from the MCP configuration (the server command's last argument, ``baseline`` or
``treatment``), acts on ``model.idf`` with idfkit as the canned transcript says, prints that transcript (Claude
Code stream-JSON) to standard output, and appends what it was given to the JSON-lines file ``$FAKE_AGENT_LOG``.

**Failures on demand.** ``$FAKE_AGENT_FAILURES`` names a text file of lines ``<condition> <mode>``. An invocation
serving that condition takes the first such line out of the file and fails that way instead of acting:

- ``api_error``: the model API is overloaded; the CLI reports it and exits 1 (an infrastructure error);
- ``crash``: the CLI dies at start-up with no output and exit 3 (an infrastructure error);
- ``no_server``: the MCP server failed to start, and the session went on without tools (an infrastructure error);
- ``max_turns``: the agent used all its turns without saving anything (the agent's failure);
- ``hang``: the agent never finishes (for the timeout and for cancellation).

With ``FAKE_AGENT_UNKNOWN=noop`` a prompt the agent has no canned transcript for (any task of the real catalogue)
gets a session that changes nothing and answers "unknown", instead of exit 1: enough to dry-run the harness from
the command line with a runner file whose command is this script.

``$FAKE_AGENT_DELAY`` is a number of seconds every invocation sleeps first, so that sessions overlap.
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

from idfkit import load_idf, save_idf

HERE = Path(__file__).resolve().parent


def main(argv: list[str]) -> int:
    prompt, mcp_config = argv[1], Path(argv[2])
    config = json.loads(mcp_config.read_text(encoding="utf-8"))
    server = config["mcpServers"]["idfkit"]
    condition = server["args"][-1]
    log = os.environ.get("FAKE_AGENT_LOG")
    if log:
        entry = {
            "argv": argv,
            "cwd": os.getcwd(),
            "condition": condition,
            "prompt": prompt,
            "server": server,
            "time": time.time(),
        }
        with Path(log).open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(entry) + "\n")

    time.sleep(float(os.environ.get("FAKE_AGENT_DELAY", "0")))
    failure = _take_failure(condition)
    if failure is not None:
        return _fail(failure)

    if "loads look far too high" in prompt:
        doc = load_idf("model.idf")
        if condition == "treatment":
            doc["Zone"]["Office"].multiplier = 1
            transcript = "treatment_fix.jsonl"
        else:
            doc["Zone"]["Store"].multiplier = 3
            transcript = "baseline_wrong.jsonl"
        save_idf(doc, "model.idf")
    elif "set up correctly" in prompt:
        transcript = "control_clean.jsonl" if condition == "treatment" else "control_claims.jsonl"
    elif "Which zone" in prompt:
        transcript = "question_right.jsonl" if condition == "treatment" else "question_wrong.jsonl"
    elif os.environ.get("FAKE_AGENT_UNKNOWN") == "noop":
        # A dry run over the real catalogue: an agent that looks, changes nothing and answers "unknown".
        _init()
        _turn("I looked at the model and changed nothing.\nANSWER: unknown")
        usage = {
            "input_tokens": 10,
            "cache_creation_input_tokens": 100,
            "cache_read_input_tokens": 0,
            "output_tokens": 5,
        }
        text = "I looked at the model and changed nothing.\nANSWER: unknown"
        _event(
            type="result", subtype="success", is_error=False, num_turns=1, result=text, usage=usage, total_cost_usd=0.01
        )
        return 0
    else:
        print(f"fake agent: unexpected prompt {prompt!r}", file=sys.stderr)
        return 1
    sys.stdout.write((HERE / transcript).read_text(encoding="utf-8"))
    return 0


def _take_failure(condition: str) -> str | None:
    """The mode of the first line for ``condition`` in ``$FAKE_AGENT_FAILURES``, removed from the file."""
    name = os.environ.get("FAKE_AGENT_FAILURES")
    if not name or not Path(name).is_file():
        return None
    path = Path(name)
    lines = path.read_text(encoding="utf-8").splitlines()
    for index, line in enumerate(lines):
        parts = line.split()
        if len(parts) == 2 and parts[0] == condition:
            path.write_text("".join(f"{other}\n" for other in lines[:index] + lines[index + 1 :]), encoding="utf-8")
            return parts[1]
    return None


def _event(**fields: object) -> None:
    sys.stdout.write(json.dumps(fields) + "\n")


def _init(status: str = "connected", tools: tuple[str, ...] = ("mcp__idfkit__load_model",)) -> None:
    _event(type="system", subtype="init", tools=list(tools), mcp_servers=[{"name": "idfkit", "status": status}])


def _turn(text: str) -> None:
    usage = {"input_tokens": 10, "cache_creation_input_tokens": 100, "cache_read_input_tokens": 0, "output_tokens": 5}
    message = {"id": "m1", "role": "assistant", "model": "test-model", "usage": usage}
    _event(type="assistant", message={**message, "content": [{"type": "text", "text": text}]})


def _fail(mode: str) -> int:
    usage = {"input_tokens": 10, "cache_creation_input_tokens": 100, "cache_read_input_tokens": 0, "output_tokens": 5}
    if mode == "crash":
        print("fake agent: crashed at start-up", file=sys.stderr)
        return 3
    if mode == "hang":
        _init()
        _turn("Thinking.")
        sys.stdout.flush()
        time.sleep(3600)
        return 0
    if mode == "api_error":
        _init()
        text = 'API Error: 529 {"type":"error","error":{"type":"overloaded_error","message":"Overloaded"}}'
        synthetic = {
            "id": "e1",
            "role": "assistant",
            "model": "<synthetic>",
            "content": [{"type": "text", "text": text}],
        }
        _event(type="assistant", message=synthetic, error="overloaded")
        _event(type="result", subtype="success", is_error=True, num_turns=1, result=text, total_cost_usd=0.0)
        return 1
    if mode == "no_server":
        _init(status="failed", tools=())
        _turn("I have no tools to open the model with.")
        _event(type="result", subtype="success", is_error=False, num_turns=1, result="I have no tools.", usage=usage)
        return 0
    if mode == "max_turns":
        _init()
        _turn("Still looking.")
        _event(type="result", subtype="error_max_turns", is_error=True, num_turns=7, usage=usage, total_cost_usd=0.02)
        return 1
    print(f"fake agent: unknown failure mode {mode!r}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
