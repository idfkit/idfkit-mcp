"""What a run compared: the identity of both conditions' servers and of everything around them.

``collect`` is called once when a run starts, after the conditions are built and before any agent runs. Its result
is stored as ``provenance`` in ``run.json``:

- ``idfkit_mcp_revision``: the checkout the harness runs from (``+dirty`` when it has uncommitted changes);
- ``agent``: the agent CLI, its ``--version`` output and the model identifier of the runner configuration;
- ``energyplus``: the install directory and the ``energyplus --version`` output;
- ``arms``: for the baseline and the treatment, the server command and environment, the idfkit-mcp revision, the
  idfkit version and resolved commit, what the server itself reports for ``--version``, and the tools it lists
  (count and names), read by starting the server once over stdio with the MCP client the tests use;
- ``treatment_only_tools`` / ``baseline_only_tools``: the difference of the two listings.

For a ``feature_off`` baseline the listings are also checked: the baseline must list every treatment tool except a
non-empty set, and nothing else. A treatment command whose server ignores ``IDFKIT_MCP_MODEL_GRAPH`` would otherwise
run two identical conditions and report "no effect".

``require_clean`` refuses a run from a checkout with uncommitted or untracked files, unless ``--allow-dirty``: a
revision recorded as ``abc1234+dirty`` does not say what ran.
"""

from __future__ import annotations

import asyncio
import os
import re
import shutil
import subprocess
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, cast

from eval.config import ConfigError, load_toml
from eval.runner import ServerCommand

if TYPE_CHECKING:
    from eval.conditions import Conditions
    from eval.execute import RunConfig

REPO_ROOT = Path(__file__).resolve().parent.parent
PROBE_TIMEOUT_SECONDS = 600.0
"""A cold ``uv run`` builds the server's environment before it answers."""
VERSION_TIMEOUT_SECONDS = 120.0

_GIT_COMMIT = re.compile(r"#([0-9a-f]{7,40})$")


def collect(config: RunConfig, conditions: Conditions) -> dict[str, object]:
    """The provenance of a run (see the module docstring). ``ConfigError`` when a server does not start, or when
    a ``feature_off`` baseline does not differ from the treatment by tools the treatment adds."""
    repo = conditions.repo
    locked = locked_idfkit(repo)
    arms: dict[str, dict[str, object]] = {}
    treatment = _arm(conditions.treatment, revision=conditions.treatment_revision, idfkit=locked)
    if conditions.baseline is not None:
        if config.baseline_command is not None or config.baseline is None:
            identity: dict[str, object] = {"version": None, "commit": None, "source": "unknown (--baseline command)"}
            baseline = _arm(conditions.baseline, revision=None, idfkit=identity)
        elif config.baseline.kind == "feature_off":
            baseline = _arm(conditions.baseline, revision=conditions.treatment_revision, idfkit=locked)
        else:
            pin = config.baseline.idfkit
            identity = {"version": pin.partition("==")[2], "commit": None, "source": f"baseline pin {pin}"}
            baseline = _arm(conditions.baseline, revision=config.baseline.idfkit_mcp_sha, idfkit=identity)
        arms["baseline"] = baseline
    arms["treatment"] = treatment

    provenance: dict[str, object] = {
        "idfkit_mcp_revision": conditions.treatment_revision,
        "agent": {
            "command": config.runner.command[0],
            "version": command_version([config.runner.command[0], "--version"]),
            "model": config.runner.model,
        },
        "energyplus": energyplus_identity(config.energyplus_dir),
        "arms": arms,
    }
    if "baseline" in arms:
        treatment_tools = set(cast("list[str]", treatment["tools"]))
        baseline_tools = set(cast("list[str]", arms["baseline"]["tools"]))
        provenance["treatment_only_tools"] = sorted(treatment_tools - baseline_tools)
        provenance["baseline_only_tools"] = sorted(baseline_tools - treatment_tools)
        if config.baseline_kind == "feature_off":
            check_feature_off(treatment_tools, baseline_tools)
    return provenance


def check_feature_off(treatment_tools: set[str], baseline_tools: set[str]) -> None:
    """A feature-off baseline lists the treatment's tools minus the feature's, and nothing of its own."""
    if baseline_tools - treatment_tools:
        extra = ", ".join(sorted(baseline_tools - treatment_tools))
        raise ConfigError(f"the feature-off baseline lists tools the treatment does not: {extra}")
    if not treatment_tools - baseline_tools:
        raise ConfigError(
            "the feature-off baseline lists the same tools as the treatment: the treatment server does not read "
            "IDFKIT_MCP_MODEL_GRAPH, so the two conditions would be the same server"
        )


def _arm(server: ServerCommand, *, revision: str | None, idfkit: dict[str, object]) -> dict[str, object]:
    tools = list_server_tools(server)
    return {
        "command": list(server.argv),
        "env": dict(server.env),
        "idfkit_mcp_revision": revision,
        "idfkit": idfkit,
        "server_version": command_version([*server.argv, "--version"], env=server.env),
        "tool_count": len(tools),
        "tools": tools,
    }


def list_server_tools(server: ServerCommand, *, timeout: float = PROBE_TIMEOUT_SECONDS) -> list[str]:
    """Start *server* once over stdio, as the agent CLI does, and return the names of the tools it lists, sorted."""
    try:
        return asyncio.run(asyncio.wait_for(_list_tools(server), timeout))
    except Exception as exc:
        raise ConfigError(f"the server does not start or list its tools: {server.display()}: {exc!r}") from exc


async def _list_tools(server: ServerCommand) -> list[str]:
    from fastmcp import Client
    from fastmcp.client.transports import StdioTransport

    with tempfile.TemporaryDirectory(prefix="idfkit-eval-probe-") as cwd:
        transport = StdioTransport(
            command=server.argv[0],
            args=list(server.argv[1:]),
            env={**os.environ, "IDFKIT_MCP_OUTPUT_DIRS": cwd, **server.env},
            cwd=cwd,
            keep_alive=False,
        )
        async with Client(transport) as client:
            return sorted(tool.name for tool in await client.list_tools())


def command_version(
    argv: Sequence[str], *, env: dict[str, str] | None = None, timeout: float = VERSION_TIMEOUT_SECONDS
) -> str | None:
    """The first line a ``--version`` command prints, or ``None`` when it cannot be run or fails."""
    try:
        done = subprocess.run(  # noqa: S603 - an argument list from the maintainer's configuration
            list(argv),
            check=True,
            capture_output=True,
            text=True,
            timeout=timeout,
            stdin=subprocess.DEVNULL,
            env={**os.environ, **env} if env else None,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    lines = (done.stdout or done.stderr).strip().splitlines()
    return lines[0].strip() if lines else None


def energyplus_identity(install_dir: Path | None) -> dict[str, object]:
    """The EnergyPlus install the run verifies with, and what ``energyplus --version`` prints there."""
    if install_dir is None:
        return {"dir": None, "version": None}
    executable = next((p for p in (install_dir / "energyplus", install_dir / "energyplus.exe") if p.is_file()), None)
    version = command_version([str(executable), "--version"]) if executable is not None else None
    return {"dir": str(install_dir), "version": version}


def locked_idfkit(repo: Path = REPO_ROOT) -> dict[str, object]:
    """The idfkit that ``uv.lock`` of *repo* resolves: its version, and its commit when it is a git source."""
    lock = repo / "uv.lock"
    unknown: dict[str, object] = {"version": None, "commit": None, "source": f"unknown (no idfkit in {lock})"}
    try:
        packages = load_toml(lock).get("package")
    except ConfigError:
        return unknown
    if not isinstance(packages, list):
        return unknown
    for item in cast("list[object]", packages):
        if not isinstance(item, dict):
            continue
        package = cast("dict[str, object]", item)
        if package.get("name") != "idfkit":
            continue
        source = package.get("source")
        git = cast("dict[str, object]", source).get("git") if isinstance(source, dict) else None
        match = _GIT_COMMIT.search(git) if isinstance(git, str) else None
        described = git if isinstance(git, str) else "registry"
        return {
            "version": package.get("version"),
            "commit": match.group(1) if match else None,
            "source": f"uv.lock ({described})",
        }
    return unknown


def dirty_files(repo: Path = REPO_ROOT) -> list[str]:
    """Paths of *repo* with uncommitted changes, untracked files included (ignored files are not); empty outside
    git, where nothing can be said."""
    git = shutil.which("git")
    if git is None:
        return []
    try:
        done = subprocess.run(  # noqa: S603
            [git, "-C", str(repo), "status", "--porcelain", "--untracked-files=all"],
            check=True,
            capture_output=True,
            text=True,
        )
    except (OSError, subprocess.CalledProcessError):
        return []
    return [line[3:] for line in done.stdout.splitlines() if line.strip()]


def require_clean(*, allow_dirty: bool, repo: Path = REPO_ROOT) -> None:
    """Refuse to start from a checkout with uncommitted changes, unless ``--allow-dirty``."""
    if allow_dirty:
        return
    dirty = dirty_files(repo)
    if dirty:
        shown = ", ".join(dirty[:5]) + (f" and {len(dirty) - 5} more" if len(dirty) > 5 else "")
        raise ConfigError(
            f"the treatment checkout {repo} has uncommitted changes ({shown}): the recorded revision would not say "
            "what ran. Commit them, or pass --allow-dirty to run anyway (the revision is then recorded as +dirty)."
        )


__all__ = [
    "check_feature_off",
    "collect",
    "command_version",
    "dirty_files",
    "energyplus_identity",
    "list_server_tools",
    "locked_idfkit",
    "require_clean",
]
