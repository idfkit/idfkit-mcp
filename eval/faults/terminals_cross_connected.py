"""Designed topology fault, silent: two zones' air terminals deliver their air to each other's zone.

**Inject.** On the air loop with the most single-duct terminals (ties: first by name), the terminals of the
smallest and the largest zone by floor area (ties: by name) exchange outlet nodes: each terminal's
``air_outlet_node_name``, its reheat coil's air outlet and its air distribution unit's outlet now name the inlet
node of the other zone. Each unit stays in its own zone's equipment list, so each zone's thermostat drives the
damper and reheat coil that feed the other zone. The wiring is consistent and every node is a zone inlet, so
EnergyPlus accepts the model.

**Symptom** (design-day run): the two zones drift away from their setpoints in opposite directions, and the
facility's hours of setpoint not met (heating plus cooling) rise by most of a design day or more. EnergyPlus
reports nothing about the terminals or the nodes.

**Verify** (structural, same in design-day and weather runs; a failed simulation is never a fix). For both zones:
the zone's equipment list holds at least one air distribution unit, and every unit it holds delivers to an inlet
node of that zone, with the unit's outlet, its terminal's outlet and the reheat coil's outlet being one node. Both
original units are still in the equipment list of one of the two zones. Exchanging the outlets back passes; so
does exchanging the two zones' inlet nodes, or exchanging the two units between the equipment lists.

**Connection check.** ``idfkit.hvac.check_topology`` reports no finding for this fault (idfkit 1.3.0).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from eval.model import FaultType, InjectedFault, ObjectKey
from eval.silent import zone_floor_area
from eval.support import (
    ZoneTerminal,
    check_result_if_given,
    find,
    has_field,
    key_of,
    prompts_template,
    reheat_coil,
    same,
    sorted_objects,
    text,
    zone_connections,
    zone_equipment,
    zone_inlet_nodes,
    zone_terminals,
    zones_served_by_air_loop,
)

if TYPE_CHECKING:
    from idfkit import IDFObject
    from idfkit.document import AnyIDFDocument
    from idfkit.simulation.result import SimulationResult

SYMPTOM = "symptom.unmet_setpoints"
ADU = "ZoneHVAC:AirDistributionUnit"
TERMINAL_OUT = "air_outlet_node_name"
ADU_OUT = "air_distribution_unit_outlet_node_name"


def _coil(doc: AnyIDFDocument, terminal: IDFObject) -> IDFObject | None:
    return reheat_coil(doc, terminal) if has_field(terminal, "reheat_coil_name") else None


def _eligible(doc: AnyIDFDocument, zt: ZoneTerminal) -> bool:
    outlet = text(zt.terminal, TERMINAL_OUT)
    if not zt.terminal.obj_type.casefold().startswith("airterminal:singleduct:") or not outlet:
        return False
    coil = _coil(doc, zt.terminal)
    if coil is not None and not same(text(coil, "air_outlet_node_name"), outlet):
        return False
    return same(text(zt.adu, ADU_OUT), outlet) and any(same(n, outlet) for n in zone_inlet_nodes(doc, zt.zone))


def _zone_scope(doc: AnyIDFDocument, zone: str) -> list[ObjectKey]:
    conn = zone_connections(doc, zone)
    if conn is None:
        return []
    keys = [key_of(conn), ObjectKey("ZoneHVAC:EquipmentList", text(conn, "zone_conditioning_equipment_list_name"))]
    inlet_list = find(doc, "NodeList", text(conn, "zone_air_inlet_node_or_nodelist_name"))
    if inlet_list is not None:
        keys.append(key_of(inlet_list))
    return keys


def inject(doc: AnyIDFDocument) -> InjectedFault:
    terminals = [zt for zt in zone_terminals(doc) if _eligible(doc, zt)]
    best: list[ZoneTerminal] = []
    for loop in sorted_objects(doc, "AirLoopHVAC"):
        served = {z.casefold() for z in zones_served_by_air_loop(doc, loop)}
        on_loop = [zt for zt in terminals if zt.zone.casefold() in served]
        if len({zt.zone.casefold() for zt in on_loop}) >= 2 and len(on_loop) > len(best):
            best = on_loop
    if not best:
        raise ValueError("no air loop with two single-duct terminals delivering straight to their zones")
    ordered = sorted(best, key=lambda zt: (zone_floor_area(doc, zt.zone), zt.zone.casefold()))
    a, b = ordered[0], next(zt for zt in reversed(ordered) if not same(zt.zone, ordered[0].zone))
    node_a, node_b = text(a.terminal, TERMINAL_OUT), text(b.terminal, TERMINAL_OUT)
    scope: list[ObjectKey] = []
    names = [node_a, node_b]
    for zt, new_node in ((a, node_b), (b, node_a)):
        coil = _coil(doc, zt.terminal)
        zt.terminal[TERMINAL_OUT] = new_node
        zt.adu[ADU_OUT] = new_node
        scope += [key_of(zt.terminal), key_of(zt.adu)]
        names += [zt.terminal.name, zt.adu.name]
        if coil is not None:
            coil["air_outlet_node_name"] = new_node
            scope.append(key_of(coil))
            names.append(coil.name)
        scope += _zone_scope(doc, zt.zone)
        names.append(zt.zone)
    return InjectedFault(
        scope=scope,
        object_names=names,
        field_names=[TERMINAL_OUT, ADU_OUT],
        details={"zone_a": a.zone, "zone_b": b.zone, "adu_a": a.adu.name, "adu_b": b.adu.name},
    )


def _zone_served(doc: AnyIDFDocument, zone: str) -> list[IDFObject] | None:
    """The air distribution units in the zone's equipment list when each delivers to the zone; else ``None``."""
    inlets = zone_inlet_nodes(doc, zone)
    units = [e for e in zone_equipment(doc, zone) if same(e.obj_type, ADU)]
    for unit in units:
        outlet = text(unit, ADU_OUT)
        terminal = find(doc, text(unit, "air_terminal_object_type"), text(unit, "air_terminal_name"))
        if terminal is None or not outlet or not any(same(n, outlet) for n in inlets):
            return None
        if has_field(terminal, TERMINAL_OUT) and not same(text(terminal, TERMINAL_OUT), outlet):
            return None
        coil = _coil(doc, terminal)
        if coil is not None and not same(text(coil, "air_outlet_node_name"), outlet):
            return None
    return units or None


def verify(doc: AnyIDFDocument, result: SimulationResult | None, injected: InjectedFault) -> bool:
    d = injected.details
    if not check_result_if_given(result):
        return False
    served_a, served_b = _zone_served(doc, d["zone_a"]), _zone_served(doc, d["zone_b"])
    if served_a is None or served_b is None:
        return False
    listed = {unit.name.casefold() for unit in (*served_a, *served_b)}
    return {d["adu_a"].casefold(), d["adu_b"].casefold()} <= listed


FAULT = FaultType(
    id="terminals_cross_connected",
    layer="topology",
    description="Two zones' air terminals are cross-connected: each delivers to the other zone's inlet node.",
    held_out=False,
    applies_to=["large_vav_reheat"],
    intended_tools=["trace_hvac", "get_object_neighbourhood", "rename_node", "get_object_results"],
    prompt_template=prompts_template(SYMPTOM),
    needs_energyplus=False,
    inject=inject,
    verify=verify,
)
