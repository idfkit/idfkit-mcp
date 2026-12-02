"""Designed results fault, silent: a boiler with a thermal efficiency of 0.2.

**Inject.** The first ``Boiler:HotWater`` (by name) gets ``nominal_thermal_efficiency = 0.2``. Loads, flows and
temperatures do not change; the boiler burns four times the fuel.

**Symptom** (design-day run): the heating end use, summed from its meters over the design days, is three to five
times the unmodified model's. EnergyPlus reports nothing. In a design-day run the annual end-use table is all
zeros, so the number has to come from a meter (``eval.silent.instrument``) or from a run with a weather file.

**Verify.** The plant loop side that held the boiler still holds a ``Boiler:HotWater``, and every boiler on it
has an efficiency of at least 0.7, or the original value where that was lower. Restoring the value passes, and so
does any plausible efficiency or a replacement boiler. A result whose simulation failed is never a fix. Works the
same in design-day and weather runs.

**Connection check.** Not a connection fault: ``idfkit.hvac.check_topology`` reports nothing.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from eval.model import FaultType, InjectedFault, ObjectKey
from eval.support import (
    check_result_if_given,
    find,
    key_of,
    numeric,
    plant_side,
    prompts_template,
    same,
    side_component_types,
    side_of_component,
    sorted_objects,
)

if TYPE_CHECKING:
    from idfkit.document import AnyIDFDocument
    from idfkit.simulation.result import SimulationResult

SYMPTOM = "symptom.heating_energy_high"
BOILER = "Boiler:HotWater"
FIELD = "nominal_thermal_efficiency"
LOW = 0.2
PLAUSIBLE = 0.7


def inject(doc: AnyIDFDocument) -> InjectedFault:
    for boiler in sorted_objects(doc, BOILER):
        located = side_of_component(doc, BOILER, boiler.name)
        original = numeric(boiler, FIELD)
        if located is None or original is None or original <= 2 * LOW:
            continue
        boiler[FIELD] = LOW
        side = located[0]
        return InjectedFault(
            scope=[key_of(boiler)],
            object_names=[boiler.name, side.loop_name],
            field_names=[FIELD],
            details={"loop": side.loop_name, "side": side.side, "floor": str(min(PLAUSIBLE, original))},
        )
    raise ValueError("no hot-water boiler on a plant loop")


def _boilers(doc: AnyIDFDocument, injected: InjectedFault) -> list[ObjectKey]:
    d = injected.details
    side = plant_side(doc, d["loop"], "supply" if d["side"] == "supply" else "demand")
    entries = side_component_types(doc, side) if side is not None else []
    return [ObjectKey(BOILER, e.name) for e in entries if same(e.object_type, BOILER)]


def verify(doc: AnyIDFDocument, result: SimulationResult | None, injected: InjectedFault) -> bool:
    if not check_result_if_given(result):
        return False
    boilers = _boilers(doc, injected)
    floor = float(injected.details["floor"])
    for key in boilers:
        boiler = find(doc, BOILER, key.name)
        value = numeric(boiler, FIELD) if boiler is not None else None
        if value is None or value < floor or value > 1.0:
            return False
    return bool(boilers)


def repair_scope(doc: AnyIDFDocument, injected: InjectedFault) -> set[ObjectKey]:
    return set(_boilers(doc, injected))


FAULT = FaultType(
    id="boiler_low_efficiency",
    layer="results",
    description="A hot-water boiler's nominal thermal efficiency is 0.2.",
    held_out=False,
    applies_to=["large_hot_water"],
    intended_tools=["get_object_results", "get_hvac_topology"],
    prompt_template=prompts_template(SYMPTOM),
    needs_energyplus=True,
    inject=inject,
    verify=verify,
    repair_scope=repair_scope,
)
