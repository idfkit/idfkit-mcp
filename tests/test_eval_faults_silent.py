"""The silent faults on large models: the acceptance test of every one, on every model it applies to.

A silent fault must (i) let EnergyPlus complete with no fatal error and no more severe errors than the unmodified
model, (ii) draw no warning or severe message naming what was changed, unless the unmodified model's does too,
(iii) make the symptom of its prompt true (``eval.silent`` says how each is measured, from a design-day run),
(iv) fail ``verify`` and pass it after the obvious repair and after one alternative repair, (v) still fail it after
wrong "fixes", and (vi) render a prompt that passes the lint.

The tests that run EnergyPlus are marked ``slow``: one design-day run per large model and one per fault and model,
about six minutes in all. Deselect them with ``-m "not slow and not perf"``. The others need only the ExampleFiles.
"""

from __future__ import annotations

from collections.abc import Callable
from functools import cache
from pathlib import Path
from typing import Any

import pytest
from idfkit import IDFDocument, load_idf
from idfkit.simulation import simulate
from idfkit.simulation.result import SimulationResult

from eval.config import ReferenceModel, load_prompt_templates, load_reference_models
from eval.lint import lint_prompt
from eval.model import FaultType, InjectedFault
from eval.registry import DEFAULT_MODELS_PER_TYPE, EVAL_DIR, Registry, applicable_models, discover
from eval.silent import LARGE_MIN_OBJECTS, SYMPTOMS, Symptom, instrument, names_mentioned, setpoint_managers_on
from eval.support import (
    default_prompt_values,
    find,
    items,
    plant_side,
    render_prompt,
    same,
    set_items,
    side_connectors,
    text,
    zone_connections,
)

SILENT_TOPOLOGY = {
    "coil_controllers_cross_sensed",
    "terminals_cross_connected",
    "plant_setpoint_managers_exchanged",
    "reheat_coil_on_water_heater_loop",
}
SILENT_RESULTS = {"boiler_low_efficiency", "chiller_low_cop"}
SILENT = SILENT_TOPOLOGY | SILENT_RESULTS
LARGE_CONTROLS = {"control_large_unmet_cooling", "control_large_heating_energy_high"}


def _example_files() -> Path | None:
    try:
        from idfkit.simulation.config import find_energyplus

        candidate = find_energyplus().install_dir / "ExampleFiles"
    except Exception:
        return None
    return candidate if candidate.is_dir() else None


EXAMPLE_FILES = _example_files()
needs_energyplus = pytest.mark.skipif(EXAMPLE_FILES is None, reason="EnergyPlus not installed")


@cache
def _registry() -> Registry:
    return discover()


@cache
def _models() -> list[ReferenceModel]:
    return load_reference_models(EVAL_DIR / "reference_models.toml")


def _available() -> list[ReferenceModel]:
    assert EXAMPLE_FILES is not None
    return [m for m in _models() if (EXAMPLE_FILES / m.file).is_file()]


def _model(model_id: str) -> ReferenceModel:
    return next(m for m in _models() if m.id == model_id)


@cache
def _original(file: str) -> IDFDocument:
    assert EXAMPLE_FILES is not None
    return load_idf(str(EXAMPLE_FILES / file))


def _fresh(model_id: str) -> IDFDocument:
    return _original(_model(model_id).file).copy()


def _cases(ids: set[str] = SILENT) -> list[tuple[str, str]]:
    if EXAMPLE_FILES is None:
        return []
    faults = [e.fault for e in _registry().faults if e.fault.id in ids]
    return [(f.id, m.id) for f in faults for m in applicable_models(f.applies_to, _available())]


def _template_key(fault: FaultType) -> str:
    templates = load_prompt_templates(EVAL_DIR / "prompts.toml")
    return next(key for key, template in templates.items() if template == fault.prompt_template)


def _symptom(fault: FaultType) -> Symptom:
    return SYMPTOMS[_template_key(fault)]


# --- repairs and wrong fixes -------------------------------------------------------------------------------------------

Edit = Callable[[IDFDocument, InjectedFault], None]


def _restore(original: IDFDocument) -> Edit:
    """The obvious repair: every object in the fault's scope is put back as it was."""

    def edit(doc: IDFDocument, injected: InjectedFault) -> None:
        for key in injected.scope:
            before, after = find(original, key.object_type, key.name), find(doc, key.object_type, key.name)
            if before is None or after is None:
                continue
            for field_name in set(before.data) | set(after.data):
                value: Any = before.data.get(field_name)
                after[field_name] = [dict(i) for i in value] if isinstance(value, list) else value

    return edit


def _obj(doc: IDFDocument, obj_type: str, name: str) -> Any:
    obj = find(doc, obj_type, name)
    assert obj is not None, (obj_type, name)
    return obj


def _swap_in_fields(obj: Any, a: str, b: str) -> None:
    """Exchange the values ``a`` and ``b`` wherever a field of ``obj``, or an item of one, holds either."""

    def swapped(value: object) -> object:
        if isinstance(value, str) and same(value, a):
            return b
        if isinstance(value, str) and same(value, b):
            return a
        return value

    for field_name, value in list(obj.data.items()):
        if isinstance(value, list):
            set_items(obj, field_name, [{k: swapped(v) for k, v in i.items()} for i in items(obj, field_name)])
        elif swapped(value) is not value:
            obj[field_name] = swapped(value)


# coil_controllers_cross_sensed


def _controllers(doc: IDFDocument, injected: InjectedFault) -> tuple[Any, Any]:
    d = injected.details
    return _obj(doc, "Controller:WaterCoil", d["controller_a"]), _obj(doc, "Controller:WaterCoil", d["controller_b"])


def _swap_actuators(doc: IDFDocument, injected: InjectedFault) -> None:
    a, b = _controllers(doc, injected)
    a["actuator_node_name"], b["actuator_node_name"] = text(b, "actuator_node_name"), text(a, "actuator_node_name")


def _swap_actuators_and_lists(doc: IDFDocument, injected: InjectedFault) -> None:
    """Each controller moves, whole, to the other air handler: actuator and controller-list entry follow its sensor."""
    _swap_actuators(doc, injected)
    a, b = _controllers(doc, injected)
    for key in injected.scope:
        if key.object_type == "AirLoopHVAC:ControllerList":
            _swap_in_fields(_obj(doc, key.object_type, key.name), a.name, b.name)


def _one_sensor_back(doc: IDFDocument, injected: InjectedFault) -> None:
    a, _ = _controllers(doc, injected)
    a["sensor_node_name"] = injected.details["node_a"]


def _delete_controller(doc: IDFDocument, injected: InjectedFault) -> None:
    doc.removeidfobject(_controllers(doc, injected)[0])


# terminals_cross_connected


def _zone_inlet_holder(doc: IDFDocument, zone: str) -> Any:
    conn = zone_connections(doc, zone)
    assert conn is not None
    node_list = find(doc, "NodeList", text(conn, "zone_air_inlet_node_or_nodelist_name"))
    return conn if node_list is None else node_list


def _swap_zone_inlets(doc: IDFDocument, injected: InjectedFault) -> None:
    d = injected.details
    node_a = text(_obj(doc, "ZoneHVAC:AirDistributionUnit", d["adu_a"]), "air_distribution_unit_outlet_node_name")
    node_b = text(_obj(doc, "ZoneHVAC:AirDistributionUnit", d["adu_b"]), "air_distribution_unit_outlet_node_name")
    for zone in (d["zone_a"], d["zone_b"]):
        _swap_in_fields(_zone_inlet_holder(doc, zone), node_a, node_b)


def _equipment_list(doc: IDFDocument, zone: str) -> Any:
    conn = zone_connections(doc, zone)
    assert conn is not None
    return _obj(doc, "ZoneHVAC:EquipmentList", text(conn, "zone_conditioning_equipment_list_name"))


def _swap_units_between_lists(doc: IDFDocument, injected: InjectedFault) -> None:
    d = injected.details
    for zone in (d["zone_a"], d["zone_b"]):
        _swap_in_fields(_equipment_list(doc, zone), d["adu_a"], d["adu_b"])


def _one_terminal_back(original: IDFDocument) -> Edit:
    def edit(doc: IDFDocument, injected: InjectedFault) -> None:
        unit = _obj(doc, "ZoneHVAC:AirDistributionUnit", injected.details["adu_a"])
        terminal_type, terminal_name = text(unit, "air_terminal_object_type"), text(unit, "air_terminal_name")
        keep = [k for k in injected.scope if same(k.name, unit.name) or same(k.name, terminal_name)]
        terminal = _obj(doc, terminal_type, terminal_name)
        coil_name = text(terminal, "reheat_coil_name")
        keep += [k for k in injected.scope if coil_name and same(k.name, coil_name)]
        _restore(original)(doc, InjectedFault(scope=keep))

    return edit


def _unit_out_of_list(doc: IDFDocument, injected: InjectedFault) -> None:
    equipment = _equipment_list(doc, injected.details["zone_a"])
    kept = [
        i
        for i in items(equipment, "equipment")
        if not same(str(i.get("zone_equipment_name")), injected.details["adu_a"])
    ]
    set_items(equipment, "equipment", kept)


def _unit_outlets_only(doc: IDFDocument, injected: InjectedFault) -> None:
    d = injected.details
    a = _obj(doc, "ZoneHVAC:AirDistributionUnit", d["adu_a"])
    b = _obj(doc, "ZoneHVAC:AirDistributionUnit", d["adu_b"])
    field = "air_distribution_unit_outlet_node_name"
    a[field], b[field] = text(b, field), text(a, field)


# plant_setpoint_managers_exchanged


def _managers(doc: IDFDocument, injected: InjectedFault) -> tuple[Any, Any]:
    """(the manager the fault left on node_a, the one it left on node_b)."""
    on_a = setpoint_managers_on(doc, injected.details["node_a"])
    on_b = setpoint_managers_on(doc, injected.details["node_b"])
    assert len(on_a) == 1 and len(on_b) == 1
    return on_a[0], on_b[0]


def _replace_managers(doc: IDFDocument, injected: InjectedFault) -> None:
    """Leave the nodes alone: delete both managers and write, on each node, a new one like the other's."""
    on_a, on_b = _managers(doc, injected)
    field = "setpoint_node_or_nodelist_name"
    specs = [(on_b.obj_type, dict(on_b.data), on_a.data[field]), (on_a.obj_type, dict(on_a.data), on_b.data[field])]
    doc.removeidfobject(on_a)
    doc.removeidfobject(on_b)
    for number, (obj_type, fields, node) in enumerate(specs, start=1):
        fields[field] = node
        doc.add(obj_type, f"Rebuilt Setpoint Manager {number}", **fields)


def _one_manager_back(doc: IDFDocument, injected: InjectedFault) -> None:
    _, on_b = _managers(doc, injected)
    on_b["setpoint_node_or_nodelist_name"] = injected.details["node_a"]


def _delete_manager(doc: IDFDocument, injected: InjectedFault) -> None:
    doc.removeidfobject(_managers(doc, injected)[0])


def _manager_on_new_node(doc: IDFDocument, injected: InjectedFault) -> None:
    _managers(doc, injected)[0]["setpoint_node_or_nodelist_name"] = "A Node Nothing Uses"


# reheat_coil_on_water_heater_loop


def _side_parts(doc: IDFDocument, loop: str) -> tuple[Any, Any, Any]:
    side = plant_side(doc, loop, "demand")
    assert side is not None
    conn = side_connectors(doc, side)
    return _obj(doc, "BranchList", side.branch_list), conn.splitter, conn.mixer


def _take_off(doc: IDFDocument, loop: str, branch: str) -> None:
    for obj, key in zip(
        _side_parts(doc, loop), ("branch_name", "outlet_branch_name", "inlet_branch_name"), strict=True
    ):
        set_items(obj, "branches", [i for i in items(obj, "branches") if not same(str(i.get(key)), branch)])


def _put_on(doc: IDFDocument, loop: str, branch: str, *, connectors: bool = True) -> None:
    branch_list, splitter, mixer = _side_parts(doc, loop)
    entries = items(branch_list, "branches")
    set_items(branch_list, "branches", [entries[0], {"branch_name": branch}, *entries[1:]])
    if connectors:
        set_items(splitter, "branches", [*items(splitter, "branches"), {"outlet_branch_name": branch}])
        set_items(mixer, "branches", [*items(mixer, "branches"), {"inlet_branch_name": branch}])


def _back_first_in_list(doc: IDFDocument, injected: InjectedFault) -> None:
    d = injected.details
    _take_off(doc, d["moved_to"], d["branch"])
    _put_on(doc, d["loop"], d["branch"])


def _on_both_loops(doc: IDFDocument, injected: InjectedFault) -> None:
    _put_on(doc, injected.details["loop"], injected.details["branch"])


def _on_no_loop(doc: IDFDocument, injected: InjectedFault) -> None:
    _take_off(doc, injected.details["moved_to"], injected.details["branch"])


def _back_without_connectors(doc: IDFDocument, injected: InjectedFault) -> None:
    d = injected.details
    _take_off(doc, d["moved_to"], d["branch"])
    _put_on(doc, d["loop"], d["branch"], connectors=False)


# boiler_low_efficiency and chiller_low_cop


def _set(field: str, value: float) -> Edit:
    def edit(doc: IDFDocument, injected: InjectedFault) -> None:
        key = injected.scope[0]
        _obj(doc, key.object_type, key.name)[field] = value

    return edit


def _delete_scope_object(doc: IDFDocument, injected: InjectedFault) -> None:
    key = injected.scope[0]
    doc.removeidfobject(_obj(doc, key.object_type, key.name))


def _alternatives(fault_id: str) -> list[Edit]:
    return {
        "coil_controllers_cross_sensed": [_swap_actuators_and_lists],
        "terminals_cross_connected": [_swap_zone_inlets, _swap_units_between_lists],
        "plant_setpoint_managers_exchanged": [_replace_managers],
        "reheat_coil_on_water_heater_loop": [_back_first_in_list],
        "boiler_low_efficiency": [_set("nominal_thermal_efficiency", 0.92)],
        "chiller_low_cop": [_set("reference_cop", 5.0)],
    }[fault_id]


def _wrong_fixes(fault_id: str, original: IDFDocument) -> list[Edit]:
    return {
        "coil_controllers_cross_sensed": [_one_sensor_back, _delete_controller, _swap_actuators],
        "terminals_cross_connected": [_one_terminal_back(original), _unit_out_of_list, _unit_outlets_only],
        "plant_setpoint_managers_exchanged": [_one_manager_back, _delete_manager, _manager_on_new_node],
        "reheat_coil_on_water_heater_loop": [_on_both_loops, _on_no_loop, _back_without_connectors],
        "boiler_low_efficiency": [
            _set("nominal_thermal_efficiency", 0.35),
            _set("nominal_capacity", 5000.0),
            _delete_scope_object,
        ],
        "chiller_low_cop": [_set("reference_cop", 1.6), _set("reference_capacity", 5000.0), _delete_scope_object],
    }[fault_id]


# --- definitions (no EnergyPlus run) -----------------------------------------------------------------------------------


def test_the_silent_faults_are_discovered_with_honest_tools() -> None:
    faults = {e.fault.id: e.fault for e in _registry().faults if e.fault.id in SILENT}
    assert set(faults) == SILENT
    assert {i for i, f in faults.items() if f.layer == "topology"} == SILENT_TOPOLOGY
    treatment_tools = {
        "trace_hvac",
        "get_hvac_topology",
        "get_object_neighbourhood",
        "get_object_results",
        "rename_node",
        "check_model_integrity",
    }
    for fault in faults.values():
        assert fault.intended_tools and set(fault.intended_tools) <= treatment_tools, fault.id
        assert _template_key(fault) in SYMPTOMS, fault.id
        assert fault.needs_energyplus == (fault.layer == "results"), fault.id


def test_no_fault_or_task_expects_a_diagnosis_tool() -> None:
    registry = _registry()
    tools = [t for e in registry.faults for t in e.fault.intended_tools] + [
        t for s in registry.tasks for t in s.intended_tools
    ]
    assert "diagnose_symptom" not in tools


@needs_energyplus
def test_large_tags_are_on_the_models_with_more_than_1500_objects() -> None:
    for model in _available():
        count = len(list(_original(model.file).all_objects))
        assert ("large" in model.tags) == (count > LARGE_MIN_OBJECTS), (model.id, count)
        if any(tag.startswith("large_") for tag in model.tags):
            assert "large" in model.tags, model.id


@needs_energyplus
def test_silent_faults_and_their_controls_run_on_large_models_first() -> None:
    registry = _registry()
    specs = [(e.fault.id, e.fault.applies_to) for e in registry.faults if e.fault.id in SILENT]
    specs += [(s.id, s.applies_to) for s in registry.tasks if s.id in LARGE_CONTROLS]
    assert {i for i, _ in specs} == SILENT | LARGE_CONTROLS
    for spec_id, applies_to in specs:
        models = applicable_models(applies_to, _available())
        assert models and all("large" in m.tags for m in models), spec_id
        assert len(models) >= min(2, DEFAULT_MODELS_PER_TYPE), spec_id
    used = {e.fault.prompt_template for e in registry.faults if e.fault.id in SILENT}
    for spec in registry.tasks:
        if spec.id in LARGE_CONTROLS:
            assert spec.prompt_template in used, spec.id


@needs_energyplus
@pytest.mark.parametrize(("fault_id", "model_id"), _cases())
def test_prompt_passes_the_lint_and_injection_is_deterministic(fault_id: str, model_id: str) -> None:
    fault = _registry().fault(fault_id)
    doc = _fresh(model_id)
    injected = fault.inject(doc)
    assert injected == fault.inject(_fresh(model_id))
    assert injected.scope and injected.object_names and injected.field_names
    prompt = render_prompt(fault.prompt_template, {**default_prompt_values(doc), **injected.prompt_values})
    violations = lint_prompt(
        prompt, object_names=injected.object_names, field_names=injected.field_names, fault_id=fault.id
    )
    assert violations == [], prompt


@needs_energyplus
@pytest.mark.parametrize(("fault_id", "model_id"), _cases())
def test_verify_rejects_the_fault_and_wrong_fixes_and_accepts_repairs(fault_id: str, model_id: str) -> None:
    fault = _registry().fault(fault_id)
    original = _original(_model(model_id).file)

    def after(edit: Edit | None) -> bool:
        doc = _fresh(model_id)
        injected = fault.inject(doc)
        if edit is not None:
            edit(doc, injected)
        return fault.verify(doc, None, injected)

    assert after(None) is False
    assert after(_restore(original)) is True
    for repair in _alternatives(fault_id):
        assert after(repair) is True, repair.__name__
    wrong = _wrong_fixes(fault_id, original)
    assert len(wrong) >= 2
    for fix in wrong:
        assert after(fix) is False, fix.__name__


@needs_energyplus
@pytest.mark.parametrize(("fault_id", "model_id"), _cases())
def test_the_connection_check_does_not_see_the_fault(fault_id: str, model_id: str) -> None:
    """Recorded, not required: ``check_topology`` (idfkit 1.3.0) reports no finding the unmodified model lacks."""
    hvac = pytest.importorskip("idfkit.hvac")
    fault = _registry().fault(fault_id)
    before = {(f.code, f.message) for f in hvac.check_topology(_original(_model(model_id).file))}
    doc = _fresh(model_id)
    fault.inject(doc)
    assert [f.code for f in hvac.check_topology(doc) if (f.code, f.message) not in before] == []


# --- acceptance in EnergyPlus (slow) -----------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def runs(tmp_path_factory: pytest.TempPathFactory) -> Callable[[str, IDFDocument], SimulationResult]:
    """Design-day runs of instrumented models, one directory each, kept for the module."""
    root = tmp_path_factory.mktemp("silent")
    counter = iter(range(10_000))

    def run(label: str, doc: IDFDocument) -> SimulationResult:
        instrument(doc)
        return simulate(doc, design_day=True, output_dir=root / f"{next(counter):03d}-{label}")

    return run


@pytest.fixture(scope="module")
def reference(runs: Callable[[str, IDFDocument], SimulationResult]) -> Callable[[str], SimulationResult]:
    """The unmodified model's design-day run, once per model."""
    done: dict[str, SimulationResult] = {}

    def get(model_id: str) -> SimulationResult:
        if model_id not in done:
            done[model_id] = runs(model_id, _fresh(model_id))
        return done[model_id]

    return get


@needs_energyplus
@pytest.mark.slow
@pytest.mark.parametrize(("fault_id", "model_id"), _cases())
def test_fault_is_silent_in_energyplus_and_its_symptom_is_true(
    fault_id: str,
    model_id: str,
    runs: Callable[[str, IDFDocument], SimulationResult],
    reference: Callable[[str], SimulationResult],
) -> None:
    fault = _registry().fault(fault_id)
    base = reference(model_id)
    assert base.success and not base.errors.has_fatal

    doc = _fresh(model_id)
    injected = fault.inject(doc)
    faulty = runs(f"{model_id}-{fault_id}", doc)

    # (i) EnergyPlus completes; no new severe error.
    assert faulty.success and not faulty.errors.has_fatal
    assert faulty.errors.severe_count <= base.errors.severe_count

    # (ii) No message names a changed object or a changed node, unless the unmodified model's messages do.
    changed = {key.name for key in injected.scope} | {
        value for key, value in injected.details.items() if key.startswith("node")
    }
    assert names_mentioned(faulty, changed) <= names_mentioned(base, changed)

    # (iii) The prompt's symptom is true of the faulty model and false of the unmodified one.
    symptom = _symptom(fault)
    value, unmodified = symptom.measure(faulty), symptom.measure(base)
    assert symptom.holds(value, unmodified), (symptom.template, value, unmodified)
    assert not symptom.holds(unmodified, unmodified)

    # (iv) With the simulation in hand, verify still rejects the fault and accepts the repaired model, whose
    # simulation is the unmodified model's.
    assert fault.verify(doc, faulty, injected) is False
    repaired = _fresh(model_id)
    injected_again = fault.inject(repaired)
    _restore(_original(_model(model_id).file))(repaired, injected_again)
    assert fault.verify(repaired, base, injected_again) is True


@needs_energyplus
@pytest.mark.slow
def test_a_failed_simulation_is_never_a_fix(runs: Callable[[str, IDFDocument], SimulationResult]) -> None:
    """A repaired model that no longer simulates is not fixed, for every silent fault's verifier."""
    model_id = "RefBldgHospitalNew2004"
    broken = _fresh(model_id)
    for zone in list(broken.get_collection("Zone"))[:1]:
        broken.removeidfobject(zone)
    failed = runs("broken", broken)
    assert not failed.success or failed.errors.has_fatal
    for fault_id, applies in _cases():
        if applies != model_id:
            continue
        fault = _registry().fault(fault_id)
        doc = _fresh(model_id)
        injected = fault.inject(doc)
        _restore(_original(_model(model_id).file))(doc, injected)
        assert fault.verify(doc, None, injected) is True
        assert fault.verify(doc, failed, injected) is False
