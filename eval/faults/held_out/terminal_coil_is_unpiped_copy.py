"""Held-out topology fault: a VAV terminal names a duplicated reheat coil that no plant branch carries.

**Source.** No published report; written from practice. To change a reheat coil a modeller, or an agent, duplicates
it, edits the copy and points the terminal at the copy. The hot-water ``Branch`` that pipes the coil is a different
object in a different part of the file and still names the original. Both coils now claim the same air and water
nodes, the terminal uses the one that has no pipe, and the piped one is used by nothing.

**Inject.** For the first zone (by name) whose terminal is an ``AirTerminal:SingleDuct:VAV:Reheat`` with a
``Coil:Heating:Water`` that a plant demand branch carries, the coil is duplicated under a new name with every field
unchanged, and the terminal's reheat coil name is set to the duplicate. The branch is not touched. EnergyPlus 26.2
reports "Plant Component Coil:Heating:Water called ... was not found on any plant loops" and stops.

**Verify** (structural). The terminal names a reheat coil that exists, a plant demand branch lists that coil with
the coil's own water nodes, and no other water heating coil shares its air inlet or its water inlet node. Pointing
the terminal back at the original and deleting the duplicate passes. So does keeping the duplicate: the branch is
changed to name it and the original is deleted. Pointing the terminal back while the duplicate stays does not pass
(EnergyPlus then reports four severe node connection errors), nor does piping the duplicate while the original
stays.

**Repair scope.** The plant branch that lists the terminal's coil, and the coil. The original coil is in the
fault's own scope, since one of the two repairs deletes it.

Held out: written on 2026-12-02 by an author who had not read idfkit.hvac, the server's topology and integrity tools, or the designed faults.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

from eval.model import FaultType, InjectedFault, ObjectKey
from eval.support import (
    branch_entries,
    find,
    key_of,
    prompts_template,
    reheat_coil,
    same,
    side_of_component,
    sorted_objects,
    text,
    unique_name,
    zone_terminals,
)

if TYPE_CHECKING:
    from idfkit import IDFObject
    from idfkit.document import AnyIDFDocument
    from idfkit.simulation.result import SimulationResult

TERMINAL = "AirTerminal:SingleDuct:VAV:Reheat"
COIL = "Coil:Heating:Water"
FIELD = "reheat_coil_name"
SHARED_NODE_FIELDS = ("air_inlet_node_name", "water_inlet_node_name")


def _piped(doc: AnyIDFDocument, coil: IDFObject) -> IDFObject | None:
    """The plant demand branch that lists ``coil`` with the coil's own water nodes, or ``None``."""
    found = side_of_component(doc, coil.obj_type, coil.name)
    if found is None or found[0].side != "demand":
        return None
    branch = found[1]
    for entry in branch_entries(branch):
        if (
            entry.is_(coil.obj_type, coil.name)
            and same(entry.inlet, text(coil, "water_inlet_node_name"))
            and same(entry.outlet, text(coil, "water_outlet_node_name"))
        ):
            return branch
    return None


def _copy_fields(obj: IDFObject) -> dict[str, Any]:
    fields: dict[str, Any] = {}
    for name, value in obj.data.items():
        fields[name] = (
            [dict(cast(dict[str, Any], item)) for item in cast(list[Any], value)] if isinstance(value, list) else value
        )
    return fields


def inject(doc: AnyIDFDocument) -> InjectedFault:
    for zt in zone_terminals(doc):
        coil = reheat_coil(doc, zt.terminal)
        if not same(zt.terminal.obj_type, TERMINAL) or coil is None or not same(coil.obj_type, COIL):
            continue
        branch = _piped(doc, coil)
        if branch is None:
            continue
        duplicate = doc.add(COIL, unique_name(doc, f"{coil.name} New"), _copy_fields(coil), validate=False)
        zt.terminal[FIELD] = duplicate.name
        return InjectedFault(
            scope=[key_of(zt.terminal), key_of(duplicate), key_of(coil)],
            object_names=[zt.terminal.name, duplicate.name, coil.name, branch.name, zt.zone],
            field_names=[FIELD, "reheat_coil"],
            details={"terminal": zt.terminal.name, "original": coil.name, "duplicate": duplicate.name},
        )
    raise ValueError("no VAV reheat terminal with a hot-water coil on a plant demand branch")


def _coil(doc: AnyIDFDocument, injected: InjectedFault) -> IDFObject | None:
    terminal = find(doc, TERMINAL, injected.details["terminal"])
    return reheat_coil(doc, terminal) if terminal is not None else None


def verify(doc: AnyIDFDocument, result: SimulationResult | None, injected: InjectedFault) -> bool:
    coil = _coil(doc, injected)
    if coil is None or not same(coil.obj_type, COIL) or _piped(doc, coil) is None:
        return False
    for other in sorted_objects(doc, COIL):
        if key_of(other) == key_of(coil):
            continue
        if any(text(coil, f) and same(text(other, f), text(coil, f)) for f in SHARED_NODE_FIELDS):
            return False
    return True


def repair_scope(doc: AnyIDFDocument, injected: InjectedFault) -> set[ObjectKey]:
    coil = _coil(doc, injected)
    if coil is None:
        return set()
    branch = _piped(doc, coil)
    return {key_of(coil)} | ({key_of(branch)} if branch is not None else set())


FAULT = FaultType(
    id="terminal_coil_is_unpiped_copy",
    layer="topology",
    description="A VAV terminal names a duplicate of its hot-water reheat coil that no plant branch lists.",
    held_out=True,
    independence="author_blind",
    applies_to=["hw_reheat_terminals"],
    intended_tools=[],
    prompt_template=prompts_template("symptom.simulation_fails"),
    needs_energyplus=False,
    inject=inject,
    verify=verify,
    repair_scope=repair_scope,
)
