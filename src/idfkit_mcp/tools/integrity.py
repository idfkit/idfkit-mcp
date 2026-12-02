"""Domain-level model integrity checks (pre-simulation QA)."""

from __future__ import annotations

import logging
from collections.abc import Callable

from fastmcp.tools import tool
from idfkit.document import AnyIDFDocument
from idfkit.hvac import check_topology
from mcp.types import ToolAnnotations

from idfkit_mcp.feature import model_graph_enabled
from idfkit_mcp.models import IntegrityIssue, ModelIntegrityResult
from idfkit_mcp.state import get_state

logger = logging.getLogger(__name__)

_READ_ONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)

# EnergyPlus schedule object types that are top-level (directly referenced by loads/controls).
# Week and day sub-schedules are internal and intentionally excluded.
_SCHEDULE_TYPES = (
    "Schedule:Compact",
    "Schedule:Constant",
    "Schedule:Year",
    "Schedule:File",
)

# Required singleton control objects — every simulation-ready model needs these.
_REQUIRED_CONTROLS = (
    "Version",
    "Building",
    "Timestep",
    "RunPeriod",
    "SimulationControl",
)

# The checks read fields through typed objects, so pyright reports a misspelled field or one some
# supported release lacks. A field every release requires reads as its value, never None, and
# raises MissingRequiredFieldError when a hand-written or validate=False model leaves it blank.
# This tool exists to inspect such models, so each check first asks obj.get(field), which returns
# None instead of raising, and skips the object as it did before; validate_model reports the gap.


def _check_zones_with_no_surfaces(doc: AnyIDFDocument) -> list[IntegrityIssue]:
    """Every Zone must have at least one BuildingSurface:Detailed."""
    issues: list[IntegrityIssue] = []
    if "Zone" not in doc:
        return issues

    # Collect zone names referenced by surfaces
    surface_zones: set[str] = set()
    if "BuildingSurface:Detailed" in doc:
        for surface in doc["BuildingSurface:Detailed"]:
            if surface.get("zone_name") is not None:
                surface_zones.add(surface.zone_name.lower())

    for zone in doc["Zone"]:
        if zone.name.lower() not in surface_zones:
            issues.append(
                IntegrityIssue(
                    severity="error",
                    category="geometry",
                    object_type="Zone",
                    object_name=zone.name,
                    message=f"Zone '{zone.name}' has no BuildingSurface:Detailed surfaces.",
                )
            )
    return issues


def _check_required_controls(doc: AnyIDFDocument) -> list[IntegrityIssue]:
    """Required singleton control objects must be present."""
    issues: list[IntegrityIssue] = []
    for obj_type in _REQUIRED_CONTROLS:
        if obj_type not in doc or len(doc.get_collection(obj_type)) == 0:
            issues.append(
                IntegrityIssue(
                    severity="error",
                    category="controls",
                    object_type=obj_type,
                    object_name=None,
                    message=f"Required object '{obj_type}' is missing from the model.",
                )
            )
    return issues


def _check_orphan_schedules(doc: AnyIDFDocument) -> list[IntegrityIssue]:
    """Schedules defined but not referenced by any other object."""
    issues: list[IntegrityIssue] = []
    for sched_type in _SCHEDULE_TYPES:
        if sched_type not in doc:
            continue
        for sched in doc.get_collection(sched_type):
            if not sched.name:
                continue
            if not doc.references.is_referenced(sched.name):
                issues.append(
                    IntegrityIssue(
                        severity="warning",
                        category="schedules",
                        object_type=sched_type,
                        object_name=sched.name,
                        message=f"Schedule '{sched.name}' is defined but not referenced by any object.",
                    )
                )
    return issues


def _check_surface_boundary_mismatches(doc: AnyIDFDocument) -> list[IntegrityIssue]:
    """Surfaces with outside_boundary_condition='Surface' must have a valid, reciprocal partner."""
    issues: list[IntegrityIssue] = []
    if "BuildingSurface:Detailed" not in doc:
        return issues

    collection = doc["BuildingSurface:Detailed"]
    for surface in collection:
        # Choices read in the schema's spelling whatever case the file used.
        if surface.get("outside_boundary_condition") is None or surface.outside_boundary_condition != "Surface":
            continue
        partner_name = surface.outside_boundary_condition_object or ""
        if not partner_name:
            issues.append(
                IntegrityIssue(
                    severity="error",
                    category="geometry",
                    object_type="BuildingSurface:Detailed",
                    object_name=surface.name,
                    message=(
                        f"Surface '{surface.name}' has outside_boundary_condition='Surface' "
                        "but outside_boundary_condition_object is not set."
                    ),
                )
            )
            continue
        partner = collection.get(partner_name)
        if partner is None:
            issues.append(
                IntegrityIssue(
                    severity="error",
                    category="geometry",
                    object_type="BuildingSurface:Detailed",
                    object_name=surface.name,
                    message=(
                        f"Surface '{surface.name}' references partner '{partner_name}' "
                        "which does not exist in BuildingSurface:Detailed."
                    ),
                )
            )
            continue
        # Check reciprocal reference
        partner_obc_obj = partner.outside_boundary_condition_object or ""
        if partner_obc_obj.lower() != surface.name.lower():
            issues.append(
                IntegrityIssue(
                    severity="error",
                    category="geometry",
                    object_type="BuildingSurface:Detailed",
                    object_name=surface.name,
                    message=(
                        f"Surface '{surface.name}' and partner '{partner_name}' "
                        "do not have reciprocal outside_boundary_condition_object references."
                    ),
                )
            )
    return issues


def _check_fenestration_hosts(doc: AnyIDFDocument) -> list[IntegrityIssue]:
    """FenestrationSurface:Detailed must reference an existing BuildingSurface:Detailed."""
    issues: list[IntegrityIssue] = []
    if "FenestrationSurface:Detailed" not in doc:
        return issues
    surface_names: set[str] = set()
    if "BuildingSurface:Detailed" in doc:
        surface_names = {s.name.lower() for s in doc["BuildingSurface:Detailed"]}
    for fen in doc["FenestrationSurface:Detailed"]:
        if fen.get("building_surface_name") is None:
            continue
        host = fen.building_surface_name
        if host.lower() not in surface_names:
            issues.append(
                IntegrityIssue(
                    severity="error",
                    category="geometry",
                    object_type="FenestrationSurface:Detailed",
                    object_name=fen.name,
                    message=(
                        f"FenestrationSurface '{fen.name}' references host surface '{host}' "
                        "which does not exist in BuildingSurface:Detailed."
                    ),
                )
            )
    return issues


def _check_hvac_zone_references(doc: AnyIDFDocument) -> list[IntegrityIssue]:
    """ZoneHVAC:EquipmentConnections zone_name must reference an existing Zone."""
    issues: list[IntegrityIssue] = []
    if "ZoneHVAC:EquipmentConnections" not in doc:
        return issues
    zone_names: set[str] = set()
    if "Zone" in doc:
        zone_names = {z.name.lower() for z in doc["Zone"]}
    for conn in doc["ZoneHVAC:EquipmentConnections"]:
        if conn.get("zone_name") is None:
            continue
        zn = conn.zone_name
        if zn.lower() not in zone_names:
            issues.append(
                IntegrityIssue(
                    severity="error",
                    category="hvac",
                    object_type="ZoneHVAC:EquipmentConnections",
                    object_name=conn.name or zn,
                    message=f"ZoneHVAC:EquipmentConnections for zone '{zn}' references a zone that does not exist.",
                )
            )
    return issues


_TOPOLOGY_LISTED = 50
"""Topology findings listed one by one; the rest are grouped by code with a count."""


def _check_hvac_topology(doc: AnyIDFDocument) -> list[IntegrityIssue]:
    """Static HVAC connection checks (idfkit.hvac): branch mismatches, unconnected nodes, coverage."""
    findings = check_topology(doc)
    issues: list[IntegrityIssue] = []
    for f in findings[:_TOPOLOGY_LISTED]:
        first = f.objects[0] if f.objects else None
        issues.append(
            IntegrityIssue(
                severity=f.severity,
                category="hvac_topology",
                object_type=first.object_type if first is not None else None,
                object_name=first.name if first is not None else None,
                message=f"[{f.code}] {f.message}",
            )
        )
    rest: dict[tuple[str, str], int] = {}
    for f in findings[_TOPOLOGY_LISTED:]:
        rest[f.code, f.severity] = rest.get((f.code, f.severity), 0) + 1
    for (code, severity), count in rest.items():
        issues.append(
            IntegrityIssue(
                severity=severity,
                category="hvac_topology",
                message=f"[{code}] {count} more findings of this code, not listed. Use trace_hvac on an object to see its own.",
            )
        )
    return issues


_DESCRIPTION = """\
Domain-level pre-simulation QA — catches issues schema validation cannot.

Runs {count} checks against the loaded model:
- Zones with no BuildingSurface:Detailed surfaces
- Missing required simulation control objects (Version, Building, Timestep, RunPeriod, SimulationControl)
- Orphan schedules (defined but not referenced by any object)
- Surface boundary condition mismatches (non-reciprocal 'Surface' pairs)
- Fenestration surfaces referencing non-existent host surfaces
- ZoneHVAC:EquipmentConnections referencing non-existent zones
{topology}
Use this after validate_model and before run_simulation. A model can pass
validate_model but still fail these checks.

Preconditions: model loaded.
Side effects: none — read-only."""

_TOPOLOGY_DESCRIPTION = """\
- HVAC connections (category "hvac_topology", message prefixed with the code): T010/T011 branch
  nodes that do not match or connect; T001-T003 an inlet, zone inlet or zone exhaust left open;
  T004 a control node no flow passes; T030 a branch outlet nothing takes; T012 a branch missing
  from its BranchList; T013 a coil or boiler on the wrong plant side; T090/T091 not checked.
  Beyond 50, grouped by code.
"""


def integrity_description(*, hvac_topology: bool) -> str:
    """The tool description of ``check_model_integrity``, with or without its HVAC topology group.

    The group belongs to the model-knowledge-graph feature; a server built with the feature switched
    off (``idfkit_mcp.feature``) lists the description without it, as before the feature.
    """
    if hvac_topology:
        return _DESCRIPTION.format(count="seven", topology=_TOPOLOGY_DESCRIPTION)
    return _DESCRIPTION.format(count="six", topology="")


@tool(annotations=_READ_ONLY, description=integrity_description(hvac_topology=True))
def check_model_integrity() -> ModelIntegrityResult:
    """Run the domain-level checks; ``integrity_description`` is the description agents read."""
    state = get_state()
    doc = state.require_model()

    checks: list[tuple[str, Callable[[AnyIDFDocument], list[IntegrityIssue]]]] = [
        ("zones_with_no_surfaces", _check_zones_with_no_surfaces),
        ("required_simulation_controls", _check_required_controls),
        ("orphan_schedules", _check_orphan_schedules),
        ("surface_boundary_mismatches", _check_surface_boundary_mismatches),
        ("fenestration_host_check", _check_fenestration_hosts),
        ("hvac_zone_references", _check_hvac_zone_references),
    ]
    if model_graph_enabled():
        checks.append(("hvac_topology", _check_hvac_topology))

    all_issues: list[IntegrityIssue] = []
    checks_run: list[str] = []

    for name, fn in checks:
        checks_run.append(name)
        try:
            all_issues.extend(fn(doc))
        except Exception:
            logger.exception("Integrity check '%s' failed unexpectedly", name)

    error_count = sum(1 for i in all_issues if i.severity == "error")
    warning_count = sum(1 for i in all_issues if i.severity == "warning")

    logger.info(
        "check_model_integrity: %d errors, %d warnings across %d checks",
        error_count,
        warning_count,
        len(checks_run),
    )

    return ModelIntegrityResult(
        passed=error_count == 0,
        error_count=error_count,
        warning_count=warning_count,
        issues=all_issues,
        checks_run=checks_run,
    )
