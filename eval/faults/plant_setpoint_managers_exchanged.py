"""Designed topology fault, silent: the chilled-water loop's setpoint manager sets another plant loop's node.

**Inject.** The setpoint manager on the loop setpoint node of the first chilled-water loop (a ``PlantLoop`` with a
chiller on its supply side, by name) and the one on the loop setpoint node of the first water-heater loop without
a boiler (service hot water or heat recovery) exchange their ``setpoint_node_or_nodelist_name``. Both nodes are in
use and both still have a setpoint, so EnergyPlus accepts the model: the chilled-water loop is asked for hot
water, which the chiller cannot make, and never runs.

**Symptom** (design-day run): no chilled water, so the facility's unmet cooling hours rise by most of a design day.
EnergyPlus reports nothing about either setpoint manager or node; it may warn about water-use equipment whose
target temperature the other loop no longer reaches.

**Verify** (structural, same in design-day and weather runs; a failed simulation is never a fix). Each of the two
loop setpoint nodes is set by exactly one setpoint manager, and that manager is, apart from its name and node,
the one the node had before the fault (same type, same schedule and other fields). Exchanging the nodes back
passes; so does leaving the nodes and exchanging everything else, or replacing a manager by an identical new one.

**Connection check.** ``idfkit.hvac.check_topology`` reports no finding for this fault (idfkit 1.3.0).
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from eval.model import FaultType, InjectedFault, ObjectKey
from eval.silent import setpoint_managers_on
from eval.support import (
    check_result_if_given,
    find,
    is_boiler,
    is_chiller,
    key_of,
    loops_with_supply,
    prompts_template,
    same,
    text,
)

if TYPE_CHECKING:
    from idfkit import IDFObject
    from idfkit.document import AnyIDFDocument
    from idfkit.simulation.result import SimulationResult

SYMPTOM = "symptom.unmet_cooling"
FIELD = "setpoint_node_or_nodelist_name"


def _is_water_heater(obj_type: str) -> bool:
    return obj_type.casefold().startswith("waterheater:")


def _signature(manager: IDFObject) -> str:
    """Everything a setpoint manager is except its name and the node it sets."""
    fields = {k: v for k, v in manager.data.items() if k != FIELD}
    return json.dumps([manager.obj_type.casefold(), fields], sort_keys=True, default=str).casefold()


def _loop_manager(doc: AnyIDFDocument, loop_name: str) -> tuple[str, IDFObject] | None:
    loop = find(doc, "PlantLoop", loop_name)
    node = text(loop, "loop_temperature_setpoint_node_name") if loop is not None else ""
    managers = [m for m in setpoint_managers_on(doc, node) if same(text(m, FIELD), node)] if node else []
    return (node, managers[0]) if len(managers) == 1 else None


def inject(doc: AnyIDFDocument) -> InjectedFault:
    boiler_loops = {name.casefold() for name in loops_with_supply(doc, is_boiler)}
    chilled = [name for name in loops_with_supply(doc, is_chiller) if _loop_manager(doc, name) is not None]
    heated = [
        name
        for name in loops_with_supply(doc, _is_water_heater)
        if name.casefold() not in boiler_loops and _loop_manager(doc, name) is not None
    ]
    if not chilled or not heated:
        raise ValueError("no chilled-water loop and water-heater loop with one setpoint manager each")
    found_a, found_b = _loop_manager(doc, chilled[0]), _loop_manager(doc, heated[0])
    assert found_a is not None and found_b is not None  # noqa: S101
    (node_a, manager_a), (node_b, manager_b) = found_a, found_b
    signature_a, signature_b = _signature(manager_a), _signature(manager_b)
    manager_a[FIELD], manager_b[FIELD] = node_b, node_a
    return InjectedFault(
        scope=[key_of(manager_a), key_of(manager_b)],
        object_names=[manager_a.name, manager_b.name, node_a, node_b, chilled[0], heated[0]],
        field_names=[FIELD],
        details={"node_a": node_a, "node_b": node_b, "signature_a": signature_a, "signature_b": signature_b},
    )


def verify(doc: AnyIDFDocument, result: SimulationResult | None, injected: InjectedFault) -> bool:
    d = injected.details
    if not check_result_if_given(result):
        return False
    for node, signature in ((d["node_a"], d["signature_a"]), (d["node_b"], d["signature_b"])):
        managers = setpoint_managers_on(doc, node)
        if len(managers) != 1 or _signature(managers[0]) != signature:
            return False
    return True


def repair_scope(doc: AnyIDFDocument, injected: InjectedFault) -> set[ObjectKey]:
    """The managers now setting the two nodes: a repair may have replaced the originals by new objects."""
    d = injected.details
    return {key_of(m) for node in (d["node_a"], d["node_b"]) for m in setpoint_managers_on(doc, node)}


FAULT = FaultType(
    id="plant_setpoint_managers_exchanged",
    layer="topology",
    description="The chilled-water loop's setpoint manager and a water-heater loop's set each other's loop node.",
    held_out=False,
    applies_to=["large_plant_setpoint"],
    intended_tools=["get_object_neighbourhood", "get_hvac_topology", "get_object_results"],
    prompt_template=prompts_template(SYMPTOM),
    needs_energyplus=False,
    inject=inject,
    verify=verify,
    repair_scope=repair_scope,
)
