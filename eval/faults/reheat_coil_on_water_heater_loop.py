"""Designed topology fault, silent: a zone reheat coil piped to the service water heater's loop.

**Inject.** The hot-water reheat coil of the zone with the largest floor area (ties: by name), among single-duct
terminals whose ``Coil:Heating:Water`` sits on a demand branch of a boiler loop, has its branch moved to the
demand side of the first water-heater loop without a boiler: removed from the boiler loop's demand ``BranchList``,
splitter and mixer, and added to the other loop's (before its outlet branch). Nothing dangles and the water is hot
enough to heat the zone, so EnergyPlus accepts the model and the zone holds its setpoint.

**Symptom** (design-day run): the reheat load lands on the water heater, so the water-systems end use (measured
from its meters over the design days) is well over one and a half times the unmodified model's. EnergyPlus reports
nothing about the coil, the branch or the loops. The symptom is strong only where service water heating is small
beside one zone's reheat; the fault is tagged for those models alone.

**Verify** (structural, same in design-day and weather runs; a failed simulation is never a fix). The coil is on a
demand branch of a loop with a boiler on its supply side, that side's splitter and mixer both name the branch, and
no other plant loop side lists the branch in its branch list, splitter or mixer. Where the branch sits in the
list does not matter.

**Connection check.** ``idfkit.hvac.check_topology`` reports no finding for this fault (idfkit 1.3.0).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from eval.model import FaultType, InjectedFault
from eval.silent import zone_floor_area
from eval.support import (
    PlantSide,
    check_result_if_given,
    find,
    has_field,
    is_boiler,
    items,
    key_of,
    loops_with_supply,
    plant_side,
    plant_sides,
    prompts_template,
    reheat_coil,
    same,
    set_items,
    side_branch_names,
    side_connectors,
    side_of_component,
    zone_terminals,
)

if TYPE_CHECKING:
    from idfkit import IDFObject
    from idfkit.document import AnyIDFDocument
    from idfkit.simulation.result import SimulationResult

SYMPTOM = "symptom.water_heating_energy_high"
COIL = "Coil:Heating:Water"


def _is_water_heater(obj_type: str) -> bool:
    return obj_type.casefold().startswith("waterheater:")


def _without(obj: IDFObject, wrapper: str, key: str, name: str) -> list[dict[str, Any]]:
    return [i for i in items(obj, wrapper) if not same(str(i.get(key) or ""), name)]


def _parts(doc: AnyIDFDocument, side: PlantSide) -> tuple[IDFObject, IDFObject, IDFObject] | None:
    branch_list = find(doc, "BranchList", side.branch_list)
    conn = side_connectors(doc, side)
    if branch_list is None or conn.splitter is None or conn.mixer is None:
        return None
    return branch_list, conn.splitter, conn.mixer


def inject(doc: AnyIDFDocument) -> InjectedFault:
    boiler_loops = {name.casefold() for name in loops_with_supply(doc, is_boiler)}
    targets = [n for n in loops_with_supply(doc, _is_water_heater) if n.casefold() not in boiler_loops]
    target = next((s for s in (plant_side(doc, n, "demand") for n in targets) if s and _parts(doc, s)), None)
    candidates: list[tuple[float, str, IDFObject, PlantSide, IDFObject]] = []
    for zt in zone_terminals(doc):
        coil = reheat_coil(doc, zt.terminal) if has_field(zt.terminal, "reheat_coil_name") else None
        located = side_of_component(doc, COIL, coil.name) if coil is not None and same(coil.obj_type, COIL) else None
        if coil is None or located is None:
            continue
        side, branch = located
        inner = side_branch_names(doc, side)[1:-1]
        on_boiler_demand = side.side == "demand" and side.loop_name.casefold() in boiler_loops
        if on_boiler_demand and _parts(doc, side) is not None and any(same(n, branch.name) for n in inner):
            candidates.append((zone_floor_area(doc, zt.zone), zt.zone, coil, side, branch))
    if target is None or not candidates:
        raise ValueError("no zone reheat coil on a boiler loop, or no water-heater loop to move it to")
    _, zone, coil, source, branch = max(candidates, key=lambda c: (c[0], c[1].casefold()))
    source_parts, target_parts = _parts(doc, source), _parts(doc, target)
    assert source_parts is not None and target_parts is not None  # noqa: S101
    s_list, s_split, s_mix = source_parts
    t_list, t_split, t_mix = target_parts
    set_items(s_list, "branches", _without(s_list, "branches", "branch_name", branch.name))
    set_items(s_split, "branches", _without(s_split, "branches", "outlet_branch_name", branch.name))
    set_items(s_mix, "branches", _without(s_mix, "branches", "inlet_branch_name", branch.name))
    t_items = items(t_list, "branches")
    set_items(t_list, "branches", [*t_items[:-1], {"branch_name": branch.name}, t_items[-1]])
    set_items(t_split, "branches", [*items(t_split, "branches"), {"outlet_branch_name": branch.name}])
    set_items(t_mix, "branches", [*items(t_mix, "branches"), {"inlet_branch_name": branch.name}])
    return InjectedFault(
        scope=[key_of(o) for o in (s_list, s_split, s_mix, t_list, t_split, t_mix)],
        object_names=[coil.name, branch.name, s_list.name, t_list.name, source.loop_name, target.loop_name, zone],
        field_names=["branch_name", "outlet_branch_name", "inlet_branch_name"],
        details={"coil": coil.name, "branch": branch.name, "loop": source.loop_name, "moved_to": target.loop_name},
    )


def verify(doc: AnyIDFDocument, result: SimulationResult | None, injected: InjectedFault) -> bool:
    d = injected.details
    if not check_result_if_given(result):
        return False
    located = side_of_component(doc, COIL, d["coil"])
    if located is None:
        return False
    side, branch = located
    boiler_loops = {name.casefold() for name in loops_with_supply(doc, is_boiler)}
    if side.side != "demand" or side.loop_name.casefold() not in boiler_loops:
        return False
    conn = side_connectors(doc, side)
    if not any(same(n, branch.name) for n in conn.splitter_outlets()):
        return False
    if not any(same(n, branch.name) for n in conn.mixer_inlets()):
        return False
    for other in plant_sides(doc):
        if other == side:
            continue
        other_conn = side_connectors(doc, other)
        listed = [*side_branch_names(doc, other), *other_conn.splitter_outlets(), *other_conn.mixer_inlets()]
        if any(same(n, branch.name) for n in listed):
            return False
    return True


FAULT = FaultType(
    id="reheat_coil_on_water_heater_loop",
    layer="topology",
    description="A zone reheat coil's branch is on the service water heater's loop instead of the boiler loop.",
    held_out=False,
    applies_to=["large_shw_reheat"],
    intended_tools=["trace_hvac", "get_hvac_topology", "get_object_results"],
    prompt_template=prompts_template(SYMPTOM),
    needs_energyplus=False,
    inject=inject,
    verify=verify,
)
