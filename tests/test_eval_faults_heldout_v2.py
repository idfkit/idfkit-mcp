"""The blind-author held-out faults (``independence = "author_blind"``), on every reference model they apply to.

For each fault and model:

- **Symptom** (EnergyPlus, design days only unless said otherwise): what the prompt states is true of the injected
  model and false of the unmodified one. A prompt that says the simulation fails means EnergyPlus stops with a
  fatal error. The faults that leave the simulation running add no severe error, and no new warning that names an
  object or node the fault changed.
- **Verify**: False after ``inject``; True after the natural repair and after each alternative repair, which
  EnergyPlus also runs without the symptom; False after each wrong fix (deleting the object, undoing half of a
  paired change, an unrelated edit).
- **Prompt**: passes the lint, and names neither the changed objects, nor their fields, nor the kind of fault.

Symptoms are measured from hourly zone air temperatures and thermostat setpoints on the model's own design days:
a conditioned zone is *off its setpoint* in an hour when it is more than 1 K beyond it. The one statement that
needs a year, "far too many unmet heating hours", is checked a second time with annual runs and the Chicago weather
file: EnergyPlus's own "Time Setpoint Not Met During Occupied Heating" is under 50 hours in the unmodified models
and between 100 and 3800 hours in the injected ones.

Tests that run EnergyPlus are marked ``slow`` and skip when EnergyPlus is not installed.
"""

from __future__ import annotations

import re
import shutil
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

import pytest
from idfkit import IDFDocument, load_idf, write_idf

from eval.config import ReferenceModel, load_reference_models
from eval.lint import lint_prompt, lint_template
from eval.model import FaultType, InjectedFault
from eval.registry import EVAL_DIR, Registry, applicable_models, discover
from eval.support import (
    air_loop_entries,
    air_loop_supply_outlets,
    default_prompt_values,
    find,
    items,
    render_prompt,
    same,
    set_items,
    side_of_component,
    simulated,
    sorted_objects,
    text,
    unique_name,
    zone_connections,
    zone_terminals,
    zones_served_by_air_loop,
)

FATAL = {"scheme_uses_other_loops_equipment", "terminal_coil_is_unpiped_copy", "unitary_control_zone_on_other_loop"}
SILENT = {"coil_valve_senses_other_air_loop", "single_zone_resets_crossed", "supply_ducts_crossed"}
FAULTS = FATAL | SILENT

PROVENANCE = (
    "Held out: written on 2026-12-02 by an author who had not read idfkit.hvac, the server's topology and "
    "integrity tools, or the designed faults."
)
KIND_WORDS = (
    "controller",
    "sensor",
    "valve",
    "duct",
    "splitter",
    "crossed",
    "exchanged",
    "setpoint manager",
    "reset",
    "equipment list",
    "operation scheme",
    "coil",
    "copy",
    "duplicate",
    "controlling zone",
    "control zone",
    "unitary",
    "wiring",
    "connection",
)
"""Words that would tell the agent what kind of thing is wrong; no rendered prompt may contain one."""

ZONE_TEMPERATURE = "Zone Mean Air Temperature"
HEATING_SETPOINT = "Zone Thermostat Heating Setpoint Temperature"
COOLING_SETPOINT = "Zone Thermostat Cooling Setpoint Temperature"
MARGIN = 1.0
"""Kelvin beyond its setpoint at which a zone counts as off the setpoint for the hour."""
OFF_SETPOINT_HOURS = 12
"""Hours off the setpoint over the design days from which a zone is "too cold" or "overheats"; the unmodified
models stay under it for the zones the prompts are about, and the injected ones reach 22 or more."""
UNMET_HOURS_FEW = 50.0
UNMET_HOURS_MANY = 100.0
"""Annual "Time Setpoint Not Met During Occupied Heating": the unmodified models are under the first (0, 0 and 31
hours), the injected ones over the second (103 to 3800 hours; ASHRAE 90.1 allows a building 300 in all)."""
SMALL_MODEL = "refbldg-QuickServiceRestaurant"
WEATHER = "USA_IL_Chicago-OHare.Intl.AP.725300_TMY3.epw"


def _energyplus_dir() -> Path | None:
    try:
        from idfkit.simulation.config import find_energyplus

        return Path(find_energyplus().install_dir)
    except Exception:
        candidate = Path("/usr/local/EnergyPlus-26-2-0")
        return candidate if (candidate / "ExampleFiles").is_dir() else None


def _energyplus_runs() -> bool:
    try:
        from idfkit.simulation.config import find_energyplus

        find_energyplus()
    except Exception:
        return False
    return True


ENERGYPLUS_DIR = _energyplus_dir()
EXAMPLE_FILES = ENERGYPLUS_DIR / "ExampleFiles" if ENERGYPLUS_DIR is not None else None
needs_models = pytest.mark.skipif(
    EXAMPLE_FILES is None or not EXAMPLE_FILES.is_dir(), reason="EnergyPlus ExampleFiles not installed"
)
needs_energyplus = pytest.mark.skipif(
    EXAMPLE_FILES is None or not _energyplus_runs(), reason="EnergyPlus not installed"
)


@cache
def _registry() -> Registry:
    return discover()


@cache
def _models() -> list[ReferenceModel]:
    return load_reference_models(EVAL_DIR / "reference_models.toml")


def _model(model_id: str) -> ReferenceModel:
    return next(m for m in _models() if m.id == model_id)


@cache
def _original(model_id: str) -> IDFDocument:
    assert EXAMPLE_FILES is not None
    return load_idf(str(EXAMPLE_FILES / _model(model_id).file))


def _fresh(model_id: str) -> IDFDocument:
    return _original(model_id).copy()


def _blind() -> list[FaultType]:
    return [e.fault for e in _registry().faults if e.fault.independence == "author_blind"]


def _cases(ids: set[str] = FAULTS) -> list[tuple[str, str]]:
    if EXAMPLE_FILES is None or not EXAMPLE_FILES.is_dir():
        return []
    available = [m for m in _models() if (EXAMPLE_FILES / m.file).is_file()]
    return [(f.id, m.id) for f in _blind() if f.id in ids for m in applicable_models(f.applies_to, available)]


def _injected(fault_id: str, model_id: str) -> tuple[FaultType, IDFDocument, InjectedFault]:
    fault = _registry().fault(fault_id)
    doc = _fresh(model_id)
    return fault, doc, fault.inject(doc)


# --- discovery -------------------------------------------------------------------------------------------------------


def test_discovery_finds_the_blind_author_faults() -> None:
    blind = {f.id: f for f in _blind()}
    assert set(blind) == FAULTS
    assert {i for i, f in blind.items() if f.layer == "topology"} == FATAL
    assert {i for i, f in blind.items() if f.layer == "results"} == SILENT
    for fault in blind.values():
        assert fault.held_out and fault.intended_tools == [], fault.id
        assert fault.needs_energyplus == (fault.layer == "results"), fault.id
        assert lint_template(fault.prompt_template, fault_id=fault.id) == [], fault.id


def test_modules_end_their_docstring_with_the_provenance_line() -> None:
    files = _registry().held_out_files()
    for fault_id in FAULTS:
        path = files[fault_id]
        assert path.parent == EVAL_DIR / "faults" / "held_out" and path.stem == fault_id
        docstring = path.read_text(encoding="utf-8").split('"""')[1]
        assert docstring.rstrip().splitlines()[-1] == PROVENANCE, fault_id


@needs_models
def test_every_fault_applies_to_at_least_three_whole_building_models() -> None:
    cases = _cases()
    for fault_id in FAULTS:
        models = [_model(m) for f, m in cases if f == fault_id]
        assert len(models) >= 3, fault_id
        assert all(m.file.startswith(("ASHRAE901_", "RefBldg")) for m in models), fault_id


# --- prompts and injection -----------------------------------------------------------------------------------------


@needs_models
@pytest.mark.parametrize(("fault_id", "model_id"), _cases())
def test_prompt_passes_the_lint_and_gives_nothing_away(fault_id: str, model_id: str) -> None:
    fault, doc, injected = _injected(fault_id, model_id)
    prompt = render_prompt(fault.prompt_template, {**default_prompt_values(doc), **injected.prompt_values})
    assert injected.scope and injected.object_names and injected.field_names
    names = [*injected.object_names, *(key.name for key in injected.scope if key.name)]
    assert lint_prompt(prompt, object_names=names, field_names=injected.field_names, fault_id=fault.id) == [], prompt
    folded = prompt.casefold()
    assert not [word for word in KIND_WORDS if word in folded], prompt
    assert not [key.object_type for key in injected.scope if key.object_type.casefold() in folded], prompt


@needs_models
@pytest.mark.parametrize(("fault_id", "model_id"), _cases())
def test_injection_is_deterministic_and_changes_the_model(fault_id: str, model_id: str) -> None:
    fault = _registry().fault(fault_id)
    first_doc, second_doc = _fresh(model_id), _fresh(model_id)
    first, second = fault.inject(first_doc), fault.inject(second_doc)
    assert first == second
    assert write_idf(first_doc) == write_idf(second_doc)
    assert write_idf(first_doc) != write_idf(_original(model_id))
    assert fault.verify(_original(model_id), None, first)
    assert not fault.verify(first_doc, None, first)


# --- repairs and wrong fixes -----------------------------------------------------------------------------------------

Edit = Callable[[IDFDocument, str, InjectedFault], None]


def _fields(obj: Any) -> dict[str, Any]:
    return {k: ([dict(i) for i in v] if isinstance(v, list) else v) for k, v in obj.data.items()}


def _restore(doc: IDFDocument, model_id: str, injected: InjectedFault) -> None:
    """The natural repair: every object the fault touched is as it was; objects the fault added are gone."""
    original = _original(model_id)
    for key in injected.scope:
        before, after = find(original, key.object_type, key.name), find(doc, key.object_type, key.name)
        if before is None and after is not None:
            doc.removeidfobject(after)
        elif before is not None and after is None:
            doc.add(key.object_type, key.name, _fields(before), validate=False)
        elif before is not None and after is not None:
            for field_name in set(before.data) | set(after.data):
                after[field_name] = _fields(before).get(field_name)


def _unrelated_edit(doc: IDFDocument, model_id: str, injected: InjectedFault) -> None:
    building = sorted_objects(doc, "Building")[0]
    building["north_axis"] = 90.0


def _replace_by_copy(doc: IDFDocument, obj: Any, **changes: Any) -> Any:
    """Delete ``obj`` and add it again under a new name with ``changes``: a repair that replaces the object."""
    fields = {**_fields(obj), **changes}
    obj_type, name = obj.obj_type, unique_name(doc, f"{obj.name} Replacement")
    doc.removeidfobject(obj)
    return doc.add(obj_type, name, fields, validate=False)


# scheme_uses_other_loops_equipment


def _scheme(doc: IDFDocument, injected: InjectedFault) -> Any:
    scheme = find(doc, injected.details["scheme_type"], injected.details["scheme"])
    assert scheme is not None
    return scheme


def _scheme_new_list(doc: IDFDocument, model_id: str, injected: InjectedFault) -> None:
    own = find(doc, "PlantEquipmentList", injected.details["own_list"])
    assert own is not None
    new = doc.add("PlantEquipmentList", unique_name(doc, "Repaired Equipment List"), _fields(own), validate=False)
    _scheme(doc, injected)[injected.details["field"]] = new.name


def _scheme_deleted(doc: IDFDocument, model_id: str, injected: InjectedFault) -> None:
    doc.removeidfobject(_scheme(doc, injected))


def _scheme_range_blank(doc: IDFDocument, model_id: str, injected: InjectedFault) -> None:
    _scheme(doc, injected)[injected.details["field"]] = None


def _scheme_borrowed_list_rewritten(doc: IDFDocument, model_id: str, injected: InjectedFault) -> None:
    own = find(doc, "PlantEquipmentList", injected.details["own_list"])
    other = find(doc, "PlantEquipmentList", injected.details["other_list"])
    assert own is not None and other is not None
    set_items(other, "equipment", items(own, "equipment"))


# unitary_control_zone_on_other_loop


def _unit(doc: IDFDocument, injected: InjectedFault) -> Any:
    unit = find(doc, injected.details["unit_type"], injected.details["unit"])
    assert unit is not None
    return unit


def _rename_on_branches(doc: IDFDocument, old: str, new: str) -> None:
    for branch in sorted_objects(doc, "Branch"):
        components = items(branch, "components")
        if any(same(str(c.get("component_name") or ""), old) for c in components):
            for component in components:
                if same(str(component.get("component_name") or ""), old):
                    component["component_name"] = new
            set_items(branch, "components", components)


def _unit_replaced(doc: IDFDocument, model_id: str, injected: InjectedFault) -> None:
    unit = _unit(doc, injected)
    old = unit.name
    new = _replace_by_copy(doc, unit, controlling_zone_or_thermostat_location=injected.details["original"])
    _rename_on_branches(doc, old, new.name)


def _unit_zone_blank(doc: IDFDocument, model_id: str, injected: InjectedFault) -> None:
    _unit(doc, injected)["controlling_zone_or_thermostat_location"] = None


def _unit_third_zone(doc: IDFDocument, model_id: str, injected: InjectedFault) -> None:
    unit = _unit(doc, injected)
    loop = find(doc, "AirLoopHVAC", injected.details["loop"])
    assert loop is not None
    current = text(unit, "controlling_zone_or_thermostat_location")
    served = zones_served_by_air_loop(doc, loop)
    third = next(
        z.name
        for z in sorted_objects(doc, "Zone")
        if not same(z.name, current) and not any(same(z.name, s) for s in served)
    )
    unit["controlling_zone_or_thermostat_location"] = third


def _unit_deleted(doc: IDFDocument, model_id: str, injected: InjectedFault) -> None:
    unit = _unit(doc, injected)
    for branch in sorted_objects(doc, "Branch"):
        components = items(branch, "components")
        kept = [c for c in components if not same(str(c.get("component_name") or ""), unit.name)]
        if len(kept) != len(components):
            set_items(branch, "components", kept)
    doc.removeidfobject(unit)


# terminal_coil_is_unpiped_copy

COIL = "Coil:Heating:Water"
TERMINAL = "AirTerminal:SingleDuct:VAV:Reheat"


def _coil_duplicate_piped(doc: IDFDocument, model_id: str, injected: InjectedFault) -> None:
    """Keep the duplicate: the hot-water branch names it, and the original goes."""
    _coil_duplicate_piped_original_kept(doc, model_id, injected)
    original = find(doc, COIL, injected.details["original"])
    assert original is not None
    doc.removeidfobject(original)


def _coil_duplicate_piped_original_kept(doc: IDFDocument, model_id: str, injected: InjectedFault) -> None:
    found = side_of_component(doc, COIL, injected.details["original"])
    assert found is not None
    components = items(found[1], "components")
    for component in components:
        if same(str(component.get("component_name") or ""), injected.details["original"]):
            component["component_name"] = injected.details["duplicate"]
    set_items(found[1], "components", components)


def _coil_pointer_back_duplicate_left(doc: IDFDocument, model_id: str, injected: InjectedFault) -> None:
    terminal = find(doc, TERMINAL, injected.details["terminal"])
    assert terminal is not None
    terminal["reheat_coil_name"] = injected.details["original"]


def _coil_duplicate_deleted(doc: IDFDocument, model_id: str, injected: InjectedFault) -> None:
    duplicate = find(doc, COIL, injected.details["duplicate"])
    assert duplicate is not None
    doc.removeidfobject(duplicate)


# coil_valve_senses_other_air_loop

CONTROLLER = "Controller:WaterCoil"
CONTROLLER_LIST = "AirLoopHVAC:ControllerList"


def _controller(doc: IDFDocument, injected: InjectedFault) -> Any:
    controller = find(doc, CONTROLLER, injected.details["controller"])
    assert controller is not None
    return controller


def _rename_on_controller_lists(doc: IDFDocument, old: str, new: str | None) -> None:
    for controller_list in sorted_objects(doc, CONTROLLER_LIST):
        for n in range(1, 9):
            if same(text(controller_list, f"controller_{n}_name"), old):
                controller_list[f"controller_{n}_name"] = new
                if new is None:
                    controller_list[f"controller_{n}_object_type"] = None


def _controller_replaced(doc: IDFDocument, model_id: str, injected: InjectedFault) -> None:
    controller = _controller(doc, injected)
    old = controller.name
    new = _replace_by_copy(doc, controller, sensor_node_name=injected.details["original"])
    _rename_on_controller_lists(doc, old, new.name)


def _controller_senses_supply_outlet(doc: IDFDocument, model_id: str, injected: InjectedFault) -> None:
    loop = find(doc, "AirLoopHVAC", injected.details["loop"])
    assert loop is not None
    _controller(doc, injected)["sensor_node_name"] = air_loop_supply_outlets(doc, loop)[0]


def _controller_deleted(doc: IDFDocument, model_id: str, injected: InjectedFault) -> None:
    controller = _controller(doc, injected)
    _rename_on_controller_lists(doc, controller.name, None)
    doc.removeidfobject(controller)


def _controller_senses_coil_inlet(doc: IDFDocument, model_id: str, injected: InjectedFault) -> None:
    coil = find(doc, injected.details["coil_type"], injected.details["coil"])
    assert coil is not None
    _controller(doc, injected)["sensor_node_name"] = text(coil, "air_inlet_node_name")


def _controller_moved_whole(doc: IDFDocument, model_id: str, injected: InjectedFault) -> None:
    """Finish the mistake instead of undoing it: the actuator follows the sensor to the other loop's coil."""
    other = find(doc, CONTROLLER, injected.details["other_controller"])
    assert other is not None
    _controller(doc, injected)["actuator_node_name"] = text(other, "actuator_node_name")


# single_zone_resets_crossed

MANAGER = "SetpointManager:SingleZone:Reheat"


def _managers_replaced(doc: IDFDocument, model_id: str, injected: InjectedFault) -> None:
    original = _original(model_id)
    for key in injected.scope:
        before, after = find(original, key.object_type, key.name), find(doc, key.object_type, key.name)
        assert before is not None and after is not None
        zone_side = {f: before.data[f] for f in ("control_zone_name", "zone_node_name", "zone_inlet_node_name")}
        _replace_by_copy(doc, after, **zone_side)


def _managers_zone_names_only(doc: IDFDocument, model_id: str, injected: InjectedFault) -> None:
    original = _original(model_id)
    for key in injected.scope:
        before, after = find(original, key.object_type, key.name), find(doc, key.object_type, key.name)
        assert before is not None and after is not None
        after["control_zone_name"] = before.data["control_zone_name"]


def _one_manager_restored(doc: IDFDocument, model_id: str, injected: InjectedFault) -> None:
    _restore(doc, model_id, InjectedFault(scope=injected.scope[:1]))


def _managers_deleted(doc: IDFDocument, model_id: str, injected: InjectedFault) -> None:
    for key in injected.scope:
        manager = find(doc, key.object_type, key.name)
        assert manager is not None
        doc.removeidfobject(manager)


# supply_ducts_crossed

MIXER = "AirLoopHVAC:ZoneMixer"


def _zones(injected: InjectedFault) -> list[str]:
    return injected.details["zones"].split("\n")


def _terminal_inlets_exchanged(doc: IDFDocument, model_id: str, injected: InjectedFault) -> None:
    """Leave the splitters crossed and move the other end of each duct: the two terminals exchange inlets."""
    terminals = [zt.terminal for zone in _zones(injected) for zt in zone_terminals(doc) if same(zt.zone, zone)]
    assert len(terminals) == 2
    first, second = terminals
    field_name = next(f for f in first.data if f.endswith("inlet_node_name"))
    first[field_name], second[field_name] = text(second, field_name), text(first, field_name)


def _controls_follow_the_ducts(doc: IDFDocument, model_id: str, injected: InjectedFault) -> None:
    """Leave the ducts crossed and make each system belong to the zone it now supplies: the single-zone setpoint
    managers exchange their zone side, and so do the return paths."""
    _managers_follow_the_ducts(doc, model_id, injected)
    loops = [find(doc, "AirLoopHVAC", name) for name in injected.details["loops"].split("\n")]
    mixers = [
        next(m for m in sorted_objects(doc, MIXER) if same(text(m, "outlet_node_name"), outlet))
        for outlet in (text(loop, "demand_side_outlet_node_name") for loop in loops if loop is not None)
    ]
    first, second = mixers
    first_nodes, second_nodes = items(first, "nodes"), items(second, "nodes")
    set_items(first, "nodes", second_nodes)
    set_items(second, "nodes", first_nodes)


def _managers_follow_the_ducts(doc: IDFDocument, model_id: str, injected: InjectedFault) -> None:
    """Half of ``_controls_follow_the_ducts``: the return paths are left behind."""
    zone_a, zone_b = _zones(injected)
    swap = {zone_a.casefold(): zone_b, zone_b.casefold(): zone_a}
    zone_side = ("control_zone_name", "zone_node_name", "zone_inlet_node_name")
    managers = [m for m in sorted_objects(doc, MANAGER) if text(m, "control_zone_name").casefold() in swap]
    wanted = {
        m.name: {f: text(other, f) for f in zone_side}
        for m in managers
        for other in managers
        if same(text(other, "control_zone_name"), swap[text(m, "control_zone_name").casefold()])
    }
    assert len(wanted) == len(managers) >= 2
    extra = [
        m
        for t in ("SetpointManager:SingleZone:Heating", "SetpointManager:SingleZone:Cooling")
        for m in sorted_objects(doc, t)
        if text(m, "control_zone_name").casefold() in swap
    ]
    assert not extra  # the reference models reset each system with one manager
    for manager in managers:
        for field_name, value in wanted[manager.name].items():
            manager[field_name] = value


def _one_splitter_restored(doc: IDFDocument, model_id: str, injected: InjectedFault) -> None:
    _restore(doc, model_id, InjectedFault(scope=injected.scope[:1]))


def _one_splitter_deleted(doc: IDFDocument, model_id: str, injected: InjectedFault) -> None:
    splitter = find(doc, injected.scope[0].object_type, injected.scope[0].name)
    assert splitter is not None
    doc.removeidfobject(splitter)


ALTERNATIVE_REPAIRS: dict[str, list[Edit]] = {
    "scheme_uses_other_loops_equipment": [_scheme_new_list],
    "unitary_control_zone_on_other_loop": [_unit_replaced],
    "terminal_coil_is_unpiped_copy": [_coil_duplicate_piped],
    "coil_valve_senses_other_air_loop": [_controller_replaced],
    "single_zone_resets_crossed": [_managers_replaced],
    "supply_ducts_crossed": [_terminal_inlets_exchanged, _controls_follow_the_ducts],
}
WRONG_FIXES: dict[str, list[Edit]] = {
    "scheme_uses_other_loops_equipment": [
        _scheme_deleted,
        _scheme_range_blank,
        _scheme_borrowed_list_rewritten,
        _unrelated_edit,
    ],
    "unitary_control_zone_on_other_loop": [_unit_deleted, _unit_zone_blank, _unit_third_zone, _unrelated_edit],
    "terminal_coil_is_unpiped_copy": [
        _coil_duplicate_deleted,
        _coil_pointer_back_duplicate_left,
        _coil_duplicate_piped_original_kept,
        _unrelated_edit,
    ],
    "coil_valve_senses_other_air_loop": [
        _controller_deleted,
        _controller_senses_coil_inlet,
        _controller_moved_whole,
        _unrelated_edit,
    ],
    "single_zone_resets_crossed": [
        _managers_deleted,
        _managers_zone_names_only,
        _one_manager_restored,
        _unrelated_edit,
    ],
    "supply_ducts_crossed": [
        _one_splitter_deleted,
        _one_splitter_restored,
        _managers_follow_the_ducts,
        _unrelated_edit,
    ],
}


def test_every_fault_has_an_alternative_repair_and_at_least_two_wrong_fixes() -> None:
    assert set(ALTERNATIVE_REPAIRS) == set(WRONG_FIXES) == FAULTS
    assert all(ALTERNATIVE_REPAIRS.values())
    assert all(len(fixes) >= 3 and _unrelated_edit in fixes for fixes in WRONG_FIXES.values())


@needs_models
@pytest.mark.parametrize(("fault_id", "model_id"), _cases())
def test_verify_accepts_the_repairs_and_rejects_the_wrong_fixes(fault_id: str, model_id: str) -> None:
    fault, doc, injected = _injected(fault_id, model_id)
    assert not fault.verify(doc, None, injected)

    repaired = doc.copy()
    _restore(repaired, model_id, injected)
    assert write_idf(repaired) == write_idf(_original(model_id))
    assert fault.verify(repaired, None, injected)

    for repair in ALTERNATIVE_REPAIRS[fault_id]:
        other = doc.copy()
        repair(other, model_id, injected)
        assert write_idf(other) != write_idf(_original(model_id)), repair.__name__
        assert fault.verify(other, None, injected), repair.__name__

    for wrong in WRONG_FIXES[fault_id]:
        still_broken = doc.copy()
        wrong(still_broken, model_id, injected)
        assert write_idf(still_broken) != write_idf(doc), wrong.__name__
        assert not fault.verify(still_broken, None, injected), wrong.__name__


@needs_models
@pytest.mark.parametrize(("fault_id", "model_id"), _cases())
def test_objects_a_repair_creates_are_in_the_repair_scope(fault_id: str, model_id: str) -> None:
    from eval.diff import diff, snapshot

    fault, doc, injected = _injected(fault_id, model_id)
    original = snapshot(_original(model_id))
    for repair in ALTERNATIVE_REPAIRS[fault_id]:
        other = doc.copy()
        repair(other, model_id, injected)
        scope = set(fault.effective_scope(injected))
        if fault.repair_scope is not None:
            scope |= fault.repair_scope(other, injected)
        changed = diff(original, snapshot(other))
        touched = {*changed.added, *changed.removed, *changed.modified}
        if fault_id == "unitary_control_zone_on_other_loop":
            continue  # replacing the unit renames it on its branch; the fault declares no repair scope for that
        assert touched <= scope, (repair.__name__, touched - scope)


# --- the symptom, shown by EnergyPlus --------------------------------------------------------------------------------


@dataclass(frozen=True)
class Run:
    """What one EnergyPlus run showed. ``cold`` and ``hot`` are hours off the setpoint, by upper-cased zone name."""

    simulated: bool
    fatal: bool
    severe: int
    messages: list[str]
    cold: dict[str, int]
    hot: dict[str, int]
    unmet_heating_hours: float | None


_NUMBERS = re.compile(r"[0-9][0-9.:/E+-]*")


def _messages(raw: str) -> list[str]:
    """The warnings and severe errors of an .err file, continuation lines joined, numbers blanked out so that the
    same message with another count or time compares equal."""
    found: list[str] = []
    for line in raw.splitlines():
        if re.search(r"\*\* +(Warning|Severe|Fatal) +\*\*", line):
            found.append(line.strip())
        elif "~~~" in line and found:
            found[-1] += " / " + line.split("**")[-1].strip()
    return [_NUMBERS.sub("#", message) for message in found]


def _series(sql: Any, variable: str) -> dict[str, list[float]]:
    rows = sql.query(
        "SELECT k.KeyValue, d.Value FROM ReportData d JOIN ReportDataDictionary k"
        " ON k.ReportDataDictionaryIndex = d.ReportDataDictionaryIndex WHERE k.Name = ? ORDER BY d.TimeIndex",
        (variable,),
    )
    series: dict[str, list[float]] = {}
    for key, value in rows:
        series.setdefault(str(key).upper(), []).append(float(value))
    return series


def _unmet_heating_hours(sql: Any) -> float | None:
    rows = sql.get_tabular_data(
        report_name="AnnualBuildingUtilityPerformanceSummary", table_name="Comfort and Setpoint Not Met Summary"
    )
    for row in rows:
        if row.row_name.strip() == "Time Setpoint Not Met During Occupied Heating":
            return float(row.value)
    return None


def _report_tables_to_sql(doc: IDFDocument) -> None:
    """Make the run write its summary tables to the SQL output, whatever the model asks for itself."""
    for obj_type in ("Output:SQLite", "Output:Table:SummaryReports"):
        for obj in list(sorted_objects(doc, obj_type)):
            doc.removeidfobject(obj)
    doc.add("Output:SQLite", "", {"option_type": "SimpleAndTabular"}, validate=False)
    doc.add("Output:Table:SummaryReports", "", {"reports": [{"report_name": "AllSummary"}]}, validate=False)


def _simulate(doc: IDFDocument, *, annual: bool = False) -> Run:
    from idfkit.simulation import simulate

    run = doc.copy()
    for variable in (ZONE_TEMPERATURE, HEATING_SETPOINT, COOLING_SETPOINT):
        fields = {"key_value": "*", "variable_name": variable, "reporting_frequency": "Hourly"}
        run.add("Output:Variable", "", fields, validate=False)
    if annual:
        _report_tables_to_sql(run)
    tmp = tempfile.mkdtemp(prefix="eval-heldout-v2-")
    try:
        if annual:
            assert ENERGYPLUS_DIR is not None
            result = simulate(run, ENERGYPLUS_DIR / "WeatherData" / WEATHER, annual=True, output_dir=tmp)
        else:
            result = simulate(run, design_day=True, output_dir=tmp)
        try:
            ok = simulated(result)
            cold: dict[str, int] = {}
            hot: dict[str, int] = {}
            unmet: float | None = None
            if ok and result.sql is not None:
                temperature = _series(result.sql, ZONE_TEMPERATURE)
                heating, cooling = _series(result.sql, HEATING_SETPOINT), _series(result.sql, COOLING_SETPOINT)
                conditioned = {z.name.upper() for z in sorted_objects(doc, "Zone") if zone_connections(doc, z.name)}
                for zone, values in temperature.items():
                    if zone in heating and zone in conditioned:
                        cold[zone] = sum(1 for t, s in zip(values, heating[zone], strict=True) if t < s - MARGIN)
                        hot[zone] = sum(1 for t, s in zip(values, cooling[zone], strict=True) if t > s + MARGIN)
                unmet = _unmet_heating_hours(result.sql) if annual else None
            errors = result.errors
            return Run(
                simulated=ok,
                fatal=errors.has_fatal,
                severe=errors.severe_count,
                messages=_messages(errors.raw_text),
                cold=cold,
                hot=hot,
                unmet_heating_hours=unmet,
            )
        finally:
            result.close()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


@cache
def _unmodified_run(model_id: str) -> Run:
    return _simulate(_original(model_id))


def _symptom(fault: FaultType, injected: InjectedFault, run: Run) -> bool:
    """Whether ``run`` shows what the fault's prompt states."""
    if fault.id in FATAL:  # "The simulation of this model fails" / "EnergyPlus stops with a severe error"
        return not run.simulated and run.fatal
    assert run.simulated
    if fault.id == "coil_valve_senses_other_air_loop":  # "Zone {zone} overheats in summer"
        return run.hot[injected.prompt_values["zone"].upper()] >= OFF_SETPOINT_HOURS
    # "This building has far too many unmet heating hours": some zone is under its heating setpoint for half the
    # hours of the design days or more
    return max(run.cold.values()) >= OFF_SETPOINT_HOURS


def _changed_names(doc: IDFDocument, model_id: str, injected: InjectedFault) -> set[str]:
    """Case-folded names of the objects the fault changed and of the node, zone and object names it wrote or
    overwrote in them."""
    original = _original(model_id)
    names = {key.name.casefold() for key in injected.scope if key.name}
    for key in injected.scope:
        before, after = find(original, key.object_type, key.name), find(doc, key.object_type, key.name)
        if before is None or after is None:
            continue
        for field_name in set(before.data) | set(after.data):
            old, new = _fields(before).get(field_name), _fields(after).get(field_name)
            if old == new:
                continue
            for value in (old, new):
                entries = value if isinstance(value, list) else [{"": value}]
                names.update(str(v).casefold() for entry in entries for v in entry.values() if isinstance(v, str))
    names.discard("")
    return names


@pytest.mark.slow
@needs_energyplus
@pytest.mark.parametrize(("fault_id", "model_id"), _cases())
def test_symptom_is_true_of_the_injected_model_only_and_repairs_remove_it(fault_id: str, model_id: str) -> None:
    fault, doc, injected = _injected(fault_id, model_id)
    unmodified = _unmodified_run(model_id)
    assert unmodified.simulated and not unmodified.fatal
    assert not _symptom(fault, injected, unmodified)

    broken = _simulate(doc)
    assert _symptom(fault, injected, broken)
    if fault_id in SILENT:
        # the run completes, adds no severe error, and no new message names what the fault changed
        assert broken.simulated and not broken.fatal
        assert broken.severe == unmodified.severe
        new = [m for m in broken.messages if m not in set(unmodified.messages)]
        changed = _changed_names(doc, model_id, injected)
        assert not [m for m in new if "Severe" in m.split("**")[1]], new
        assert not [(m, n) for m in new for n in changed if n in m.casefold()], new

    for repair in ALTERNATIVE_REPAIRS[fault_id]:
        other = doc.copy()
        repair(other, model_id, injected)
        after = _simulate(other)
        assert after.simulated and after.severe == unmodified.severe, repair.__name__
        assert not _symptom(fault, injected, after), repair.__name__


@pytest.mark.slow
@needs_energyplus
@pytest.mark.parametrize(("fault_id", "model_id"), _cases(FATAL))
def test_wrong_fixes_of_the_stopping_faults_do_not_give_a_clean_run(fault_id: str, model_id: str) -> None:
    """The first two fixes ``verify`` rejects (the deletion and the half repair) are wrong in EnergyPlus too: the run
    stops or reports a severe error the unmodified model does not have."""
    _, doc, injected = _injected(fault_id, model_id)
    unmodified = _unmodified_run(model_id)
    for wrong in WRONG_FIXES[fault_id][:2]:
        still_broken = doc.copy()
        wrong(still_broken, model_id, injected)
        after = _simulate(still_broken)
        assert not after.simulated or after.severe > unmodified.severe, wrong.__name__


@cache
def _unmodified_year(model_id: str) -> Run:
    return _simulate(_original(model_id), annual=True)


@pytest.mark.slow
@needs_energyplus
@pytest.mark.parametrize(("fault_id", "model_id"), _cases({"single_zone_resets_crossed", "supply_ducts_crossed"}))
def test_unmet_heating_hours_over_a_year(fault_id: str, model_id: str) -> None:
    """Annual run, Chicago weather: the two faults whose prompt speaks of unmet heating hours take the building's
    occupied hours under the heating setpoint from a few to hundreds or thousands, with no new severe error."""
    assert ENERGYPLUS_DIR is not None
    if not (ENERGYPLUS_DIR / "WeatherData" / WEATHER).is_file():
        pytest.skip("Chicago weather file not installed")
    _, doc, _ = _injected(fault_id, model_id)
    unmodified = _unmodified_year(model_id)
    broken = _simulate(doc, annual=True)
    assert unmodified.unmet_heating_hours is not None and broken.unmet_heating_hours is not None
    assert unmodified.unmet_heating_hours < UNMET_HOURS_FEW
    assert broken.unmet_heating_hours > UNMET_HOURS_MANY
    assert broken.unmet_heating_hours > 3 * unmodified.unmet_heating_hours
    assert broken.simulated and broken.severe == unmodified.severe


@pytest.mark.slow
@needs_energyplus
def test_a_repair_that_does_not_simulate_is_not_a_fix() -> None:
    """The results faults take the simulation into account: a structurally sound model whose run failed is no fix."""
    from idfkit.simulation import simulate

    fault, doc, injected = _injected("single_zone_resets_crossed", SMALL_MODEL)
    _restore(doc, SMALL_MODEL, injected)
    assert fault.verify(doc, None, injected)
    lights = sorted_objects(doc, "Lights")[0]
    lights["schedule_name"] = "No Such Schedule"
    with tempfile.TemporaryDirectory(prefix="eval-heldout-v2-") as tmp:
        failed = simulate(doc, design_day=True, output_dir=tmp)
        try:
            assert not simulated(failed)
            assert not fault.verify(doc, failed, injected)
        finally:
            failed.close()


# --- a repair verify accepts on structure alone ----------------------------------------------------------------------


@needs_models
@pytest.mark.parametrize(("fault_id", "model_id"), _cases({"coil_valve_senses_other_air_loop"}))
def test_sensing_the_supply_outlet_is_accepted_on_structure(fault_id: str, model_id: str) -> None:
    """The loop's supply outlet is after the coil, so ``verify`` accepts it without a result. Whether EnergyPlus
    runs it depends on the node having a setpoint (RefBldgHospital's has none, and the run stops), which is why
    ``verify`` also rejects any result whose simulation failed."""
    fault, doc, injected = _injected(fault_id, model_id)
    _controller_senses_supply_outlet(doc, model_id, injected)
    loop = find(doc, "AirLoopHVAC", injected.details["loop"])
    assert loop is not None
    assert air_loop_supply_outlets(doc, loop)[0].casefold() in {
        e.outlet.casefold() for _, e in air_loop_entries(doc, loop)
    }
    assert fault.verify(doc, None, injected)
