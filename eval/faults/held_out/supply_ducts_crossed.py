"""Held-out results fault: two single-zone systems whose supply ducts are crossed.

**Source.** No published report; written from practice, and familiar from buildings, where two rooftop units end
up ducted to each other's rooms. In a model it happens when the node names of two copied systems are renamed in
bulk: the outlet of each ``AirLoopHVAC:ZoneSplitter`` is one of a pair with the inlet of a zone's terminal, and a
rename that reaches one end of each pair but not the other crosses the two systems. Each loop still has one inlet
and one outlet and every node is used exactly twice, so EnergyPlus accepts the model. Each unit then supplies the
other unit's zone while its controls, and its return air, still belong to its own.

**Inject.** Air loops are taken by name. The first two loops that each serve exactly one zone through a
``AirLoopHVAC:ZoneSplitter`` with one outlet, each under a ``SetpointManager:SingleZone:Reheat`` that watches
that zone, have the outlet nodes of their zone splitters exchanged. Loops with a packaged unitary object that names
a controlling zone are skipped: EnergyPlus stops on those ("Did not find correct AirLoopHVAC"), which is a
different symptom. The simulation completes with no new severe error. EnergyPlus 26.2 adds warnings about the air
flow of a DX coil of one of the two systems; none names a splitter or a node that was changed. On
RefBldgFullServiceRestaurantNew2004 one of the two zones stays more than 1 K under its heating setpoint for all 24
hours of the winter design day (2 hours in the unmodified model), and over a Chicago year the occupied hours under
the heating setpoint go from 0 to 250. The prompt names no zone: which of the two zones ends up cold depends on
their loads.

**Verify.** Each of the two loops supplies exactly one zone, the two zones are the original two, and each loop is
consistent with the zone it supplies: its return path collects that zone's return air, and every single-zone
setpoint manager on its supply side watches that zone. Exchanging the splitter outlets back passes; so does
exchanging the inlet nodes of the two terminals instead, and so does keeping the crossed ducts and moving the
return paths and the setpoint managers across with them. A result whose simulation failed is never a fix.

**Repair scope.** The zone splitters, zone mixers, terminals and single-zone setpoint managers of the two loops:
the three repairs change different ones.

Held out: written on 2026-12-02 by an author who had not read idfkit.hvac, the server's topology and integrity tools, or the designed faults.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from eval.model import FaultType, InjectedFault, ObjectKey
from eval.support import (
    air_loop_entries,
    check_result_if_given,
    expand_nodes,
    find,
    item_values,
    key_of,
    objects_of_types,
    prompts_template,
    same,
    sorted_objects,
    text,
    zone_connections,
    zone_terminals,
    zones_served_by_air_loop,
)

if TYPE_CHECKING:
    from idfkit import IDFObject
    from idfkit.document import AnyIDFDocument
    from idfkit.simulation.result import SimulationResult

SPLITTER = "AirLoopHVAC:ZoneSplitter"
MIXER = "AirLoopHVAC:ZoneMixer"
PLENUM = "AirLoopHVAC:ReturnPlenum"
MANAGER = "SetpointManager:SingleZone:Reheat"
MANAGER_PREFIX = "setpointmanager:singlezone:"
CONTROLLING_ZONE_FIELD = "controlling_zone_or_thermostat_location"
SEPARATOR = "\n"


def _splitter(doc: AnyIDFDocument, loop: IDFObject) -> IDFObject | None:
    """The zone splitter fed by the loop's demand-side inlet, when it has exactly one outlet."""
    inlets = {n.casefold() for n in expand_nodes(doc, text(loop, "demand_side_inlet_node_names"))}
    for splitter in sorted_objects(doc, SPLITTER):
        if text(splitter, "inlet_node_name").casefold() in inlets:
            return splitter if len(item_values(splitter, "nodes", "outlet_node_name")) == 1 else None
    return None


def _returning_zones(doc: AnyIDFDocument, loop: IDFObject) -> list[str]:
    """Zones (sorted) whose return air reaches the loop's demand-side outlet through zone mixers and plenums."""
    wanted = {text(loop, "demand_side_outlet_node_name").casefold()}
    parts = [*sorted_objects(doc, MIXER), *sorted_objects(doc, PLENUM)]
    grown = True
    while grown:
        grown = False
        for part in parts:
            if text(part, "outlet_node_name").casefold() in wanted:
                for node in item_values(part, "nodes", "inlet_node_name"):
                    if node.casefold() not in wanted:
                        wanted.add(node.casefold())
                        grown = True
    zones: list[str] = []
    for zone in sorted_objects(doc, "Zone"):
        connections = zone_connections(doc, zone.name)
        returns = expand_nodes(doc, text(connections, "zone_return_air_node_or_nodelist_name")) if connections else []
        if any(n.casefold() in wanted for n in returns):
            zones.append(zone.name)
    return zones


def _managers(doc: AnyIDFDocument, loop: IDFObject) -> list[IDFObject]:
    """Single-zone setpoint managers whose setpoint node is on the loop's branches."""
    nodes = {n.casefold() for _, e in air_loop_entries(doc, loop) for n in (e.inlet, e.outlet) if n}
    return [
        manager
        for manager in objects_of_types(doc, lambda t: t.casefold().startswith(MANAGER_PREFIX))
        if any(n.casefold() in nodes for n in expand_nodes(doc, text(manager, "setpoint_node_or_nodelist_name")))
    ]


def _consistent_zone(doc: AnyIDFDocument, loop: IDFObject) -> str | None:
    """The one zone the loop supplies, when its return path and its setpoint managers agree; else ``None``."""
    served = zones_served_by_air_loop(doc, loop)
    if len(served) != 1:
        return None
    zone = served[0]
    returning = _returning_zones(doc, loop)
    if len(returning) != 1 or not same(returning[0], zone):
        return None
    if not all(same(text(m, "control_zone_name"), zone) for m in _managers(doc, loop)):
        return None
    return zone


def _eligible(doc: AnyIDFDocument) -> list[tuple[IDFObject, IDFObject, str]]:
    """``(loop, splitter, zone)`` for the loops the fault can cross, by loop name."""
    found: list[tuple[IDFObject, IDFObject, str]] = []
    for loop in sorted_objects(doc, "AirLoopHVAC"):
        splitter, zone = _splitter(doc, loop), _consistent_zone(doc, loop)
        if splitter is None or zone is None:
            continue
        if not any(same(m.obj_type, MANAGER) for m in _managers(doc, loop)):
            continue
        components = [find(doc, e.object_type, e.name) for _, e in air_loop_entries(doc, loop)]
        if any(c is not None and text(c, CONTROLLING_ZONE_FIELD) for c in components):
            continue
        found.append((loop, splitter, zone))
    return found


def inject(doc: AnyIDFDocument) -> InjectedFault:
    eligible = _eligible(doc)
    if len(eligible) < 2:
        raise ValueError("no two single-zone air loops under single-zone reheat setpoint managers")
    (loop_a, splitter_a, zone_a), (loop_b, splitter_b, zone_b) = eligible[0], eligible[1]
    node_a = item_values(splitter_a, "nodes", "outlet_node_name")[0]
    node_b = item_values(splitter_b, "nodes", "outlet_node_name")[0]
    splitter_a["nodes"] = [{"outlet_node_name": node_b}]
    splitter_b["nodes"] = [{"outlet_node_name": node_a}]
    return InjectedFault(
        scope=[key_of(splitter_a), key_of(splitter_b)],
        object_names=[splitter_a.name, splitter_b.name, node_a, node_b, loop_a.name, loop_b.name, zone_a, zone_b],
        field_names=["outlet_node_name", "outlet_node", "inlet_node_name"],
        details={"loops": SEPARATOR.join([loop_a.name, loop_b.name]), "zones": SEPARATOR.join([zone_a, zone_b])},
    )


def _loops(doc: AnyIDFDocument, injected: InjectedFault) -> list[IDFObject]:
    loops = [find(doc, "AirLoopHVAC", name) for name in injected.details["loops"].split(SEPARATOR)]
    return [loop for loop in loops if loop is not None]


def verify(doc: AnyIDFDocument, result: SimulationResult | None, injected: InjectedFault) -> bool:
    if not check_result_if_given(result):
        return False
    loops = _loops(doc, injected)
    zones = [_consistent_zone(doc, loop) for loop in loops]
    wanted = {z.casefold() for z in injected.details["zones"].split(SEPARATOR)}
    return len(loops) == 2 and {z.casefold() for z in zones if z is not None} == wanted


def repair_scope(doc: AnyIDFDocument, injected: InjectedFault) -> set[ObjectKey]:
    keys: set[ObjectKey] = set()
    zones = {z.casefold() for z in injected.details["zones"].split(SEPARATOR)}
    for loop in _loops(doc, injected):
        keys.update(key_of(m) for m in _managers(doc, loop))
        inlets = {n.casefold() for n in expand_nodes(doc, text(loop, "demand_side_inlet_node_names"))}
        keys.update(key_of(s) for s in sorted_objects(doc, SPLITTER) if text(s, "inlet_node_name").casefold() in inlets)
        outlet = text(loop, "demand_side_outlet_node_name")
        keys.update(key_of(m) for m in sorted_objects(doc, MIXER) if same(text(m, "outlet_node_name"), outlet))
    keys.update(key_of(zt.terminal) for zt in zone_terminals(doc) if zt.zone.casefold() in zones)
    return keys


FAULT = FaultType(
    id="supply_ducts_crossed",
    layer="results",
    description="The zone splitters of two single-zone air loops feed each other's zone terminal.",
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
