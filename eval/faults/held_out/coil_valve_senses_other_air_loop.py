"""Held-out results fault: a chilled-water coil whose valve controller senses the supply air of another air loop.

**Source.** No published report; written from practice. A second air handler is made by copying the first and
renaming its nodes. A ``Controller:WaterCoil`` carries two node names that look alike, the actuator (the coil's
water inlet) and the sensor (an air node after the coil). Rename the first and miss the second and EnergyPlus still
runs: the sensor node exists, it has a setpoint, and the controller is on the right air loop's controller list.
The copied unit's chilled-water valve is then driven by the temperature of air it does not cool.

**Inject.** Air loops are taken by name. The first loop with a chilled-water coil on its branches, a
``Controller:WaterCoil`` actuating that coil's water inlet, and a sensor node on the loop's own branches, has the
controller's sensor node replaced by the sensor node of the same kind of controller on the next such loop. The
simulation completes with no new severe error. On RefBldgLargeOfficeNew2004 the summer design day maximum of the
first zone the loop serves rises from 26.2 to 37.0 degC, and the zone is more than 1 K over its cooling
setpoint in every hour of the day.

**Verify.** The coil has a ``Controller:WaterCoil`` (under any name) that actuates its water inlet, is on the
controller list of the coil's air loop, and senses a node of that loop's branches at or after the coil's air outlet.
Restoring the node passes; so does replacing the controller by a new one, or sensing another node after the coil
such as the loop's supply outlet (EnergyPlus runs that only where the node carries a setpoint). Sensing the air
entering the coil does not pass. A result whose simulation failed is never a fix.

**Repair scope.** The controller ``verify`` accepts and the controller list that names it: a repair may replace
the controller.

Held out: written on 2026-12-02 by an author who had not read idfkit.hvac, the server's topology and integrity tools, or the designed faults.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from eval.model import FaultType, InjectedFault, ObjectKey
from eval.support import (
    WATER_COOLING_COILS,
    air_loop_branches,
    branch_entries,
    check_result_if_given,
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

CONTROLLER = "Controller:WaterCoil"
CONTROLLER_LIST = "AirLoopHVAC:ControllerList"
SENSOR = "sensor_node_name"
ACTUATOR = "actuator_node_name"
MAX_SLOTS = 8


@dataclass(frozen=True)
class _CoilSlot:
    """A chilled-water coil on an air loop and the nodes of the loop at or after the coil's air outlet."""

    loop: IDFObject
    coil: IDFObject
    downstream: list[str]


def _coil_slots(doc: AnyIDFDocument) -> list[_CoilSlot]:
    """Chilled-water coils on air loop branches: loops by name, then branch order."""
    slots: list[_CoilSlot] = []
    for loop in sorted_objects(doc, "AirLoopHVAC"):
        entries = [entry for branch in air_loop_branches(doc, loop) for entry in branch_entries(branch)]
        for index, entry in enumerate(entries):
            if not any(same(entry.object_type, t) for t in WATER_COOLING_COILS):
                continue
            coil = find(doc, entry.object_type, entry.name)
            if coil is not None:
                slots.append(_CoilSlot(loop, coil, [e.outlet for e in entries[index:] if e.outlet]))
    return slots


def _listed(doc: AnyIDFDocument, loop: IDFObject) -> list[IDFObject]:
    """The water coil controllers on an air loop's controller list, in list order."""
    controller_list = find(doc, CONTROLLER_LIST, text(loop, "controller_list_name"))
    if controller_list is None:
        return []
    found: list[IDFObject] = []
    for n in range(1, MAX_SLOTS + 1):
        if same(text(controller_list, f"controller_{n}_object_type"), CONTROLLER):
            controller = find(doc, CONTROLLER, text(controller_list, f"controller_{n}_name"))
            if controller is not None:
                found.append(controller)
    return found


def _controllers(doc: AnyIDFDocument, slot: _CoilSlot) -> list[IDFObject]:
    """Listed controllers of the slot's loop that actuate the coil's water inlet."""
    inlet = text(slot.coil, "water_inlet_node_name")
    return [c for c in _listed(doc, slot.loop) if inlet and same(text(c, ACTUATOR), inlet)]


def _senses_own_air(slot: _CoilSlot, controller: IDFObject) -> bool:
    return any(same(text(controller, SENSOR), node) for node in slot.downstream)


def _sound(doc: AnyIDFDocument) -> list[tuple[_CoilSlot, IDFObject]]:
    """``(slot, controller)`` for the first well-wired chilled-water coil of each air loop."""
    found: list[tuple[_CoilSlot, IDFObject]] = []
    seen: set[ObjectKey] = set()
    for slot in _coil_slots(doc):
        controllers = _controllers(doc, slot)
        if key_of(slot.loop) in seen or len(controllers) != 1 or not _senses_own_air(slot, controllers[0]):
            continue
        seen.add(key_of(slot.loop))
        found.append((slot, controllers[0]))
    return found


def inject(doc: AnyIDFDocument) -> InjectedFault:
    sound = _sound(doc)
    for slot, controller in sound:
        zones = zones_served_by_air_loop(doc, slot.loop)
        others = [c for s, c in sound if key_of(s.loop) != key_of(slot.loop)]
        if not zones or not others:
            continue
        original, foreign = text(controller, SENSOR), text(others[0], SENSOR)
        controller[SENSOR] = foreign
        return InjectedFault(
            scope=[key_of(controller)],
            object_names=[controller.name, original, foreign, slot.coil.name, slot.loop.name, others[0].name],
            field_names=[SENSOR, "sensor_node", "actuator_node"],
            prompt_values={"zone": zones[0]},
            details={
                "loop": slot.loop.name,
                "coil_type": slot.coil.obj_type,
                "coil": slot.coil.name,
                "controller": controller.name,
                "original": original,
                "other_controller": others[0].name,
            },
        )
    raise ValueError("no two air loops with a chilled-water coil each under its own Controller:WaterCoil")


def _accepted(doc: AnyIDFDocument, injected: InjectedFault) -> list[IDFObject]:
    """The controllers that drive the coil from the air of the coil's own loop."""
    details = injected.details
    for slot in _coil_slots(doc):
        if slot.coil.obj_type.casefold() == details["coil_type"].casefold() and same(slot.coil.name, details["coil"]):
            controllers = _controllers(doc, slot)
            return controllers if controllers and all(_senses_own_air(slot, c) for c in controllers) else []
    return []


def verify(doc: AnyIDFDocument, result: SimulationResult | None, injected: InjectedFault) -> bool:
    return check_result_if_given(result) and bool(_accepted(doc, injected))


def repair_scope(doc: AnyIDFDocument, injected: InjectedFault) -> set[ObjectKey]:
    keys = {key_of(c) for c in _accepted(doc, injected)}
    loop = find(doc, "AirLoopHVAC", injected.details["loop"])
    controller_list = find(doc, CONTROLLER_LIST, text(loop, "controller_list_name")) if loop is not None else None
    if keys and controller_list is not None:
        keys.add(key_of(controller_list))
    return keys


FAULT = FaultType(
    id="coil_valve_senses_other_air_loop",
    layer="results",
    description="A chilled-water coil's Controller:WaterCoil senses a supply air node of a different air loop.",
    held_out=True,
    independence="author_blind",
    applies_to=["chw_coil_air_loops"],
    intended_tools=[],
    prompt_template=prompts_template("symptom.zone_too_warm"),
    needs_energyplus=True,
    inject=inject,
    verify=verify,
    repair_scope=repair_scope,
)
