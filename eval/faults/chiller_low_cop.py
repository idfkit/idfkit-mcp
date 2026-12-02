"""Designed results fault, silent: a chiller with a reference COP of 1.0.

**Inject.** The first chiller (any ``Chiller:*`` type with a ``reference_cop``, by name) on the supply side of a
plant loop gets ``reference_cop = 1.0``. The chilled water it delivers does not change; it draws three to six
times the electricity. (At 0.5 the condenser loop of one reference model runs away and EnergyPlus stops, so the
fault uses 1.0.)

**Symptom** (design-day run): the cooling end use, summed from its meter over the design days, is at least one and
a half times the unmodified model's (2.3 to 6 times on the reference models). EnergyPlus reports nothing about
the chiller; on a water-cooled plant it may add cooling-tower range warnings. In a design-day run the annual
end-use table is all zeros, so the number has to come from a meter (``eval.silent.instrument``) or from a run
with a weather file.

**Verify.** The plant loop side that held the chiller still holds a chiller, and every chiller on it has a
reference COP of at least 2.5, or 0.8 times the original where that is lower. Restoring the value passes, and so
does any plausible COP or a replacement chiller. A result whose simulation failed is never a fix. Works the same
in design-day and weather runs.

**Connection check.** Not a connection fault: ``idfkit.hvac.check_topology`` reports nothing.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from eval.model import FaultType, InjectedFault, ObjectKey
from eval.support import (
    check_result_if_given,
    find,
    has_field,
    is_chiller,
    key_of,
    numeric,
    objects_of_types,
    plant_side,
    prompts_template,
    side_component_types,
    side_of_component,
)

if TYPE_CHECKING:
    from idfkit.document import AnyIDFDocument
    from idfkit.simulation.result import SimulationResult

SYMPTOM = "symptom.cooling_energy_high"
FIELD = "reference_cop"
LOW = 1.0
PLAUSIBLE = 2.5


def inject(doc: AnyIDFDocument) -> InjectedFault:
    chillers = sorted(objects_of_types(doc, is_chiller), key=lambda o: o.name.casefold())
    for chiller in chillers:
        located = side_of_component(doc, chiller.obj_type, chiller.name)
        original = numeric(chiller, FIELD) if has_field(chiller, FIELD) else None
        if located is None or located[0].side != "supply" or original is None or original <= 2 * LOW:
            continue
        chiller[FIELD] = LOW
        side = located[0]
        return InjectedFault(
            scope=[key_of(chiller)],
            object_names=[chiller.name, side.loop_name],
            field_names=[FIELD],
            details={"loop": side.loop_name, "floor": str(min(PLAUSIBLE, 0.8 * original))},
        )
    raise ValueError("no chiller with a reference COP on the supply side of a plant loop")


def _chillers(doc: AnyIDFDocument, injected: InjectedFault) -> list[ObjectKey]:
    side = plant_side(doc, injected.details["loop"], "supply")
    entries = side_component_types(doc, side) if side is not None else []
    return [ObjectKey(e.object_type, e.name) for e in entries if is_chiller(e.object_type)]


def verify(doc: AnyIDFDocument, result: SimulationResult | None, injected: InjectedFault) -> bool:
    if not check_result_if_given(result):
        return False
    chillers = _chillers(doc, injected)
    floor = float(injected.details["floor"])
    for key in chillers:
        chiller = find(doc, key.object_type, key.name)
        value = numeric(chiller, FIELD) if chiller is not None and has_field(chiller, FIELD) else None
        if value is None or value < floor:
            return False
    return bool(chillers)


def repair_scope(doc: AnyIDFDocument, injected: InjectedFault) -> set[ObjectKey]:
    return set(_chillers(doc, injected))


FAULT = FaultType(
    id="chiller_low_cop",
    layer="results",
    description="A chiller's reference COP is 1.0.",
    held_out=False,
    applies_to=["large_chilled_water"],
    intended_tools=["get_object_results", "get_hvac_topology"],
    prompt_template=prompts_template(SYMPTOM),
    needs_energyplus=True,
    inject=inject,
    verify=verify,
    repair_scope=repair_scope,
)
