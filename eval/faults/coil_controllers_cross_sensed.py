"""Designed topology fault, silent: two air handlers' cooling-coil controllers sense each other's coil.

**Inject.** The first two air loops (by name) that each hold a water cooling coil whose ``Controller:WaterCoil``
(the one whose actuator node is the coil's water inlet) senses the coil's own air outlet have those two sensor
nodes exchanged. Each chilled-water valve now answers to the air temperature of the other air handler. Every node
exists, is a water coil's air outlet and carries a setpoint, so EnergyPlus accepts the model.

**Symptom** (design-day run): one handler's valve runs away from its setpoint, its zones are not cooled, and the
facility's unmet cooling hours rise by most of a design day. EnergyPlus reports nothing about either controller.

**Verify** (structural, same in design-day and weather runs; a failed simulation is never a fix). Each of the two
coils is actuated by exactly one ``Controller:WaterCoil``; that controller senses the coil's air outlet or a node
downstream of it on the same branch; and the controller is in the controller list of the air loop holding the
coil. Exchanging the sensors back passes. So does exchanging the actuators and the controller-list entries
instead, which leaves each controller on the other handler, consistently.

**Connection check.** ``idfkit.hvac.check_topology`` reports no finding for this fault (idfkit 1.3.0).
"""

from __future__ import annotations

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
)

if TYPE_CHECKING:
    from idfkit import IDFObject
    from idfkit.document import AnyIDFDocument
    from idfkit.simulation.result import SimulationResult

SYMPTOM = "symptom.unmet_cooling"
CONTROLLER = "Controller:WaterCoil"
SENSOR = "sensor_node_name"
ACTUATOR = "actuator_node_name"


def _actuating(doc: AnyIDFDocument, coil: IDFObject) -> list[IDFObject]:
    inlet = text(coil, "water_inlet_node_name")
    return [c for c in sorted_objects(doc, CONTROLLER) if inlet and same(text(c, ACTUATOR), inlet)]


def _candidate(doc: AnyIDFDocument, loop: IDFObject) -> tuple[IDFObject, IDFObject] | None:
    """The last water cooling coil on the loop's branches with its single controller sensing the coil outlet."""
    found: tuple[IDFObject, IDFObject] | None = None
    for branch in air_loop_branches(doc, loop):
        for entry in branch_entries(branch):
            coil = find(doc, entry.object_type, entry.name)
            if coil is None or not any(same(entry.object_type, t) for t in WATER_COOLING_COILS):
                continue
            controllers = _actuating(doc, coil)
            if len(controllers) == 1 and same(text(controllers[0], SENSOR), text(coil, "air_outlet_node_name")):
                found = (coil, controllers[0])
    return found


def _listed(doc: AnyIDFDocument, loop: IDFObject, controller: IDFObject) -> bool:
    listing = find(doc, "AirLoopHVAC:ControllerList", text(loop, "controller_list_name"))
    if listing is None:
        return False
    return any(isinstance(v, str) and same(v, controller.name) for v in listing.data.values())


def inject(doc: AnyIDFDocument) -> InjectedFault:
    picked: list[tuple[IDFObject, IDFObject, IDFObject]] = []
    for loop in sorted_objects(doc, "AirLoopHVAC"):
        candidate = _candidate(doc, loop)
        if candidate is not None and _listed(doc, loop, candidate[1]):
            picked.append((loop, *candidate))
        if len(picked) == 2:
            break
    if len(picked) < 2:
        raise ValueError("fewer than two air loops with a water cooling coil controlled at its own outlet")
    (loop_a, coil_a, ctrl_a), (loop_b, coil_b, ctrl_b) = picked
    node_a, node_b = text(ctrl_a, SENSOR), text(ctrl_b, SENSOR)
    ctrl_a[SENSOR], ctrl_b[SENSOR] = node_b, node_a
    scope = [key_of(ctrl_a), key_of(ctrl_b)]
    for loop in (loop_a, loop_b):
        scope.append(ObjectKey("AirLoopHVAC:ControllerList", text(loop, "controller_list_name")))
    return InjectedFault(
        scope=scope,
        object_names=[ctrl_a.name, ctrl_b.name, coil_a.name, coil_b.name, node_a, node_b, loop_a.name, loop_b.name],
        field_names=[SENSOR, ACTUATOR],
        details={
            "coil_a_type": coil_a.obj_type,
            "coil_a": coil_a.name,
            "coil_b_type": coil_b.obj_type,
            "coil_b": coil_b.name,
            "controller_a": ctrl_a.name,
            "controller_b": ctrl_b.name,
            "node_a": node_a,
            "node_b": node_b,
        },
    )


def _coil_controlled(doc: AnyIDFDocument, coil_type: str, coil_name: str) -> bool:
    coil = find(doc, coil_type, coil_name)
    if coil is None:
        return False
    controllers = _actuating(doc, coil)
    if len(controllers) != 1:
        return False
    sensor = text(controllers[0], SENSOR)
    for loop in sorted_objects(doc, "AirLoopHVAC"):
        for branch in air_loop_branches(doc, loop):
            entries = branch_entries(branch)
            index = next((i for i, e in enumerate(entries) if e.is_(coil_type, coil_name)), None)
            if index is None:
                continue
            downstream = [e.outlet for e in entries[index:]]
            return any(same(sensor, n) for n in downstream) and _listed(doc, loop, controllers[0])
    return False


def verify(doc: AnyIDFDocument, result: SimulationResult | None, injected: InjectedFault) -> bool:
    d = injected.details
    if not check_result_if_given(result):
        return False
    return _coil_controlled(doc, d["coil_a_type"], d["coil_a"]) and _coil_controlled(doc, d["coil_b_type"], d["coil_b"])


FAULT = FaultType(
    id="coil_controllers_cross_sensed",
    layer="topology",
    description="Two air handlers' cooling-coil controllers each sense the other handler's coil outlet.",
    held_out=False,
    applies_to=["large_water_coil"],
    intended_tools=["get_object_neighbourhood", "trace_hvac", "get_hvac_topology"],
    prompt_template=prompts_template(SYMPTOM),
    needs_energyplus=False,
    inject=inject,
    verify=verify,
)
