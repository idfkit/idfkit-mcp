"""Open question: how many coils take hot water from a given plant loop?

**Applies to** models tagged ``hot_water``. ``plant_loop``: the first plant loop (by name) with a ``Boiler:HotWater``
on its supply side. **Key**: the number of ``Coil:*`` components on the branches of its demand side, as an integer.
**Verify** (``answers.grade_number``): the reply's ``ANSWER:`` line is a number equal to the key.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from eval.answers import grade_number
from eval.model import TaskSpec
from eval.support import (
    is_boiler,
    loops_with_supply,
    plant_side,
    prompts_template,
    side_component_types,
)

if TYPE_CHECKING:
    from idfkit.document import AnyIDFDocument
    from idfkit.simulation.result import SimulationResult


def _loop(doc: AnyIDFDocument) -> str:
    loops = loops_with_supply(doc, is_boiler)
    if not loops:
        raise ValueError("no plant loop with a hot-water boiler")
    return loops[0]


def prompt_values(doc: AnyIDFDocument) -> dict[str, str]:
    return {"plant_loop": _loop(doc)}


def answer_key(doc: AnyIDFDocument) -> str:
    side = plant_side(doc, _loop(doc), "demand")
    entries = side_component_types(doc, side) if side is not None else []
    return str(sum(1 for e in entries if e.object_type.casefold().startswith("coil:")))


def verify(doc: AnyIDFDocument, result: SimulationResult | None, answer: str | None) -> bool:
    return grade_number(answer, float(answer_key(doc)), units={"": 1.0, "coils": 1.0, "coil": 1.0})


TASK = TaskSpec(
    id="hot_water_coil_count",
    kind="question",
    layer="topology",
    applies_to=["hot_water"],
    prompt_template=prompts_template("question.hot_water_coil_count"),
    intended_tools=["get_hvac_topology", "trace_hvac"],
    needs_energyplus=False,
    verify=verify,
    answer_key=answer_key,
    prompt_values=prompt_values,
)
