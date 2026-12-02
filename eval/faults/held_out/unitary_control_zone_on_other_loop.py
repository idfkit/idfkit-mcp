"""Held-out topology fault: a packaged unitary system whose controlling zone is a zone another system serves.

**Source.** No published report; written from practice. Rooftop units are modelled by copying one complete system
and renaming the copy: air loop, branch, nodes, fan, coils, supply path and return path. The unitary object's
"Controlling Zone or Thermostat Location" is a plain zone name in the middle of a long object and survives the
renaming. The model then holds a unit that conditions one zone while taking its orders from the thermostat of the
zone the original serves.

**Inject.** The first packaged unitary object (by type, then name) on an air loop branch whose controlling zone
that loop serves has the field replaced by a zone the loop does not serve: the controlling zone of the next such
unit on another loop. ``AirLoopHVAC:UnitarySystem`` is left out, because EnergyPlus 26.2 does not stop on it. For
the other unitary types EnergyPlus reports "Did not find correct AirLoopHVAC. Specified Controlling Zone or
Thermostat Location = ..." and stops.

**Verify** (structural). The air loop still has a packaged unitary object on its branches, and the controlling zone
of every such object is a zone the loop supplies. Restoring the zone passes; so does replacing the unit by a new
object under another name with the right zone, or any other zone the loop serves when it serves several.

Held out: written on 2026-12-02 by an author who had not read idfkit.hvac, the server's topology and integrity tools, or the designed faults.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from eval.model import FaultType, InjectedFault
from eval.support import (
    air_loop_entries,
    find,
    key_of,
    prompts_template,
    same,
    sorted_objects,
    text,
    zones_served_by_air_loop,
)

if TYPE_CHECKING:
    from idfkit import IDFObject
    from idfkit.document import AnyIDFDocument
    from idfkit.simulation.result import SimulationResult

UNIT_TYPES = (
    "AirLoopHVAC:Unitary:Furnace:HeatCool",
    "AirLoopHVAC:Unitary:Furnace:HeatOnly",
    "AirLoopHVAC:UnitaryHeatCool",
    "AirLoopHVAC:UnitaryHeatOnly",
    "AirLoopHVAC:UnitaryHeatPump:AirToAir",
)
FIELD = "controlling_zone_or_thermostat_location"


def _units(doc: AnyIDFDocument, loop: IDFObject) -> list[IDFObject]:
    """The packaged unitary objects on an air loop's branches, in branch order."""
    found: list[IDFObject] = []
    for _, entry in air_loop_entries(doc, loop):
        if any(same(entry.object_type, t) for t in UNIT_TYPES):
            unit = find(doc, entry.object_type, entry.name)
            if unit is not None:
                found.append(unit)
    return found


def _sound(doc: AnyIDFDocument) -> list[tuple[IDFObject, IDFObject]]:
    """``(unit, loop)`` for every unit controlled by a zone its own loop serves: by unit type, then unit name."""
    pairs: list[tuple[IDFObject, IDFObject]] = []
    for loop in sorted_objects(doc, "AirLoopHVAC"):
        served = zones_served_by_air_loop(doc, loop)
        for unit in _units(doc, loop):
            if any(same(text(unit, FIELD), zone) for zone in served):
                pairs.append((unit, loop))
    return sorted(pairs, key=lambda pair: (pair[0].obj_type.casefold(), pair[0].name.casefold()))


def inject(doc: AnyIDFDocument) -> InjectedFault:
    pairs = _sound(doc)
    for unit, loop in pairs:
        served = zones_served_by_air_loop(doc, loop)
        for other, other_loop in pairs:
            foreign = text(other, FIELD)
            if key_of(other_loop) == key_of(loop) or any(same(foreign, zone) for zone in served):
                continue
            original = text(unit, FIELD)
            unit[FIELD] = foreign
            return InjectedFault(
                scope=[key_of(unit)],
                object_names=[unit.name, loop.name, original, foreign],
                field_names=[FIELD, "controlling_zone", "thermostat_location"],
                details={"loop": loop.name, "unit_type": unit.obj_type, "unit": unit.name, "original": original},
            )
    raise ValueError("no two air loops with a packaged unitary object each controlled by a zone it serves")


def verify(doc: AnyIDFDocument, result: SimulationResult | None, injected: InjectedFault) -> bool:
    loop = find(doc, "AirLoopHVAC", injected.details["loop"])
    if loop is None:
        return False
    units = _units(doc, loop)
    served = zones_served_by_air_loop(doc, loop)
    return bool(units) and all(any(same(text(unit, FIELD), zone) for zone in served) for unit in units)


FAULT = FaultType(
    id="unitary_control_zone_on_other_loop",
    layer="topology",
    description="A packaged unitary system's controlling zone is a zone served by a different air loop.",
    held_out=True,
    independence="author_blind",
    applies_to=["unitary_per_zone"],
    intended_tools=[],
    prompt_template=prompts_template("symptom.simulation_fails"),
    needs_energyplus=False,
    inject=inject,
    verify=verify,
)
