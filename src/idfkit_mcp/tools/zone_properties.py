"""Zone properties tool — typed summary of zone geometry, surfaces, constructions, and HVAC."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Annotated, Literal

from fastmcp.tools import tool
from idfkit import IDFObject
from idfkit.document import AnyIDFDocument
from mcp.types import ToolAnnotations
from pydantic import Field

from idfkit_mcp.models import GetZonePropertiesResult, SurfaceTypeCounts, ZoneProperties
from idfkit_mcp.state import get_state

if TYPE_CHECKING:
    from idfkit.document import AnyBuildingSurfaceDetailed

logger = logging.getLogger(__name__)

_READ_ONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)

# Keyed by the schema's spelling, in which idfkit reads every choice whatever case the file used.
_SURFACE_TYPE_MAP: dict[Literal["Wall", "Floor", "Ceiling", "Roof"], str] = {
    "Wall": "walls",
    "Floor": "floors",
    "Ceiling": "ceilings",
    "Roof": "roofs",
}


def _zone_geometry(
    doc: AnyIDFDocument, zone_name: str, has_surfaces: bool
) -> tuple[float | None, float | None, float | None]:
    """Return (floor_area_m2, volume_m3, height_m) or (None, None, None) if no surfaces."""
    if not has_surfaces:
        return None, None, None
    try:
        from idfkit.geometry import calculate_zone_floor_area, calculate_zone_height, calculate_zone_volume

        area = calculate_zone_floor_area(doc, zone_name)
        vol = calculate_zone_volume(doc, zone_name)
        height = calculate_zone_height(doc, zone_name)
        return (
            round(area, 3) if area > 0 else None,
            round(vol, 3) if vol > 0 else None,
            round(height, 3) if height > 0 else None,
        )
    except Exception:
        logger.debug("Could not compute geometry for zone '%s'", zone_name, exc_info=True)
        return None, None, None


# Simplified heat-transfer surfaces name their type in the object type instead of a surface_type
# field. A zone built from them has no BuildingSurface:Detailed at all.
SIMPLE_SURFACE_TYPES: dict[str, str] = {
    "Wall:Detailed": "walls",
    "Wall:Exterior": "walls",
    "Wall:Adiabatic": "walls",
    "Wall:Underground": "walls",
    "Wall:Interzone": "walls",
    "RoofCeiling:Detailed": "roofs",
    "Roof": "roofs",
    "Ceiling:Adiabatic": "ceilings",
    "Ceiling:Interzone": "ceilings",
    "Floor:Detailed": "floors",
    "Floor:GroundContact": "floors",
    "Floor:Adiabatic": "floors",
    "Floor:Interzone": "floors",
}
"""Simplified surface object types, keyed to the surface_counts bucket each one fills."""

_SIMPLE_WINDOWS = frozenset({"Window", "GlazedDoor", "Window:Interzone", "GlazedDoor:Interzone"})
_SIMPLE_DOORS = frozenset({"Door", "Door:Interzone"})


def _in_zone(obj: IDFObject, zone_name: str) -> bool:
    """Whether *obj*'s own zone_name is *zone_name*.

    A surface also refers to a zone through its outside boundary condition object (an interzone
    wall names the zone next door), so a reference alone does not make it that zone's surface.
    """
    value = obj.data.get("zone_name")
    return isinstance(value, str) and value.casefold() == zone_name.casefold()


def _zone_simple_surfaces(refs: set[IDFObject], zone_name: str) -> list[IDFObject]:
    """The zone's simplified heat-transfer surfaces (Wall:Exterior, Floor:Detailed, Roof, ...)."""
    surfaces = (obj for obj in refs if obj.obj_type in SIMPLE_SURFACE_TYPES and _in_zone(obj, zone_name))
    return sorted(surfaces, key=lambda o: o.name)


def _zone_surfaces(doc: AnyIDFDocument, refs: set[IDFObject], zone_name: str) -> list[AnyBuildingSurfaceDetailed]:
    """The zone's own BuildingSurface:Detailed objects, typed as every EnergyPlus release declares them."""
    collection = doc["BuildingSurface:Detailed"]
    surfaces: list[AnyBuildingSurfaceDetailed] = []
    for obj in refs:
        if obj.obj_type != "BuildingSurface:Detailed" or not _in_zone(obj, zone_name):
            continue
        surface = collection.get(obj.name)
        if surface is not None:
            surfaces.append(surface)
    return surfaces


def _surface_counts(surfaces: list[AnyBuildingSurfaceDetailed], simple: list[IDFObject]) -> SurfaceTypeCounts:
    """Count a zone's surfaces by type; one with no surface type counts as other."""
    counts = SurfaceTypeCounts()
    for surface in surfaces:
        # surface_type is required, so reading it blank raises; get() returns None instead.
        has_type = surface.get("surface_type") is not None
        bucket = _SURFACE_TYPE_MAP.get(surface.surface_type, "other") if has_type else "other"
        setattr(counts, bucket, getattr(counts, bucket) + 1)
    for obj in simple:
        bucket = SIMPLE_SURFACE_TYPES[obj.obj_type]
        setattr(counts, bucket, getattr(counts, bucket) + 1)
    return counts


def _fenestration_counts(
    doc: AnyIDFDocument, surfaces: list[AnyBuildingSurfaceDetailed], simple: list[IDFObject]
) -> tuple[int, int]:
    """Count windows and doors hosted by a zone's surfaces, detailed or simplified."""
    collection = doc["FenestrationSurface:Detailed"]
    windows = doors = 0
    hosts = [surface.name for surface in surfaces] + [obj.name for obj in simple]
    for host in hosts:
        for obj in doc.get_referencing(host):
            if obj.obj_type in _SIMPLE_WINDOWS:
                windows += 1
                continue
            if obj.obj_type in _SIMPLE_DOORS:
                doors += 1
                continue
            if obj.obj_type != "FenestrationSurface:Detailed":
                continue
            fen = collection.get(obj.name)
            if fen is None:
                continue
            # A fenestration surface with no surface type counts as a window, as before.
            if fen.get("surface_type") is not None and fen.surface_type == "Door":
                doors += 1
            else:
                windows += 1
    return windows, doors


def _zone_constructions(surfaces: list[AnyBuildingSurfaceDetailed], simple: list[IDFObject]) -> list[str]:
    """Unique construction names used by a zone's surfaces, detailed or simplified."""
    names = {surface.construction_name for surface in surfaces if surface.construction_name}
    for obj in simple:
        value = obj.data.get("construction_name")
        if isinstance(value, str) and value:
            names.add(value)
    return sorted(names)


def _zone_schedules(refs: set[IDFObject]) -> list[str]:
    """Schedule names referenced by objects that themselves reference this zone."""
    schedules: set[str] = set()
    for obj in refs:
        for field, value in obj.data.items():
            if "schedule" in field and isinstance(value, str) and value:
                schedules.add(value)
    return sorted(schedules)


def _zone_hvac_connections(refs: set[IDFObject], zone_name: str) -> list[str]:
    """ZoneHVAC:EquipmentConnections names for this zone.

    Falls back to the zone_name field when the connection object itself is unnamed
    (which is valid in EnergyPlus — ZoneHVAC:EquipmentConnections may use the zone
    name as its implicit identifier).
    """
    results: list[str] = []
    for conn in refs:
        if conn.obj_type != "ZoneHVAC:EquipmentConnections":
            continue
        results.append(conn.name or zone_name)
    return results


def _zone_thermostats(refs: set[IDFObject]) -> list[str]:
    """Thermostat control names from ZoneControl:Thermostat for this zone."""
    return [obj.name for obj in refs if obj.obj_type == "ZoneControl:Thermostat" and obj.name]


def _build_zone_properties(doc: AnyIDFDocument, zone_name: str) -> ZoneProperties:
    """Build a ZoneProperties summary for one zone."""
    refs = doc.get_referencing(zone_name)
    surfaces = _zone_surfaces(doc, refs, zone_name)
    simple = _zone_simple_surfaces(refs, zone_name)
    counts = _surface_counts(surfaces, simple)
    # Geometry is computed from BuildingSurface:Detailed vertices only, so it stays None for a
    # zone built entirely from simplified surfaces.
    has_surfaces = len(surfaces) > 0
    windows, doors = _fenestration_counts(doc, surfaces, simple)
    counts.windows = windows
    counts.doors = doors

    area, vol, height = _zone_geometry(doc, zone_name, has_surfaces)

    return ZoneProperties(
        name=zone_name,
        floor_area_m2=area,
        volume_m3=vol,
        height_m=height,
        surface_counts=counts,
        constructions=_zone_constructions(surfaces, simple),
        schedules=_zone_schedules(refs),
        hvac_connections=_zone_hvac_connections(refs, zone_name),
        thermostats=_zone_thermostats(refs),
    )


@tool(annotations=_READ_ONLY)
def get_zone_properties(
    zone_name: Annotated[str | None, Field(description="Zone name. Omit for all zones.")] = None,
) -> GetZonePropertiesResult:
    """Typed summary of zone geometry, surfaces, constructions, schedules, and HVAC.

    Returns floor area, volume, ceiling height, surface counts by type (walls/floors/roofs/
    windows/doors), unique construction names, schedule names referenced by zone loads,
    HVAC equipment connection names, and thermostat control object names.

    Surface counts and constructions cover BuildingSurface:Detailed and the simplified surface
    objects (Wall:Exterior, Floor:Detailed, Roof, ...); window and door counts cover
    FenestrationSurface:Detailed and Window/Door/GlazedDoor. Geometry values (area, volume,
    height) are calculated from BuildingSurface:Detailed vertices only and are None when the
    zone has none. No surface areas, orientations, U-factors or internal loads are returned: for
    envelope metrics run a simulation and query the EnvelopeSummary and
    InputVerificationandResultsSummary reports; for loads list People, Lights and
    ElectricEquipment with include_all_fields=True.

    Preconditions: model loaded.
    Side effects: none — read-only.
    """
    state = get_state()
    doc = state.require_model()

    if zone_name is not None:
        if "Zone" not in doc or doc["Zone"].get(zone_name) is None:
            from fastmcp.exceptions import ToolError

            raise ToolError(f"Zone '{zone_name}' not found in the model.")
        zones = [_build_zone_properties(doc, zone_name)]
    else:
        if "Zone" not in doc:
            return GetZonePropertiesResult(zone_count=0, zones=[])
        zones = [_build_zone_properties(doc, z.name) for z in doc["Zone"]]

    logger.debug("get_zone_properties: returned %d zone(s)", len(zones))
    return GetZonePropertiesResult(zone_count=len(zones), zones=zones)
