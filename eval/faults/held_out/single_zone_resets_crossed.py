"""Held-out results fault: two single-zone systems whose supply air resets watch each other's zone.

**Source.** No published report; written from practice. In buildings this is the crossed thermostat: two units,
each wired to the sensor in the other's room. In a model it comes from renaming. A
``SetpointManager:SingleZone:Reheat`` names its setpoint node, which belongs to the system, and three things that
belong to the zone: the control zone, the zone air node and the zone inlet node. When two copied systems are
renamed, or their zones are, the zone-side names of the two managers end up exchanged. Every name still resolves,
so EnergyPlus has nothing to report. Each unit then supplies its own zone at the temperature the other zone asks
for.

**Inject.** The first ``SetpointManager:SingleZone:Reheat`` (by name) whose setpoint node is on an air loop that
serves its control zone, and the next such manager on another air loop, exchange their control zone, zone node and
zone inlet node. Their setpoint nodes are unchanged. The simulation completes with no new severe error. On
RefBldgFullServiceRestaurantNew2004 one of the two zones then stays more than 1 K under its heating setpoint for
23 hours of the winter design day (2 hours in the unmodified model), and over a Chicago year the occupied hours
under the heating setpoint go from 0 to 103. The prompt names no zone: which of the two ends up cold depends on
their loads. The fault is not for every pair of systems: on RefBldgSmallOfficeNew2004 the exchange makes the warmup
days fail to converge (a severe error), which is why that model does not carry the fault's tag.

**Verify.** For each of the two setpoint nodes: at least one single-zone setpoint manager (Reheat, Heating or
Cooling) sets it, and every one that does names a control zone that the node's air loop serves, with that zone's
own air node and one of its inlet nodes. Exchanging the fields back passes; so does replacing the two managers by
new ones under other names. Correcting the zone names alone does not, nor does correcting one manager. A result
whose simulation failed is never a fix.

**Repair scope.** The managers ``verify`` accepts: a repair may replace them.

Held out: written on 2026-12-02 by an author who had not read idfkit.hvac, the server's topology and integrity tools, or the designed faults.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from eval.model import FaultType, InjectedFault, ObjectKey
from eval.support import (
    air_loop_entries,
    check_result_if_given,
    expand_nodes,
    key_of,
    prompts_template,
    same,
    sorted_objects,
    text,
    zone_connections,
    zone_inlet_nodes,
    zones_served_by_air_loop,
)

if TYPE_CHECKING:
    from idfkit import IDFObject
    from idfkit.document import AnyIDFDocument
    from idfkit.simulation.result import SimulationResult

MANAGER = "SetpointManager:SingleZone:Reheat"
MANAGER_TYPES = (MANAGER, "SetpointManager:SingleZone:Heating", "SetpointManager:SingleZone:Cooling")
ZONE_FIELDS = ("control_zone_name", "zone_node_name", "zone_inlet_node_name")
SETPOINT_FIELD = "setpoint_node_or_nodelist_name"
SEPARATOR = "\n"


def _loop_of_node(doc: AnyIDFDocument, node: str) -> IDFObject | None:
    """The air loop one of whose branch components has ``node`` as its inlet or outlet."""
    for loop in sorted_objects(doc, "AirLoopHVAC"):
        if any(same(node, entry.inlet) or same(node, entry.outlet) for _, entry in air_loop_entries(doc, loop)):
            return loop
    return None


def _loop_of_manager(doc: AnyIDFDocument, manager: IDFObject) -> IDFObject | None:
    nodes = expand_nodes(doc, text(manager, SETPOINT_FIELD))
    return _loop_of_node(doc, nodes[0]) if nodes else None


def _watches_own_zone(doc: AnyIDFDocument, manager: IDFObject) -> bool:
    """The manager's control zone is served by its setpoint node's loop, and its zone nodes are that zone's."""
    loop = _loop_of_manager(doc, manager)
    zone = text(manager, "control_zone_name")
    if loop is None or not any(same(zone, z) for z in zones_served_by_air_loop(doc, loop)):
        return False
    connections = zone_connections(doc, zone)
    return (
        connections is not None
        and same(text(manager, "zone_node_name"), text(connections, "zone_air_node_name"))
        and any(same(text(manager, "zone_inlet_node_name"), n) for n in zone_inlet_nodes(doc, zone))
    )


def inject(doc: AnyIDFDocument) -> InjectedFault:
    sound = [m for m in sorted_objects(doc, MANAGER) if _watches_own_zone(doc, m)]
    for manager in sound:
        loop = _loop_of_manager(doc, manager)
        if loop is None:
            continue
        for other in sound:
            other_loop = _loop_of_manager(doc, other)
            if other_loop is None or key_of(other_loop) == key_of(loop):
                continue
            mine = {f: text(manager, f) for f in ZONE_FIELDS}
            theirs = {f: text(other, f) for f in ZONE_FIELDS}
            if same(mine["control_zone_name"], theirs["control_zone_name"]):
                continue
            nodes = [expand_nodes(doc, text(m, SETPOINT_FIELD))[0] for m in (manager, other)]
            for field_name in ZONE_FIELDS:
                manager[field_name] = theirs[field_name]
                other[field_name] = mine[field_name]
            return InjectedFault(
                scope=[key_of(manager), key_of(other)],
                object_names=[manager.name, other.name, mine["control_zone_name"], theirs["control_zone_name"]],
                field_names=[*ZONE_FIELDS, "control_zone", "zone_node", "zone_inlet_node"],
                details={"setpoint_nodes": SEPARATOR.join(nodes)},
            )
    raise ValueError("no two air loops with a single-zone reheat setpoint manager each watching its own zone")


def _managers(doc: AnyIDFDocument, node: str) -> list[IDFObject]:
    """The single-zone setpoint managers that set ``node``."""
    return [
        manager
        for manager_type in MANAGER_TYPES
        for manager in sorted_objects(doc, manager_type)
        if any(same(node, n) for n in expand_nodes(doc, text(manager, SETPOINT_FIELD)))
    ]


def verify(doc: AnyIDFDocument, result: SimulationResult | None, injected: InjectedFault) -> bool:
    if not check_result_if_given(result):
        return False
    for node in injected.details["setpoint_nodes"].split(SEPARATOR):
        managers = _managers(doc, node)
        if not managers or not all(_watches_own_zone(doc, m) for m in managers):
            return False
    return True


def repair_scope(doc: AnyIDFDocument, injected: InjectedFault) -> set[ObjectKey]:
    nodes = injected.details["setpoint_nodes"].split(SEPARATOR)
    return {key_of(m) for node in nodes for m in _managers(doc, node) if _watches_own_zone(doc, m)}


FAULT = FaultType(
    id="single_zone_resets_crossed",
    layer="results",
    description="Two SetpointManager:SingleZone:Reheat objects carry each other's control zone and zone nodes.",
    held_out=True,
    independence="author_blind",
    applies_to=["single_zone_reset"],
    intended_tools=[],
    prompt_template=prompts_template("symptom.unmet_heating"),
    needs_energyplus=True,
    inject=inject,
    verify=verify,
    repair_scope=repair_scope,
)
