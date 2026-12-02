"""Held-out topology fault: a plant loop's operation scheme dispatches the equipment list of another loop.

**Source.** No published report; written from practice. A plant is built by copying a working loop: the loop, its
``PlantEquipmentOperationSchemes``, the load-range scheme and the ``PlantEquipmentList`` are duplicated and renamed
one by one. The reference from the scheme's range to its list is the easiest of these to leave pointing at the
source loop, because every object still resolves: the list exists, its equipment exists, and nothing is orphaned by
name. EnergyPlus finds out only when it looks for the listed equipment on the loop's own branches.

**Inject.** The first plant loop (by name) whose first live load range dispatches equipment found on its own supply
side has that range pointed at an equipment list used by another plant loop (the first such list, by name, none of
whose equipment is on the first loop's supply side). The loop's own list is left in place, unreferenced.
EnergyPlus 26.2 reports "Plant Component ... was not found on plant loop" and "InitLoadDistribution: Equipment
specified for operation scheme not found on correct loop", and stops.

**Verify** (structural). On the loop whose scheme was changed, and on the loop the borrowed list belongs to, every
live range of every load-range scheme names a list whose equipment is all on that loop's own supply side, and
every piece of equipment either loop dispatched originally is dispatched by it again. Pointing the range back at the
loop's own list passes; so does a new list that names the equipment. Rewriting the borrowed list in place does not:
it takes the equipment away from the loop the list belongs to.

**Repair scope.** The operation-scheme holders of both loops with the schemes and equipment lists they reach.

Held out: written on 2026-12-02 by an author who had not read idfkit.hvac, the server's topology and integrity tools, or the designed faults.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from eval.model import FaultType, InjectedFault, ObjectKey
from eval.support import (
    find,
    item_values,
    key_of,
    numeric,
    plant_side,
    prompts_template,
    referenced_objects,
    side_component_types,
    sorted_objects,
    text,
)

if TYPE_CHECKING:
    from idfkit import IDFObject
    from idfkit.document import AnyIDFDocument
    from idfkit.simulation.result import SimulationResult

LOOP = "PlantLoop"
HOLDER = "PlantEquipmentOperationSchemes"
EQUIPMENT_LIST = "PlantEquipmentList"
HOLDER_FIELD = "plant_equipment_operation_scheme_name"
MAX_SLOTS = 20
SEPARATOR = "\n"


def _supply_names(doc: AnyIDFDocument, loop_name: str) -> set[str]:
    """Case-folded names of the components on a loop's supply-side branches."""
    side = plant_side(doc, loop_name, "supply")
    return set() if side is None else {e.name.casefold() for e in side_component_types(doc, side)}


def _range_slots(doc: AnyIDFDocument, loop_name: str) -> list[tuple[IDFObject, int]]:
    """``(scheme, n)`` for every live load range of every load-range scheme of a loop, in the loop's order."""
    loop = find(doc, LOOP, loop_name)
    holder = find(doc, HOLDER, text(loop, HOLDER_FIELD)) if loop is not None else None
    if holder is None:
        return []
    slots: list[tuple[IDFObject, int]] = []
    for s in range(1, MAX_SLOTS + 1):
        scheme = find(doc, text(holder, f"control_scheme_{s}_object_type"), text(holder, f"control_scheme_{s}_name"))
        if scheme is None:
            continue
        for n in range(1, MAX_SLOTS + 1):
            if not text(scheme, f"range_{n}_equipment_list_name"):
                continue
            lower, upper = (
                numeric(scheme, f"load_range_{n}_lower_limit"),
                numeric(scheme, f"load_range_{n}_upper_limit"),
            )
            if lower is not None and upper is not None and upper <= lower:
                continue
            slots.append((scheme, n))
    return slots


def _list_of(doc: AnyIDFDocument, scheme: IDFObject, n: int) -> IDFObject | None:
    return find(doc, EQUIPMENT_LIST, text(scheme, f"range_{n}_equipment_list_name"))


def _equipment(equipment_list: IDFObject | None) -> list[str]:
    return [] if equipment_list is None else item_values(equipment_list, "equipment", "equipment_name")


def _dispatched(doc: AnyIDFDocument, loop_name: str) -> set[str]:
    return {
        name.casefold() for scheme, n in _range_slots(doc, loop_name) for name in _equipment(_list_of(doc, scheme, n))
    }


def _loop_is_sound(doc: AnyIDFDocument, loop_name: str, original: str) -> bool:
    """Every live range names a list of the loop's own supply equipment, and ``original`` is dispatched again."""
    supply = _supply_names(doc, loop_name)
    slots = _range_slots(doc, loop_name)
    if not slots:
        return False
    for scheme, n in slots:
        names = _equipment(_list_of(doc, scheme, n))
        if not names or any(name.casefold() not in supply for name in names):
            return False
    wanted = {name for name in original.split(SEPARATOR) if name}
    return wanted <= _dispatched(doc, loop_name)


def _borrowed(doc: AnyIDFDocument, loop_name: str) -> tuple[IDFObject, str] | None:
    """The first list (by name) another loop dispatches that holds nothing of ``loop_name``'s supply side."""
    supply = _supply_names(doc, loop_name)
    found: dict[str, tuple[IDFObject, str]] = {}
    for other in sorted_objects(doc, LOOP):
        if other.name.casefold() == loop_name.casefold():
            continue
        for scheme, n in _range_slots(doc, other.name):
            equipment_list = _list_of(doc, scheme, n)
            names = _equipment(equipment_list)
            if equipment_list is not None and names and not any(name.casefold() in supply for name in names):
                found.setdefault(equipment_list.name.casefold(), (equipment_list, other.name))
    return found[min(found)] if found else None


def inject(doc: AnyIDFDocument) -> InjectedFault:
    for loop in sorted_objects(doc, LOOP):
        slots = _range_slots(doc, loop.name)
        if not slots or not _loop_is_sound(doc, loop.name, ""):
            continue
        borrowed = _borrowed(doc, loop.name)
        if borrowed is None:
            continue
        other_list, other_loop = borrowed
        if not _loop_is_sound(doc, other_loop, ""):
            continue
        scheme, n = slots[0]
        field_name = f"range_{n}_equipment_list_name"
        own_list = text(scheme, field_name)
        details = {
            "scheme_type": scheme.obj_type,
            "scheme": scheme.name,
            "field": field_name,
            "own_list": own_list,
            "other_list": other_list.name,
            "loop": loop.name,
            "other_loop": other_loop,
            "dispatched": SEPARATOR.join(sorted(_dispatched(doc, loop.name))),
            "other_dispatched": SEPARATOR.join(sorted(_dispatched(doc, other_loop))),
        }
        scheme[field_name] = other_list.name
        return InjectedFault(
            scope=[key_of(scheme)],
            object_names=[scheme.name, own_list, other_list.name, loop.name, other_loop],
            field_names=[field_name, "equipment_list_name"],
            details=details,
        )
    raise ValueError("no plant loop with a load-range scheme and a second loop whose equipment list can be borrowed")


def verify(doc: AnyIDFDocument, result: SimulationResult | None, injected: InjectedFault) -> bool:
    details = injected.details
    return _loop_is_sound(doc, details["loop"], details["dispatched"]) and _loop_is_sound(
        doc, details["other_loop"], details["other_dispatched"]
    )


def repair_scope(doc: AnyIDFDocument, injected: InjectedFault) -> set[ObjectKey]:
    holders: list[IDFObject | None] = []
    for loop_name in (injected.details["loop"], injected.details["other_loop"]):
        loop = find(doc, LOOP, loop_name)
        holders.append(find(doc, HOLDER, text(loop, HOLDER_FIELD)) if loop is not None else None)
    return referenced_objects(doc, holders, ("plantequipmentoperation", "plantequipmentlist"))


FAULT = FaultType(
    id="scheme_uses_other_loops_equipment",
    layer="topology",
    description="A plant loop's load-range operation scheme names the equipment list of a different plant loop.",
    held_out=True,
    independence="author_blind",
    applies_to=["two_plant_loops"],
    intended_tools=[],
    prompt_template=prompts_template("symptom.severe_error"),
    needs_energyplus=False,
    inject=inject,
    verify=verify,
    repair_scope=repair_scope,
)
