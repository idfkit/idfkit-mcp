"""Simulation tools."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from sqlite3 import OperationalError
from typing import TYPE_CHECKING, Annotated, Any, Literal

from fastmcp import Context
from fastmcp.apps import AppConfig, app_config_to_meta_dict
from fastmcp.exceptions import ToolError
from fastmcp.resources.function_resource import resource
from fastmcp.tools import tool
from fastmcp.tools.base import ToolResult
from idfkit.document import AnyIDFDocument
from idfkit.simulation.parsers.sql import Environment as SimulationEnvironment
from idfkit.versioned import as_version
from mcp.types import ToolAnnotations
from pydantic import Field

from idfkit_mcp.app_meta import app_resource_meta
from idfkit_mcp.models import (
    ClassifiedWarning,
    EndUseRow,
    ExportTimeseriesResult,
    GetResultsSummaryResult,
    ListOutputVariablesResult,
    QuerySimulationTableResult,
    QueryTimeseriesResult,
    ReportSection,
    ReportTable,
    ReportTableRow,
    RunSimulationResult,
    SimulationQAFlag,
    SimulationReportResult,
    TabularRow,
    UnmetHoursRow,
)
from idfkit_mcp.state import get_state
from idfkit_mcp.tools._billing import BillingProbe, build_billing_meta

if TYPE_CHECKING:
    # The object classes exist only in idfkit's stubs.
    from idfkit.document import AnyOutputTableSummaryReportsReportsItem

    # Imported for annotations only; renamed to avoid the TabularRow response model above.
    from idfkit.simulation.parsers.sql import TabularRow as SQLTabularRow

logger = logging.getLogger(__name__)

_READ_ONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
_RUN = ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=True)
_EXPORT = ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False)

# Valid EnergyPlus reporting frequencies for time series queries.
ReportingFrequency = Literal["Timestep", "Hourly", "Daily", "Monthly", "RunPeriod", "Annual"]

# The environments a time series query reads (SimulationEnvironment) are idfkit's own Literal, so the
# tool schema accepts exactly what SQLResult.get_timeseries accepts at the pinned level.
_ENVIRONMENT_DESCRIPTION = (
    'Environments to read: "sizing" (design days and other sizing periods), "annual" (run periods) '
    'or "all" (both, in run order, each point labelled with its environment). '
    "Default: run periods when the variable has data there, sizing periods otherwise."
)


def _read_series(
    result: Any,
    variable_name: str,
    key_value: str,
    frequency: str | None,
    environment: SimulationEnvironment | None,
) -> list[tuple[Literal["sizing", "annual"] | None, Any]]:
    """Read a time series as segments of ``(environment label, TimeSeriesResult)`` in run order.

    For ``environment="all"`` the sizing periods and the run periods are read separately, so each
    point can be labelled: their timestamps may coincide (a design day on a date the run period also
    covers). An environment with no data for the variable is left out; when neither has data, the
    error idfkit raises for the combined lookup is raised. Any other choice yields one unlabelled segment.
    """
    from idfkit.exceptions import ResultLookupError

    try:
        with _open_sql_result(result) as sql:
            if environment != "all":
                ts = sql.get_timeseries(
                    variable_name=variable_name, key_value=key_value, frequency=frequency, environment=environment
                )
                return [(None, ts)]
            segments: list[tuple[Literal["sizing", "annual"] | None, Any]] = []
            for label in ("sizing", "annual"):
                try:
                    ts = sql.get_timeseries(
                        variable_name=variable_name, key_value=key_value, frequency=frequency, environment=label
                    )
                except ResultLookupError:
                    continue
                segments.append((label, ts))
            if not segments:
                # Neither environment has data: let idfkit explain why for the combined lookup.
                sql.get_timeseries(
                    variable_name=variable_name, key_value=key_value, frequency=frequency, environment="all"
                )
            return segments
    except OperationalError as e:
        raise ToolError(
            f"SQL query failed: {e}. "
            "The simulation may not have completed successfully, or Output:SQLite was not configured in the model. "
            "Check run_simulation results for errors."
        ) from e


def _open_sql_result(result: Any) -> Any:
    """Open a fresh SQLResult handle for the simulation output.

    Avoid reusing ``SimulationResult.sql`` across tool calls because that
    cached sqlite connection can be bound to a different worker thread.
    """
    from idfkit.simulation.parsers.sql import SQLResult

    sql_path = result.sql_path
    if sql_path is None:
        raise ToolError("No SQL output available. The simulation may not have produced an .sql file.")
    return SQLResult(sql_path)


def _build_output_variable_result(
    entries: list[dict[str, str | None]],
    *,
    total_available: int,
    limit: int,
) -> ListOutputVariablesResult:
    """Serialize output-variable metadata into the MCP response model."""
    return ListOutputVariablesResult.model_validate({
        "total_available": total_available,
        "returned": min(len(entries), limit),
        "variables": entries[:limit],
    })


def _resolve_weather_path(weather_file: str | None, design_day: bool, annual: bool) -> str | None:
    """Resolve the weather file path from arguments or saved session state.

    Returns None only for a design-day-only run, which idfkit runs without a weather file.
    """
    from pathlib import Path

    state = get_state()
    if weather_file is not None:
        return str(Path(weather_file))
    if state.weather_file is not None:
        return str(state.weather_file)
    if design_day and not annual:
        return None
    raise ToolError(
        "No weather file specified. Provide weather_file or use download_weather_file first, "
        "or set design_day=True and annual=False for a design-day-only run."
    )


def _serialize_simulation_errors(errors: Any) -> dict[str, Any]:
    """Serialize simulation error counts and representative messages."""
    error_detail: dict[str, Any] = {
        "fatal": errors.fatal_count,
        "severe": errors.severe_count,
        "warnings": errors.warning_count,
    }
    if errors.has_fatal:
        error_detail["fatal_messages"] = [{"message": m.message, "details": list(m.details)} for m in errors.fatal]
    if errors.has_severe:
        error_detail["severe_messages"] = [
            {"message": m.message, "details": list(m.details)} for m in errors.severe[:10]
        ]
    if errors.warning_count > 0:
        error_detail["warning_messages"] = [
            {"message": m.message, "details": list(m.details)} for m in errors.warnings[:10]
        ]
    return error_detail


def _ensure_sqlite_output(doc: AnyIDFDocument[Literal[True]]) -> None:
    """Ensure simulations produce SQLite tabular output for downstream tools.

    Many read-only tools and embedded apps rely on the EnergyPlus SQLite file.
    Upgrade an existing ``Output:SQLite`` object in place when possible rather
    than adding duplicates.  Also override ``OutputControl:Files`` when it
    explicitly suppresses SQLite or tabular output.
    """
    obj = doc.output_sqlite.first()
    if obj is None:
        doc.output_sqlite.add(option_type="SimpleAndTabular")
        logger.info("Added Output:SQLite with option_type=SimpleAndTabular before simulation")
    elif obj.option_type != "SimpleAndTabular":
        obj.option_type = "SimpleAndTabular"
        logger.info("Updated Output:SQLite to option_type=SimpleAndTabular before simulation")

    # OutputControl:Files can suppress SQLite/tabular file generation even when
    # Output:SQLite is present. Force the relevant flags to "Yes". The type arrived
    # in EnergyPlus 9.4, so narrow the model to the releases since then before reading it;
    # since="9.4" grows as idfkit adopts new releases, so there is no list to keep current.
    if doc.version >= (9, 4, 0):
        ctrl = as_version(doc, since="9.4").output_control_files.first()
        if ctrl is not None:
            changed = False
            if ctrl.output_sqlite != "Yes":
                ctrl.output_sqlite = "Yes"
                changed = True
            if ctrl.output_tabular != "Yes":
                ctrl.output_tabular = "Yes"
                changed = True
            if changed:
                logger.info("Enabled output_sqlite and output_tabular in OutputControl:Files")


# Summary reports that downstream tools and viewers require. Typed as literals so pyright checks
# each name against the report_name choices of every supported release.
_RequiredSummaryReport = Literal[
    "AnnualBuildingUtilityPerformanceSummary",
    "EnvelopeSummary",
    "InputVerificationandResultsSummary",
    "SensibleHeatGainSummary",
    "SystemSummary",
    "HVACSizingSummary",
]
_REQUIRED_SUMMARY_REPORTS: frozenset[_RequiredSummaryReport] = frozenset({
    "AnnualBuildingUtilityPerformanceSummary",
    "EnvelopeSummary",
    "InputVerificationandResultsSummary",
    "SensibleHeatGainSummary",
    "SystemSummary",
    "HVACSizingSummary",
})


def _ensure_summary_reports(doc: AnyIDFDocument[Literal[True]]) -> None:
    """Ensure ``Output:Table:SummaryReports`` includes reports needed by downstream tools."""
    if "Output:Table:SummaryReports" not in doc:
        reports: list[AnyOutputTableSummaryReportsReportsItem] = [
            {"report_name": name} for name in sorted(_REQUIRED_SUMMARY_REPORTS)
        ]
        doc.output_table_summary_reports.add(reports=reports)
        logger.info("Added Output:Table:SummaryReports with %s", sorted(_REQUIRED_SUMMARY_REPORTS))
        return

    obj = doc.output_table_summary_reports.first()
    if obj is None:
        return

    existing = {group.report_name for group in obj.reports if group.report_name is not None}

    # "AllSummary" or "AllSummaryAndMonthly" already include everything.
    if existing & {
        "All",
        "AllSummary",
        "AllSummaryAndMonthly",
        "AllSummaryAndSizingPeriod",
        "AllSummaryMonthlyAndSizingPeriod",
    }:
        return

    missing = {name for name in _REQUIRED_SUMMARY_REPORTS if name not in existing}
    if not missing:
        return

    for name in sorted(missing):
        obj.reports.append({"report_name": name})
    logger.info("Added missing summary reports: %s", sorted(missing))


def _resolve_simulation_output_dir(explicit: str | None, session_id: str) -> str | None:
    """Resolve the EnergyPlus run directory.

    Precedence:
      1. ``explicit`` output_directory argument (tool param) wins when set.
      2. ``IDFKIT_MCP_SIMULATION_DIR`` env var — each run gets its own subdir
         ``<env>/<session_id>-<utc-stamp>/`` so concurrent sessions don't clobber.
      3. ``None`` — idfkit picks its default (a tempdir).
    """
    if explicit is not None:
        return explicit
    import os
    from datetime import datetime, timezone

    env = os.environ.get("IDFKIT_MCP_SIMULATION_DIR")
    if not env:
        return None
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    from pathlib import Path

    run_dir = Path(env) / f"{session_id}-{stamp}"
    run_dir.mkdir(parents=True, exist_ok=True)
    return str(run_dir)


def _build_progress_handler(ctx: Context | None) -> Any:
    """Build an async progress callback for FastMCP context reporting."""
    from idfkit.simulation.progress import SimulationProgress

    async def on_progress(event: SimulationProgress) -> None:
        if ctx is not None and event.percent is not None:
            await ctx.report_progress(progress=event.percent, total=100.0)
        if ctx is not None:
            await ctx.info(f"[{event.phase}] {event.message}")

    return on_progress


@tool(annotations=_RUN)
async def run_simulation(
    weather_file: Annotated[str | None, Field(description="EPW path (default: last downloaded).")] = None,
    design_day: Annotated[
        bool, Field(description="Design-day-only run (-D). Needs SizingPeriod:DesignDay; not with annual.")
    ] = False,
    annual: Annotated[
        bool, Field(description="Annual run (-a). Sizing still runs when SimulationControl enables it.")
    ] = False,
    energyplus_dir: Annotated[str | None, Field(description="EnergyPlus install dir.")] = None,
    energyplus_version: Annotated[str | None, Field(description='Version filter "X.Y.Z".')] = None,
    output_directory: Annotated[str | None, Field(description="Output dir.")] = None,
    readvars: Annotated[
        bool,
        Field(
            description="Run ReadVarsESO after the simulation to produce eplusout.csv (and eplusmtr.csv when meters are requested) alongside the .eso/.mtr files."
        ),
    ] = False,
    ctx: Context | None = None,
) -> RunSimulationResult:
    """Execute EnergyPlus on the loaded model — the authoritative runtime validation gate.

    Fatal or severe errors mean the model did not simulate correctly. A clean exit does
    not guarantee physically reasonable results. After this call, read the resource
    ``idfkit://simulation/results`` for full QA diagnostics: unmet hours by zone,
    end-use energy breakdown, classified warnings, and QA flags that drive the fix loop.

    Preconditions: model loaded; weather file set via download_weather_file, or a design-day-only
    run (design_day=True, annual=False), which needs no weather file but does need
    SizingPeriod:DesignDay objects. design_day and annual cannot both be True: EnergyPlus
    refuses -D with -a. An annual run of an autosized model sizes it first when
    SimulationControl's zone, system and plant sizing flags are Yes.
    Side effects: writes outputs to output_directory; updates session simulation result.
    Next step: read idfkit://simulation/results to assess result quality.
    """
    from idfkit.simulation import async_simulate
    from idfkit.simulation.config import find_energyplus

    if design_day and annual:
        raise ToolError(
            "design_day and annual cannot both be True: EnergyPlus refuses -D (design-day only) with -a. "
            "For an autosized annual run, set annual=True and turn on SimulationControl's "
            "do_zone_sizing_calculation, do_system_sizing_calculation and do_plant_sizing_calculation; "
            "sizing then runs before the annual period."
        )

    state = get_state()

    if state.simulation_lock.locked():
        raise ToolError("A simulation is already in progress for this session. Wait for it to finish.")

    async with state.simulation_lock:
        doc = state.require_model()
        weather = _resolve_weather_path(weather_file, design_day, annual)

        # Simulate on a copy so pre-flight injections (Output:SQLite,
        # Output:Table:SummaryReports) do not mutate the user's loaded model.
        sim_doc = doc.copy()
        _ensure_sqlite_output(sim_doc)
        _ensure_summary_reports(sim_doc)

        config = find_energyplus(path=energyplus_dir, version=energyplus_version)
        resolved_output_dir = _resolve_simulation_output_dir(output_directory, state.session_id)
        logger.info(
            "Starting simulation (EnergyPlus %s, weather=%s, design_day=%s, annual=%s, readvars=%s)",
            ".".join(str(p) for p in config.version),
            weather,
            design_day,
            annual,
            readvars,
        )

        # TODO(timeouts): MCP clients time out on long simulations. Options to explore:
        #   1. Heartbeat ctx.info() every ~10s during silent phases (progress already wired).
        #   2. Submit+poll: spawn as background task, return job_id; add get_simulation_status tool.
        #   3. Document recommended client timeouts.
        # Start with (1); escalate to (2) if agents still time out. Same pattern applies to
        # migration.py:_build_progress_handler.
        with BillingProbe() as probe:
            result = await async_simulate(
                sim_doc,
                weather=weather,
                design_day=design_day,
                annual=annual,
                energyplus=config,
                output_dir=resolved_output_dir,
                readvars=readvars,
                on_progress=_build_progress_handler(ctx),
            )

        state.simulation_result = result
        state.save_session()

        if result.success:
            logger.info("Simulation completed in %.1fs", result.runtime_seconds)
        else:
            logger.warning("Simulation failed after %.1fs", result.runtime_seconds)

        errors = result.errors

        structured = RunSimulationResult.model_validate({
            "success": result.success,
            "runtime_seconds": round(result.runtime_seconds, 2),
            "output_directory": str(result.run_dir),
            "energyplus": {
                "version": ".".join(str(part) for part in config.version),
                "install_dir": str(config.install_dir),
                "executable": str(config.executable),
            },
            "errors": _serialize_simulation_errors(errors),
            "simulation_complete": errors.simulation_complete,
        })
        billing = build_billing_meta(tool="run_simulation", probe=probe, run_dir=result.run_dir)
        # Returning ToolResult lets us attach _meta.billing while FastMCP still
        # derives the tools/list output schema from the annotated return type.
        return ToolResult(structured_content=structured, meta={"billing": billing})  # type: ignore[return-value]


_GJ_TO_KWH = 277.778
"""Conversion factor: 1 GJ = 277.778 kWh (EnergyPlus tabular energy is in GJ by default)."""

_ABUPS = "AnnualBuildingUtilityPerformanceSummary"
"""EnergyPlus SQL report name for annual building utility performance."""

_SYSTEM_SUMMARY = "SystemSummary"
"""EnergyPlus SQL report name for system-level summaries including unmet hours."""

# End-use fuel columns that map to district energy (combined into district_heating_kwh)
_DISTRICT_HEATING_COLS = frozenset({"District Heating Water", "District Heating Steam"})
# All other non-Electricity, non-Natural Gas, non-district fuel columns
_OTHER_FUEL_COLS = frozenset({
    "Coal",
    "Diesel",
    "Fuel Oil No 1",
    "Fuel Oil No 2",
    "Gasoline",
    "Other Fuel 1",
    "Other Fuel 2",
    "Propane",
})

_WARNING_CATEGORIES: list[tuple[str, list[str]]] = [
    ("convergence", ["converge", "did not converge", "warmup", "iteration"]),
    ("geometry", ["surface", "vertices", "area", "normal", "tilt", "azimuth", "intersect"]),
    ("unusual_value", ["unusual", "out of range", "extreme", "very large", "very small"]),
    ("hvac", ["hvac", "air loop", "airloop", "coil", "zone equipment", "plant loop", "chiller"]),
]


def _try_float(row: SQLTabularRow) -> float | None:
    """Return a tabular cell as a float, or None for a non-numeric cell."""
    try:
        return row.as_float()
    except ValueError:
        return None


def _classify_warnings(errors: Any) -> list[ClassifiedWarning]:
    """Classify simulation warnings from the .err file by domain category."""
    classified: list[ClassifiedWarning] = []
    for msg in errors.warnings:
        text = (msg.message + " " + " ".join(msg.details)).lower()
        category = "other"
        for cat, keywords in _WARNING_CATEGORIES:
            if any(kw in text for kw in keywords):
                category = cat
                break
        classified.append(ClassifiedWarning(category=category, message=msg.message, details=list(msg.details)))
    return classified


@dataclass(frozen=True)
class _UnmetHours:
    """Unmet hours read from the SystemSummary "Time Setpoint Not Met" table."""

    rows: list[UnmetHoursRow]
    heating: float | None
    """Facility hours with heating unmet in one or more zones (occupied hours when reported)."""
    cooling: float | None
    """Facility hours with cooling unmet in one or more zones (occupied hours when reported)."""
    notes: tuple[str, ...] = ()


def _zone_value(row: UnmetHoursRow, kind: str) -> float:
    """A zone's occupied unmet hours for *kind*, or its all-hours value when occupied is not reported."""
    occupied = row.occupied_heating_hours if kind == "Heating" else row.occupied_cooling_hours
    if occupied is not None:
        return occupied
    return row.heating_hours if kind == "Heating" else row.cooling_hours


def _query_unmet_hours(sql: Any) -> _UnmetHours:
    """Query unmet heating/cooling hours from SystemSummary SQL tabular data.

    Per-zone rows are reported as they are. The facility totals come from EnergyPlus's own
    "Facility" row, which counts an hour once when one or more zones is unmet, and prefer the
    occupied-hour columns, which are what ASHRAE 90.1 Appendix G counts. Summing zone rows
    instead would count an hour once per unmet zone. A total is None when the table holds no
    value for it.
    """
    from collections import defaultdict

    # EnergyPlus stores "Time Setpoint Not Met" in SystemSummary, not ABUPS
    rows = sql.get_tabular_data(report_name=_SYSTEM_SUMMARY, table_name="Time Setpoint Not Met")
    zone_data: dict[str, dict[str, float]] = defaultdict(dict)
    facility: dict[str, float] = {}
    for row in rows:
        val = _try_float(row)
        if val is None or row.row_name.lower() == "total":
            continue
        if row.row_name.lower() == "facility":
            facility[row.column_name] = val
            continue
        zone_data[row.row_name][row.column_name] = val

    result_rows: list[UnmetHoursRow] = []
    for zone, cols in sorted(zone_data.items()):
        result_rows.append(
            UnmetHoursRow(
                zone=zone,
                heating_hours=cols.get("During Heating", cols.get("During Occupied Heating", 0.0)),
                cooling_hours=cols.get("During Cooling", cols.get("During Occupied Cooling", 0.0)),
                occupied_heating_hours=cols.get("During Occupied Heating"),
                occupied_cooling_hours=cols.get("During Occupied Cooling"),
            )
        )

    totals: dict[str, float | None] = {}
    notes: list[str] = []
    for kind in ("Heating", "Cooling"):
        value = facility.get(f"During Occupied {kind}", facility.get(f"During {kind}"))
        if value is None and result_rows:
            # Without a Facility value, the largest zone value is the only count that cannot overstate.
            value = max(_zone_value(r, kind) for r in result_rows)
            notes.append(
                f"No Facility value for {kind.lower()} in 'Time Setpoint Not Met'; "
                f"the {kind.lower()} total is the largest zone value (a lower bound)."
            )
        totals[kind] = value
    return _UnmetHours(rows=result_rows, heating=totals["Heating"], cooling=totals["Cooling"], notes=tuple(notes))


def _query_end_uses(sql: Any) -> list[EndUseRow]:
    """Query end-use energy breakdown from SQL tabular data (all major fuel types)."""
    from collections import defaultdict

    _SKIP_ROWS = {"total end uses", "total"}
    rows = sql.get_tabular_data(report_name=_ABUPS, table_name="End Uses")

    # Pivot: {end_use: {column_name: value_gj}}
    pivot: dict[str, dict[str, float]] = defaultdict(dict)
    for row in rows:
        if row.row_name.lower() in _SKIP_ROWS:
            continue
        val = _try_float(row)
        if val is not None and val > 0:
            pivot[row.row_name][row.column_name] = val

    result: list[EndUseRow] = []
    for end_use, fuels in sorted(pivot.items()):
        elec_gj = fuels.get("Electricity")
        gas_gj = fuels.get("Natural Gas")
        dc_gj = fuels.get("District Cooling")
        dh_gj = sum(fuels[c] for c in _DISTRICT_HEATING_COLS if c in fuels) or None
        other_gj = sum(fuels[c] for c in _OTHER_FUEL_COLS if c in fuels) or None
        result.append(
            EndUseRow(
                end_use=end_use,
                electricity_kwh=round(elec_gj * _GJ_TO_KWH, 1) if elec_gj is not None else None,
                natural_gas_kwh=round(gas_gj * _GJ_TO_KWH, 1) if gas_gj is not None else None,
                district_cooling_kwh=round(dc_gj * _GJ_TO_KWH, 1) if dc_gj is not None else None,
                district_heating_kwh=round(dh_gj * _GJ_TO_KWH, 1) if dh_gj else None,
                other_kwh=round(other_gj * _GJ_TO_KWH, 1) if other_gj else None,
            )
        )
    return result


def _unmet_hours_flags(heating: float, cooling: float) -> list[SimulationQAFlag]:
    """QA flags for facility unmet hours against ASHRAE 90.1 G3.1.2.3's combined 300 hours."""
    lower = max(heating, cooling)
    upper = heating + cooling
    span = f"heating {heating:.0f} h, cooling {cooling:.0f} h"
    if lower > 1000:
        return [
            SimulationQAFlag(
                severity="critical",
                flag="very_high_unmet_hours",
                message=f"At least {lower:.0f} unmet hours ({span}) — HVAC system is severely undersized or misconfigured.",
            )
        ]
    if lower > 300:
        return [
            SimulationQAFlag(
                severity="warning",
                flag="high_unmet_hours",
                message=f"At least {lower:.0f} unmet hours ({span}), above the 300 allowed by ASHRAE 90.1 G3.1.2.3 — review HVAC sizing and thermostat setpoints.",
            )
        ]
    if upper > 300:
        return [
            SimulationQAFlag(
                severity="info",
                flag="unmet_hours_may_exceed_limit",
                message=f"Unmet hours are between {lower:.0f} and {upper:.0f} ({span}); ASHRAE 90.1 G3.1.2.3 allows 300 combined. Hours unmet for both in the same hour count once, so check hourly Facility Heating/Cooling Setpoint Not Met While Occupied Time to settle it.",
            )
        ]
    return []


def _build_qa_flags(
    errors: Any,
    total_unmet_heating: float | None,
    total_unmet_cooling: float | None,
    classified: list[ClassifiedWarning],
    sql_available: bool,
) -> list[SimulationQAFlag]:
    """Derive high-level QA flags from simulation diagnostics."""
    flags: list[SimulationQAFlag] = []

    if errors.has_fatal:
        flags.append(
            SimulationQAFlag(
                severity="critical",
                flag="fatal_errors",
                message=f"{errors.fatal_count} fatal error(s) — model did not simulate. Fix before proceeding.",
            )
        )
    if errors.has_severe:
        flags.append(
            SimulationQAFlag(
                severity="warning",
                flag="severe_errors",
                message=f"{errors.severe_count} severe error(s) — results may be unreliable.",
            )
        )

    # ASHRAE 90.1 G3.1.2.3 counts an hour once if any zone is unmet for heating OR cooling, and
    # allows 300. EnergyPlus reports heating and cooling separately, so the combined count is only
    # known to lie between the larger of the two and their sum.
    if total_unmet_heating is not None and total_unmet_cooling is not None:
        flags.extend(_unmet_hours_flags(total_unmet_heating, total_unmet_cooling))

    convergence_count = sum(1 for w in classified if w.category == "convergence")
    if convergence_count > 0:
        flags.append(
            SimulationQAFlag(
                severity="warning",
                flag="convergence_warnings",
                message=f"{convergence_count} convergence warning(s) — check HVAC controls and timestep.",
            )
        )

    if not sql_available:
        flags.append(
            SimulationQAFlag(
                severity="info",
                flag="no_sql_output",
                message="SQL output not available. Add Output:SQLite to the model for energy diagnostics.",
            )
        )

    return flags


def get_results_summary() -> GetResultsSummaryResult:
    """Build results summary with QA diagnostics from the last simulation.

    This function powers the ``idfkit://simulation/results`` resource — the primary
    feedback signal for the agent QA loop.
    """
    state = get_state()
    result = state.require_simulation_result()

    errors = result.errors
    fatal_msgs = [{"message": m.message, "details": list(m.details)} for m in errors.fatal]
    severe_msgs = [{"message": m.message, "details": list(m.details)} for m in errors.severe[:10]]

    classified = _classify_warnings(errors)

    # --- SQL-based diagnostics (defensive: degrade gracefully if SQL unavailable) ---
    sql_available = False
    unmet_hours: list[UnmetHoursRow] = []
    total_unmet_heating: float | None = None
    total_unmet_cooling: float | None = None
    end_uses: list[EndUseRow] = []
    notes: list[str] = []

    if result.sql_path is not None:
        try:
            from idfkit.simulation.parsers.sql import SQLResult

            with SQLResult(result.sql_path) as sql:
                sql_available = True
                try:
                    unmet = _query_unmet_hours(sql)
                    unmet_hours, total_unmet_heating, total_unmet_cooling = unmet.rows, unmet.heating, unmet.cooling
                    notes.extend(unmet.notes)
                except Exception as e:
                    notes.append(f"Unmet hours unavailable: {e}")
                try:
                    end_uses = _query_end_uses(sql)
                except Exception as e:
                    notes.append(f"End-use data unavailable: {e}")
        except Exception as e:
            notes.append(f"SQL data unavailable: {e}")
    else:
        notes.append("No SQL output file. Add Output:SQLite to the model for energy diagnostics.")

    qa_flags = _build_qa_flags(errors, total_unmet_heating, total_unmet_cooling, classified, sql_available)
    combined_min = combined_max = None
    if total_unmet_heating is not None and total_unmet_cooling is not None:
        combined_min = max(total_unmet_heating, total_unmet_cooling)
        combined_max = total_unmet_heating + total_unmet_cooling

    return GetResultsSummaryResult.model_validate({
        "success": result.success,
        "runtime_seconds": round(result.runtime_seconds, 2),
        "output_directory": str(result.run_dir),
        "errors": {
            "fatal": errors.fatal_count,
            "severe": errors.severe_count,
            "warnings": errors.warning_count,
            "summary": errors.summary(),
        },
        "fatal_messages": fatal_msgs if fatal_msgs else None,
        "severe_messages": severe_msgs if severe_msgs else None,
        "sql_available": sql_available,
        "unmet_hours": [u.model_dump() for u in unmet_hours] if sql_available else None,
        "total_unmet_heating_hours": total_unmet_heating,
        "total_unmet_cooling_hours": total_unmet_cooling,
        "unmet_hours_combined_min": combined_min,
        "unmet_hours_combined_max": combined_max,
        "end_uses": [e.model_dump() for e in end_uses] if sql_available else None,
        "classified_warnings": [w.model_dump() for w in classified] if classified else None,
        "qa_flags": [f.model_dump() for f in qa_flags] if qa_flags else None,
        "notes": notes if notes else None,
    })


@tool(annotations=_READ_ONLY)
def list_output_variables(
    search: Annotated[str | None, Field(description="Regex filter on name (case-insensitive).")] = None,
    limit: Annotated[int, Field(description="Max results.")] = 50,
) -> ListOutputVariablesResult:
    """List output variables and meters from last simulation."""
    state = get_state()
    result = state.require_simulation_result()

    limit = min(limit, 200)

    variables = result.variables
    if variables.variables or variables.meters:
        from idfkit.simulation.parsers.rdd import OutputVariable

        all_items = variables.search(search) if search else [*variables.variables, *variables.meters]
        serialized: list[dict[str, str | None]] = []
        for item in all_items:
            entry: dict[str, str | None] = {"name": item.name, "units": item.units}
            if isinstance(item, OutputVariable):
                entry["key"] = item.key
                entry["type"] = "variable"
            else:
                entry["type"] = "meter"
            serialized.append(entry)

        total = len(variables.variables) + len(variables.meters)
        return _build_output_variable_result(serialized, total_available=total, limit=limit)

    with _open_sql_result(result) as sql:
        if search:
            try:
                regex = re.compile(search, re.IGNORECASE)
            except re.error as exc:
                raise ToolError(f"Invalid regex pattern: {exc}") from None
        else:
            regex = None
        all_items = sql.list_variables()
        serialized = [
            {
                "name": item.name,
                "units": item.units,
                "key": item.key_value or None,
                "type": "meter" if item.is_meter else "variable",
            }
            for item in all_items
            if regex is None or regex.search(item.name)
        ]
    return _build_output_variable_result(serialized, total_available=len(all_items), limit=limit)


@tool(annotations=_READ_ONLY)
def query_timeseries(
    variable_name: Annotated[str, Field(description="Variable name.")],
    key_value: Annotated[str, Field(description='Zone/surface or "*".')] = "*",
    frequency: Annotated[ReportingFrequency | None, Field(description="Reporting frequency.")] = None,
    environment: Annotated[SimulationEnvironment | None, Field(description=_ENVIRONMENT_DESCRIPTION)] = None,
    limit: Annotated[int, Field(description='Max data points (per environment with environment="all").')] = 24,
) -> QueryTimeseriesResult:
    """Query time series data from simulation SQL output.

    With ``environment="all"`` each point carries an ``environment`` label ("sizing" or
    "annual"), sizing points come first, and ``limit`` applies to each environment.
    """
    limit = min(limit, 500)

    state = get_state()
    result = state.require_simulation_result()

    segments = _read_series(result, variable_name, key_value, frequency, environment)
    ts = segments[0][1]

    rows: list[dict[str, object]] = []
    total_points = 0
    for label, seg in segments:
        total_points += len(seg.values)
        for i in range(min(limit, len(seg.values))):
            row: dict[str, object] = {"timestamp": seg.timestamps[i].isoformat(), "value": seg.values[i]}
            if label is not None:
                row["environment"] = label
            rows.append(row)

    logger.debug(
        "query_timeseries: %s key=%s freq=%s env=%s total=%d returned=%d",
        variable_name,
        key_value,
        frequency,
        environment,
        total_points,
        len(rows),
    )
    return QueryTimeseriesResult.model_validate({
        "variable_name": ts.variable_name,
        "key_value": ts.key_value,
        "units": ts.units,
        "frequency": ts.frequency,
        "total_points": total_points,
        "returned": len(rows),
        "data": rows,
    })


@tool(annotations=_READ_ONLY)
def query_simulation_table(
    report_name: Annotated[
        str,
        Field(
            description="Report name (e.g. 'AnnualBuildingUtilityPerformanceSummary', 'SystemSummary'). Use list_simulation_reports to discover available names."
        ),
    ],
    table_name: Annotated[
        str | None,
        Field(
            description="Table name within the report (e.g. 'End Uses', 'Time Setpoint Not Met'). Omit to return all tables in the report."
        ),
    ] = None,
    row_name: Annotated[str | None, Field(description="Filter to a specific row label.")] = None,
    column_name: Annotated[str | None, Field(description="Filter to a specific column label.")] = None,
) -> QuerySimulationTableResult:
    """Query tabular report data from the last simulation's SQL output.

    Use this for deeper analysis beyond the structured diagnostics in
    ``idfkit://simulation/results``. Tabular data covers every EnergyPlus
    summary report: energy use, envelope, HVAC sizing, comfort, and more.

    Omit ``table_name`` to retrieve all tables within a report at once.
    To discover available report names call ``list_simulation_reports`` first.
    Common report names:
      - ``AnnualBuildingUtilityPerformanceSummary`` — site/source energy, end uses, EUI
      - ``SystemSummary`` — unmet hours, HVAC sizing
      - ``EnvelopeSummary`` — U-values, areas, orientations
      - ``EquipmentSummary`` — HVAC component sizing
      - ``ZoneComponentLoadSummary`` — peak heating/cooling loads by zone
      - ``LightingSummary`` — lighting power density

    Preconditions: simulation completed with SQL output available (``sql_available: true``
    in ``idfkit://simulation/results``).
    Side effects: none — read-only.
    """
    state = get_state()
    result = state.require_simulation_result()

    with _open_sql_result(result) as sql:
        raw_rows = sql.get_tabular_data(
            report_name=report_name,
            table_name=table_name,
            row_name=row_name,
            column_name=column_name,
        )

    if not raw_rows:
        msg = f"No data found for report '{report_name}'"
        if table_name is not None:
            msg += f", table '{table_name}'"
        msg += ". Use list_simulation_reports to see available reports."
        raise ToolError(msg)

    rows = [
        TabularRow(
            report_name=r.report_name,
            report_for=r.report_for,
            table_name=r.table_name,
            row_name=r.row_name,
            column_name=r.column_name,
            units=r.units or "",
            value=r.value.strip(),
        )
        for r in raw_rows
    ]
    return QuerySimulationTableResult(
        report_name=report_name,
        table_name=table_name,
        row_count=len(rows),
        rows=rows,
    )


@tool(annotations=_READ_ONLY)
def list_simulation_reports() -> list[str]:
    """List all tabular report names available in the last simulation's SQL output.

    Use the returned names with ``query_simulation_table`` to retrieve specific tables.

    Preconditions: simulation completed with SQL output available.
    Side effects: none — read-only.
    """
    state = get_state()
    result = state.require_simulation_result()

    with _open_sql_result(result) as sql:
        return sql.list_reports()


# ---------------------------------------------------------------------------
# Simulation report viewer
# ---------------------------------------------------------------------------


def _collect_tabular_sections(sql: Any) -> tuple[list[ReportSection], int]:
    """Query all tabular data from SQL and organize into report sections."""
    from collections import defaultdict

    report_names = sql.list_reports()
    sections: dict[tuple[str, str], dict[str, dict[str, dict[str, str]]]] = defaultdict(
        lambda: defaultdict(lambda: defaultdict(dict))
    )
    column_order: dict[tuple[str, str, str], list[str]] = defaultdict(list)
    column_seen: dict[tuple[str, str, str], set[str]] = defaultdict(set)
    row_order: dict[tuple[str, str, str], list[str]] = defaultdict(list)
    row_seen: dict[tuple[str, str, str], set[str]] = defaultdict(set)

    for report_name in report_names:
        for r in sql.get_tabular_data(report_name=report_name):
            for_str = r.report_for or "Entire Facility"
            sections[(report_name, for_str)][r.table_name][r.row_name][r.column_name] = r.value.strip()
            table_key = (report_name, for_str, r.table_name)
            if r.column_name not in column_seen[table_key]:
                column_seen[table_key].add(r.column_name)
                column_order[table_key].append(r.column_name)
            if r.row_name not in row_seen[table_key]:
                row_seen[table_key].add(r.row_name)
                row_order[table_key].append(r.row_name)

    result_sections: list[ReportSection] = []
    table_count = 0
    for (report_name, for_string), tables_dict in sections.items():
        tables: list[ReportTable] = []
        for table_name, rows_dict in tables_dict.items():
            table_key = (report_name, for_string, table_name)
            cols = column_order[table_key]
            table_rows = [
                ReportTableRow(label=rn, values=[rows_dict.get(rn, {}).get(c, "") for c in cols])
                for rn in row_order[table_key]
            ]
            tables.append(ReportTable(table_name=table_name, columns=cols, rows=table_rows))
            table_count += 1
        result_sections.append(ReportSection(report_name=report_name, for_string=for_string, tables=tables))
    return result_sections, table_count


def build_simulation_report() -> SimulationReportResult:
    """Build the full tabular report from the simulation SQL output."""
    state = get_state()
    result = state.require_simulation_result()

    # Single SQL connection for both tabular data and metadata extraction.
    energyplus_version = ""
    environment = ""
    timestamp = ""
    with _open_sql_result(result) as sql:
        report_sections, table_count = _collect_tabular_sections(sql)
        try:
            sim_rows = sql.query("SELECT EnergyPlusVersion, TimeStamp FROM Simulations LIMIT 1")
            if sim_rows:
                energyplus_version = str(sim_rows[0][0] or "")
                timestamp = str(sim_rows[0][1] or "")
            envs = sql.list_environments()
            if envs:
                environment = ", ".join(e.name for e in envs)
        except Exception:
            logger.debug("Could not extract simulation metadata from SQL", exc_info=True)

    building = "Unknown"
    doc = state.document
    if doc is not None:
        bldg = doc.building.first()
        if bldg is not None:
            building = bldg.name or "Unknown"

    return SimulationReportResult(
        building_name=building,
        environment=environment,
        energyplus_version=energyplus_version,
        timestamp=timestamp,
        report_count=len(report_sections),
        table_count=table_count,
        reports=report_sections,
    )


@tool(
    annotations=_READ_ONLY,
    meta={
        "ui": app_config_to_meta_dict(
            AppConfig(
                resourceUri="ui://idfkit/report-viewer.html",
                prefersBorder=False,
            )
        )
    },
)
def view_simulation_report() -> SimulationReportResult:
    """Browse the full EnergyPlus tabular report in an interactive viewer.

    Returns all tabular data from the simulation SQL output organized by
    report, section, and table. The companion viewer provides a searchable,
    browsable interface with a table-of-contents sidebar.

    Requires a completed simulation with SQL output.
    """
    return build_simulation_report()


@resource(
    "ui://idfkit/report-viewer.html",
    name="report_viewer",
    title="Simulation Report Viewer",
    description="Interactive browser for EnergyPlus tabular simulation reports.",
    meta=app_resource_meta(resource_domains=["https://unpkg.com"], subdomain="report-viewer"),
)
def report_viewer_html() -> str:
    """Return the self-contained report viewer HTML."""
    from idfkit_mcp.report_viewer import REPORT_VIEWER_HTML

    return REPORT_VIEWER_HTML


@tool(annotations=_EXPORT)
def export_timeseries(
    variable_name: Annotated[str, Field(description="Variable name.")],
    key_value: Annotated[str, Field(description='Zone/surface or "*".')] = "*",
    frequency: Annotated[ReportingFrequency | None, Field(description="Reporting frequency.")] = None,
    environment: Annotated[SimulationEnvironment | None, Field(description=_ENVIRONMENT_DESCRIPTION)] = None,
    output_path: Annotated[str | None, Field(description="CSV path (default: output dir).")] = None,
) -> ExportTimeseriesResult:
    """Export time series to CSV."""
    import csv
    from pathlib import Path

    # Validate output path early, before the (potentially slow) SQL query.
    validated_output_path: Path | None = None
    if output_path is not None:
        from idfkit_mcp.tools._path_validation import validate_output_path

        validated_output_path = validate_output_path(Path(output_path), label="Export path")

    state = get_state()
    result = state.require_simulation_result()

    segments = _read_series(result, variable_name, key_value, frequency, environment)
    ts = segments[0][1]
    labelled = environment == "all"

    if validated_output_path is not None:
        csv_path = validated_output_path
    else:
        # Name the file after every selector the caller set, so that exporting the same variable
        # for another key, frequency or environment does not overwrite an earlier export.
        name_parts = [variable_name]
        if key_value != "*":
            name_parts.append(key_value)
        if frequency is not None:
            name_parts.append(frequency)
        if environment is not None:
            name_parts.append(environment)
        safe_name = re.sub(r"[^\w]+", "_", "_".join(name_parts)).strip("_").lower()
        csv_path = result.run_dir / f"timeseries_{safe_name}.csv"

    with csv_path.open("w", newline="") as f:
        writer = csv.writer(f)
        value_header = ts.variable_name + f" [{ts.units}]"
        # With environment="all", an environment column tells sizing rows from run-period rows.
        writer.writerow(["environment", "timestamp", value_header] if labelled else ["timestamp", value_header])
        row_count = 0
        for label, seg in segments:
            for i in range(len(seg.values)):
                cells = [seg.timestamps[i].isoformat(), seg.values[i]]
                writer.writerow([label, *cells] if labelled else cells)
            row_count += len(seg.values)

    logger.info("Exported timeseries %r to %s (%d rows)", variable_name, csv_path, row_count)
    return ExportTimeseriesResult(
        path=str(csv_path),
        variable_name=ts.variable_name,
        key_value=ts.key_value,
        units=ts.units,
        frequency=ts.frequency,
        rows=row_count,
    )
