"""Peak load QA/QC analysis tool."""

from __future__ import annotations

import contextlib
import logging
import re
from dataclasses import dataclass
from typing import Any

from fastmcp.apps import AppConfig, app_config_to_meta_dict
from fastmcp.resources.function_resource import resource
from fastmcp.tools import tool
from mcp.types import ToolAnnotations

from idfkit_mcp.app_meta import app_resource_meta
from idfkit_mcp.compact_schema import compact_output_schema
from idfkit_mcp.feature import model_graph_enabled
from idfkit_mcp.models import (
    DesignDaySizing,
    FacilityPeakSummary,
    ObjectKey,
    PeakLoadAnalysisResult,
    PeakLoadComponent,
    PeakLoadFlag,
    ZonePeakLoad,
)
from idfkit_mcp.peak_loads_viewer import PEAK_LOADS_VIEWER_HTML
from idfkit_mcp.state import get_state

logger = logging.getLogger("idfkit_mcp")

_READ_ONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)

# ---------------------------------------------------------------------------
# Column-name → human-readable component mapping
# ---------------------------------------------------------------------------

# Components that ADD heat (positive = gains)
_GAIN_COMPONENTS: dict[str, str] = {
    "People Sensible Heat Addition": "People",
    "Lights Sensible Heat Addition": "Lighting",
    "Equipment Sensible Heat Addition": "Equipment",
    "Window Heat Addition": "Solar / Windows",
    "Infiltration Heat Addition": "Infiltration",
    "Opaque Surface Conduction and Other Heat Addition": "Envelope",
    "Interzone Air Transfer Heat Addition": "Interzone",
    "HVAC Zone Eq & Other Sensible Air Heating": "HVAC Heating",
    "HVAC Terminal Unit Sensible Air Heating": "HVAC Terminal Heating",
    "HVAC Input Heated Surface Heating": "HVAC Radiant Heating",
}

# Components that REMOVE heat (negative = losses)
_LOSS_COMPONENTS: dict[str, str] = {
    "Equipment Sensible Heat Removal": "Equipment (removal)",
    "Window Heat Removal": "Window (removal)",
    "Infiltration Heat Removal": "Infiltration (removal)",
    "Opaque Surface Conduction and Other Heat Removal": "Envelope (removal)",
    "Interzone Air Transfer Heat Removal": "Interzone (removal)",
    "HVAC Zone Eq & Other Sensible Air Cooling": "HVAC Cooling",
    "HVAC Terminal Unit Sensible Air Cooling": "HVAC Terminal Cooling",
    "HVAC Input Cooled Surface Cooling": "HVAC Radiant Cooling",
}

_ALL_COMPONENTS = {**_GAIN_COMPONENTS, **_LOSS_COMPONENTS}

# ---------------------------------------------------------------------------
# SQL helpers
# ---------------------------------------------------------------------------


def _open_sql(result: Any) -> Any:
    """Open a fresh SQLResult handle."""
    from idfkit.simulation.parsers.sql import SQLResult

    sql_path = result.sql_path
    if sql_path is None:
        from fastmcp.exceptions import ToolError

        raise ToolError("No SQL output available. Re-run the simulation with Output:SQLite enabled.")
    return SQLResult(sql_path)


def _table_rows(sql: Any, report_name: str, table_name: str) -> list[Any]:
    """The rows of one tabular table, or none when the run did not write it.

    A design-day-only run, for example, writes no heating sizing table. idfkit raises
    ``ResultLookupError`` for a table the database lacks; the analysis reports it as absent.
    """
    from idfkit.exceptions import ResultLookupError

    try:
        return sql.get_tabular_data(report_name=report_name, table_name=table_name)
    except ResultLookupError:
        return []


_ZONE_SUMMARY_AGGREGATE_ROWS = frozenset({
    "CONDITIONED TOTAL",
    "UNCONDITIONED TOTAL",
    "NOT PART OF TOTAL",
    "TOTAL",
})
"""Aggregate row names in the EnergyPlus Zone Summary table that must be excluded from per-zone area lookups."""


@dataclass(frozen=True)
class ZoneAreaInfo:
    """Per-zone geometry metadata from the EnergyPlus Zone Summary table.

    `area_m2` is the zone's own floor area (single instance). EnergyPlus's zone-level
    peak results are reported without the multiplier applied, so `area_m2` is the
    correct denominator for per-zone W/m² density.

    Facility roll-ups must use `effective_area_m2` (area * multiplier), gated by
    `part_of_total_area` -- matching how EnergyPlus computes "Total Facility" peaks.
    """

    area_m2: float
    multiplier: int
    part_of_total_area: bool

    @property
    def effective_area_m2(self) -> float:
        """Area contribution to the building total, or 0 if excluded from facility rollup."""
        return self.area_m2 * self.multiplier if self.part_of_total_area else 0.0


def _get_zone_areas(sql: Any) -> dict[str, ZoneAreaInfo]:
    """Return {zone_name: ZoneAreaInfo} from the InputVerification report.

    Pulls Area, Multiplier, and "Part of Total Floor Area" in a single query so the
    facility total correctly applies zone multipliers and only includes zones that
    count toward the building floor area.
    """
    rows = _table_rows(sql, "InputVerificationandResultsSummary", "Zone Summary")

    # Group columns by zone row
    by_zone: dict[str, dict[str, str]] = {}
    for r in rows:
        key = r.row_name.upper()
        if key in _ZONE_SUMMARY_AGGREGATE_ROWS:
            continue
        by_zone.setdefault(key, {})[r.column_name] = r.value

    areas: dict[str, ZoneAreaInfo] = {}
    for zone_key, cols in by_zone.items():
        area_str = cols.get("Area")
        if area_str is None:
            continue
        try:
            area = float(area_str)
        except (ValueError, TypeError):
            continue

        # EnergyPlus reports the combined (Zone.Multiplier * ZoneList.Multiplier)
        # as "Multipliers" (plural) in this table. Fall back to "Multiplier" in case
        # of older EnergyPlus versions that used the singular form.
        multiplier = 1
        with contextlib.suppress(ValueError, TypeError):
            mult_str = cols.get("Multipliers") or cols.get("Multiplier")
            if mult_str is not None:
                multiplier = max(1, int(float(mult_str)))

        # Zones with "Part of Total Floor Area = No" do not contribute to building totals.
        # Default to True if the column is missing, to preserve behavior on older SQL outputs.
        part_flag = (cols.get("Part of Total Floor Area") or "Yes").strip().upper()
        part_of_total = part_flag != "NO"

        areas[zone_key] = ZoneAreaInfo(
            area_m2=area,
            multiplier=multiplier,
            part_of_total_area=part_of_total,
        )
    return areas


def _facility_total_area_m2(zone_areas: dict[str, ZoneAreaInfo]) -> float:
    """Multiplier-weighted total floor area for the facility rollup."""
    return sum(info.effective_area_m2 for info in zone_areas.values())


_PEAK_TIMESTAMP_COLUMN = "Time of Peak {TIMESTAMP}"

_NO_PEAK_TIMESTAMPS = frozenset({"", "-"})
"""Timestamp values EnergyPlus writes when no peak was recorded."""


def _peak_timestamp(columns: dict[str, str]) -> str | None:
    """Return the row's peak timestamp, or ``None`` when EnergyPlus recorded no peak."""
    value = (columns.get(_PEAK_TIMESTAMP_COLUMN) or "").strip()
    return None if value in _NO_PEAK_TIMESTAMPS else value


def _no_peak_reason(table_name: str) -> str:
    return (
        f"EnergyPlus recorded no peak in SensibleHeatGainSummary '{table_name}'. "
        "This report is computed only from weather-file run periods, so it is empty after a "
        "design-day-only simulation; it is also empty when no zone carries this load. "
        "Use sizing_cooling and sizing_heating for design-day loads, or re-run with annual=True "
        "or a RunPeriod to obtain the decomposition."
    )


def _parse_peak_components(
    sql: Any,
    table_name: str,
    zone_areas: dict[str, ZoneAreaInfo],
) -> FacilityPeakSummary:
    """Parse a Peak Cooling/Heating Sensible Heat Gain Components table.

    EnergyPlus reports zone-level rows WITHOUT the multiplier applied, and the
    "Total Facility" row WITH multipliers. Per-zone W/m² therefore uses the zone's
    own area; facility W/m² uses the multiplier-weighted total.

    When no row carries a peak timestamp, EnergyPlus computed no peak (for example,
    after a design-day-only run). The summary is then reported as unavailable rather
    than as a zero peak.
    """
    rows = _table_rows(sql, "SensibleHeatGainSummary", table_name)

    # Group rows by zone (row_name)
    by_zone: dict[str, dict[str, str]] = {}
    for r in rows:
        zone = by_zone.setdefault(r.row_name, {})
        zone[r.column_name] = r.value

    if not any(_peak_timestamp(columns) for columns in by_zone.values()):
        return FacilityPeakSummary(available=False, unavailable_reason=_no_peak_reason(table_name), peak_w=None)

    # Build zone-level results
    zones: list[ZonePeakLoad] = []
    facility_data: dict[str, str] | None = None

    for zone_name, columns in by_zone.items():
        if zone_name == "Total Facility":
            facility_data = columns
            continue

        components = _extract_components(columns)
        peak_w = sum(abs(c.value_w) for c in components if c.value_w > 0)
        info = zone_areas.get(zone_name.upper())
        area = info.area_m2 if info else None

        zones.append(
            ZonePeakLoad(
                zone_name=zone_name,
                peak_w=round(peak_w, 1),
                peak_w_per_m2=round(peak_w / area, 1) if area and area > 0 else None,
                floor_area_m2=round(area, 2) if area else None,
                multiplier=info.multiplier if info else 1,
                peak_timestamp=_peak_timestamp(columns),
                components=components,
            )
        )

    # Sort zones by peak descending
    zones.sort(key=lambda z: z.peak_w, reverse=True)

    # Facility total — multiplier-weighted, matching the "Total Facility" peak's scope.
    total_area = _facility_total_area_m2(zone_areas)
    if facility_data:
        fac_components = _extract_components(facility_data)
        fac_peak = sum(abs(c.value_w) for c in fac_components if c.value_w > 0)
    else:
        # Fallback: reconstruct facility peak from zone rows using multipliers,
        # since zone rows are per-instance.
        fac_components = []
        fac_peak = sum(
            z.peak_w * (zone_areas[z.zone_name.upper()].multiplier if z.zone_name.upper() in zone_areas else 1)
            for z in zones
        )

    fac_timestamp = _peak_timestamp(facility_data) if facility_data else None

    return FacilityPeakSummary(
        peak_w=round(fac_peak, 1),
        peak_w_per_m2=round(fac_peak / total_area, 1) if total_area > 0 else None,
        peak_timestamp=fac_timestamp,
        components=fac_components,
        zones=zones,
    )


def _extract_components(columns: dict[str, str]) -> list[PeakLoadComponent]:
    """Extract named components from a row's column values."""
    components: list[PeakLoadComponent] = []
    total_abs = 0.0
    raw: list[tuple[str, float]] = []

    for col_name, label in _ALL_COMPONENTS.items():
        val_str = columns.get(col_name, "")
        try:
            val = float(val_str)
        except (ValueError, TypeError):
            continue
        if val == 0.0:
            continue
        raw.append((label, val))
        total_abs += abs(val)

    for label, val in raw:
        pct = round(abs(val) / total_abs * 100, 1) if total_abs > 0 else 0
        components.append(PeakLoadComponent(name=label, value_w=round(val, 1), percent=pct))

    # Sort by absolute magnitude descending
    components.sort(key=lambda c: abs(c.value_w), reverse=True)
    return components


def _parse_sizing(sql: Any, table_name: str, zone_areas: dict[str, ZoneAreaInfo]) -> list[DesignDaySizing]:
    """Parse Zone Sensible Cooling/Heating sizing tables.

    Zone-level sizing loads are reported per-instance (no multiplier), so per-zone
    W/m² uses the zone's raw area.
    """
    rows = _table_rows(sql, "HVACSizingSummary", table_name)

    by_zone: dict[str, dict[str, str]] = {}
    for r in rows:
        zone = by_zone.setdefault(r.row_name, {})
        zone[r.column_name] = r.value

    results: list[DesignDaySizing] = []
    for zone_name, cols in by_zone.items():
        calc_load = _safe_float(cols.get("Calculated Design Load"))
        user_load = _safe_float(cols.get("User Design Load"))
        info = zone_areas.get(zone_name.upper())
        area = info.area_m2 if info else None
        load_per_m2 = None
        if user_load is not None and area and area > 0:
            load_per_m2 = round(user_load / area, 1)
        elif calc_load is not None and area and area > 0:
            load_per_m2 = round(calc_load / area, 1)

        results.append(
            DesignDaySizing(
                zone_name=zone_name,
                calculated_load_w=round(calc_load, 1) if calc_load is not None else None,
                user_load_w=round(user_load, 1) if user_load is not None else None,
                load_w_per_m2=load_per_m2,
                design_day=cols.get("Design Day Name"),
                peak_timestamp=cols.get("Date/Time Of Peak {TIMESTAMP}"),
            )
        )

    results.sort(key=lambda d: d.user_load_w or d.calculated_load_w or 0, reverse=True)
    return results


def _safe_float(val: str | None) -> float | None:
    if val is None:
        return None
    try:
        return float(val)
    except (ValueError, TypeError):
        return None


# ---------------------------------------------------------------------------
# QA flags
# ---------------------------------------------------------------------------


def _generate_flags(  # noqa: C901
    cooling: FacilityPeakSummary,
    heating: FacilityPeakSummary,
    sizing_cooling: list[DesignDaySizing],
    sizing_heating: list[DesignDaySizing],
    total_area: float,
) -> list[PeakLoadFlag]:
    """Generate QA/QC flags based on the analysis.

    Facility-level flags concern no single object; a zone outlier flag names its zone (``ZonePeakLoad.object``).
    """
    flags = _FlagList()

    for label, summary in (("Cooling", cooling), ("Heating", heating)):
        if not summary.available:
            flags.append(f"{label} peak decomposition unavailable: {summary.unavailable_reason}")

    # --- Peak timing checks ---
    cooling_hour = _parse_hour(cooling.peak_timestamp)
    if cooling_hour is not None and not (12 <= cooling_hour <= 20):
        flags.append(
            f"Cooling peak at hour {cooling_hour} - expected mid-to-late afternoon (12-20). "
            "Check schedules and internal gains."
        )

    heating_hour = _parse_hour(heating.peak_timestamp)
    if heating_hour is not None and (10 <= heating_hour <= 16):
        flags.append(
            f"Heating peak at hour {heating_hour} — expected early morning or evening. "
            "Check solar gains and setpoint schedules."
        )

    # --- Component dominance (cooling) ---
    for comp in cooling.components:
        if comp.percent is not None and comp.percent > 40 and "Solar" in comp.name:
            flags.append(
                f"Solar/windows contribute {comp.percent:.0f}% of cooling peak — verify SHGC, window area, and shading."
            )
        if comp.percent is not None and comp.percent > 50 and "Infiltration" in comp.name:
            flags.append(
                f"Infiltration contributes {comp.percent:.0f}% of cooling peak — verify ACH and outdoor air rates."
            )
        if comp.percent is not None and comp.percent > 40 and comp.name == "Equipment":
            flags.append(
                f"Equipment contributes {comp.percent:.0f}% of cooling peak — verify plug load density and schedules."
            )

    # --- Magnitude benchmarks (W/m²) ---
    if cooling.peak_w_per_m2 is not None:
        if cooling.peak_w_per_m2 > 300:
            flags.append(
                f"Cooling peak {cooling.peak_w_per_m2:.0f} W/m² is very high (>300) — "
                "check for unit errors or excessive loads."
            )
        elif cooling.peak_w_per_m2 < 20:
            flags.append(
                f"Cooling peak {cooling.peak_w_per_m2:.0f} W/m² is unusually low (<20) — "
                "verify the model has cooling loads."
            )

    if heating.peak_w_per_m2 is not None:
        if heating.peak_w_per_m2 > 200:
            flags.append(
                f"Heating peak {heating.peak_w_per_m2:.0f} W/m² is very high (>200) — "
                "check envelope assumptions and infiltration."
            )
        elif heating.peak_w_per_m2 < 5:
            flags.append(
                f"Heating peak {heating.peak_w_per_m2:.0f} W/m² is unusually low (<5) — "
                "verify the model has heating loads."
            )

    # --- Design-day vs annual discrepancy ---
    if sizing_cooling and cooling.peak_w is not None and cooling.peak_w > 0:
        total_sizing_clg = sum(d.user_load_w or d.calculated_load_w or 0 for d in sizing_cooling)
        if total_sizing_clg > 0:
            ratio = cooling.peak_w / total_sizing_clg
            if ratio > 1.3:
                flags.append(
                    f"Annual cooling peak is {ratio:.1f}x the design-day sizing — "
                    "design days may not capture worst conditions."
                )
            elif ratio < 0.5:
                flags.append(
                    f"Annual cooling peak is only {ratio:.1f}x the design-day sizing — "
                    "equipment may be significantly oversized."
                )

    # --- Zone-level outliers ---
    if cooling.zones:
        zone_peaks = [z.peak_w_per_m2 for z in cooling.zones if z.peak_w_per_m2 is not None]
        if zone_peaks:
            mean_peak = sum(zone_peaks) / len(zone_peaks)
            for z in cooling.zones[:5]:
                if z.peak_w_per_m2 is not None and z.peak_w_per_m2 > mean_peak * 2.5:
                    flags.append(
                        f"Zone '{z.zone_name}' cooling peak {z.peak_w_per_m2:.0f} W/m² is "
                        f">{2.5:.0f}x the mean — check zone inputs.",
                        [z.object] if z.object is not None else [],
                    )

    return flags.items


class _FlagList:
    """Collects flags with the objects each concerns."""

    def __init__(self) -> None:
        self.items: list[PeakLoadFlag] = []

    def append(self, text: str, objects: list[ObjectKey] | None = None) -> None:
        self.items.append(PeakLoadFlag(flag=text, affected_objects=objects or []))


def _attach_zone_objects(summaries: list[FacilityPeakSummary]) -> None:
    """Set each zone row's ``object`` to the model's Zone of that name, in the model's spelling."""
    doc = get_state().document
    if doc is None or "Zone" not in doc:
        return
    zones = {zone.name.upper(): zone.name for zone in doc["Zone"]}
    for summary in summaries:
        for row in summary.zones:
            name = zones.get(row.zone_name.upper())
            if name is not None:
                row.object = ObjectKey(object_type="Zone", name=name)


def _parse_hour(timestamp: str | None) -> int | None:
    """Extract hour from EnergyPlus timestamp like '23-AUG-19:10'."""
    if not timestamp:
        return None
    match = re.search(r"(\d{1,2}):(\d{2})", timestamp)
    if match:
        return int(match.group(1))
    return None


# ---------------------------------------------------------------------------
# Public analysis function (shared by tool and resource)
# ---------------------------------------------------------------------------


def build_peak_load_analysis() -> PeakLoadAnalysisResult:
    """Run the full peak load QA/QC analysis on the current simulation."""
    state = get_state()
    result = state.require_simulation_result()

    with _open_sql(result) as sql:
        zone_areas = _get_zone_areas(sql)
        total_area = _facility_total_area_m2(zone_areas)

        cooling = _parse_peak_components(sql, "Peak Cooling Sensible Heat Gain Components", zone_areas)
        heating = _parse_peak_components(sql, "Peak Heating Sensible Heat Gain Components", zone_areas)

        sizing_cooling = _parse_sizing(sql, "Zone Sensible Cooling", zone_areas)
        sizing_heating = _parse_sizing(sql, "Zone Sensible Heating", zone_areas)

    if model_graph_enabled():
        _attach_zone_objects([cooling, heating])
    flag_details = _generate_flags(cooling, heating, sizing_cooling, sizing_heating, total_area)

    return PeakLoadAnalysisResult(
        cooling=cooling,
        heating=heating,
        sizing_cooling=sizing_cooling,
        sizing_heating=sizing_heating,
        total_floor_area_m2=round(total_area, 2),
        flags=[f.flag for f in flag_details],
        flag_details=flag_details,
    )


def pre_feature_output_schema() -> dict[str, Any]:
    """The output schema ``analyze_peak_loads`` listed before the model-knowledge-graph feature.

    The feature added ``flag_details`` and each zone row's ``object``, and made the listed schema
    compact to pay for them. A server built with the feature switched off (``idfkit_mcp.feature``)
    lists the full schema without the two fields, which is what FastMCP derived from the return type
    before them.
    """
    from fastmcp.tools.function_parsing import ParsedFunction
    from fastmcp.utilities.json_schema import dereference_refs

    def returns_analysis() -> PeakLoadAnalysisResult: ...

    parsed = ParsedFunction.from_function(returns_analysis).output_schema
    if parsed is None:  # pragma: no cover - a Pydantic return type always has a schema
        msg = "PeakLoadAnalysisResult has no output schema"
        raise RuntimeError(msg)
    schema = dereference_refs(parsed)
    properties: dict[str, Any] = schema["properties"]
    del properties["flag_details"]
    for side in ("cooling", "heating"):
        del properties[side]["properties"]["zones"]["items"]["properties"]["object"]
    return schema


# ---------------------------------------------------------------------------
# MCP tool
# ---------------------------------------------------------------------------


@tool(
    annotations=_READ_ONLY,
    # Compact like the graph tools' (R-12): the full schema inlines ZonePeakLoad twice and cost about
    # 1,150 listing tokens; docs/tools/simulation.md gives the full shape.
    output_schema=compact_output_schema(PeakLoadAnalysisResult),
    meta={
        "ui": app_config_to_meta_dict(
            AppConfig(
                resourceUri="ui://idfkit/peak-loads-viewer.html",
                prefersBorder=False,
            )
        )
    },
)
def analyze_peak_loads() -> PeakLoadAnalysisResult:
    """Analyze peak heating and cooling loads for QA/QC.

    Decomposes facility and zone-level peaks into components (solar, people,
    lighting, equipment, infiltration, envelope) and flags potential issues
    such as unusual peak timing, excessive loads, or component dominance.

    Requires a completed simulation with SQL output and the
    SensibleHeatGainSummary and HVACSizingSummary reports. The decomposition
    needs a weather-file run period; after a design-day-only run, cooling and
    heating report available=false and only the sizing loads are populated.
    """
    return build_peak_load_analysis()


@resource(
    "ui://idfkit/peak-loads-viewer.html",
    name="peak_loads_viewer",
    title="Peak Load Viewer",
    description="Interactive peak load QA/QC viewer for heating and cooling load breakdowns.",
    meta=app_resource_meta(resource_domains=["https://unpkg.com"], subdomain="peak-loads-viewer"),
)
def peak_loads_viewer_html() -> str:
    """Return the self-contained peak load viewer HTML."""
    return PEAK_LOADS_VIEWER_HTML
