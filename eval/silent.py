"""Silent faults: what "silent" means, and how the symptom a prompt states is measured.

The first full run found the baseline at the ceiling because the designed faults stop EnergyPlus with a message
that names the nodes. The fault types that import this module do not: the faulty model runs to completion with no
fatal error, no more severe errors than the unmodified model and no message naming what was changed. What remains
is a symptom in the results, and this module measures it, so that a test can check that the prompt a fault uses is
true of the faulty model and false of the unmodified one (``tests/test_eval_faults_silent.py``).

**Mode.** Everything here is measured from a design-day run (``simulate(..., design_day=True)``), the harness's
default when no ``--weather`` is given. Two things follow:

- Unmet hours come from the tabular report *SystemSummary / Time Setpoint Not Met*, which EnergyPlus fills for
  design days too. With two design days the facility total is at most 48 hours.
- Energy does **not** come from *AnnualBuildingUtilityPerformanceSummary*: its end uses are zero in a run with no
  weather period. It is read from end-use meters summed over the design days, which the model must report.
  ``instrument`` adds the ``Output:Meter`` objects (and the SQLite and summary-report outputs the reference
  buildings lack); outputs change nothing in the simulation. An agent that wants the same number has to ask for a
  meter, or run a weather file and read the annual table.

**A symptom is a comparison.** "Far too many" and "far too high" compare with what the building should do, so each
symptom has a measure and a margin over the unmodified model's value: half a design day of unmet hours, or one and
a half times the energy. The unmodified model exceeds itself by nothing, so the symptom is false of it by
construction; what the test establishes is that the faulty model clears the margin.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from eval.support import find, same

if TYPE_CHECKING:
    from idfkit import IDFObject
    from idfkit.document import AnyIDFDocument
    from idfkit.simulation.result import SimulationResult

LARGE_MIN_OBJECTS = 1500
"""A reference model is tagged ``large`` when it holds more objects than this."""

UNMET_MARGIN_HOURS = 12.0
"""Unmet-hour symptoms hold when the facility total exceeds the unmodified model's by half a design day."""
ENERGY_RATIO = 1.5
"""Energy symptoms hold when the end use is at least this many times the unmodified model's."""

METER_FREQUENCY = "Hourly"
END_USE_METERS: dict[str, tuple[str, ...]] = {
    "Heating": ("Heating:Electricity", "Heating:NaturalGas"),
    "Cooling": ("Cooling:Electricity",),
    "WaterSystems": ("WaterSystems:Electricity", "WaterSystems:NaturalGas"),
}
"""End use -> the meters ``instrument`` asks for. A fuel the model does not use only earns a warning."""


def instrument(doc: AnyIDFDocument) -> None:
    """Make ``doc`` report what the symptoms are measured from: tabular reports in the SQLite output and hourly
    end-use meters. Reporting objects only; the simulation is unchanged."""
    from idfkit.simulation import prep_outputs

    prep_outputs(doc)
    for sqlite in doc.get_collection("Output:SQLite"):
        sqlite["option_type"] = "SimpleAndTabular"
    for meters in END_USE_METERS.values():
        for meter in meters:
            doc.add("Output:Meter", key_name=meter, reporting_frequency=METER_FREQUENCY)


def unmet_hours(result: SimulationResult, column: str) -> float:
    """Facility hours of *Time Setpoint Not Met* in one column (``"During Heating"``, ``"During Cooling"``)."""
    return result.sql.get_tabular_float("SystemSummary", "Time Setpoint Not Met", "Facility", column)


def end_use_energy(result: SimulationResult, end_use: str) -> float:
    """Energy of one end use over the simulated design days, all fuels, in GJ (``instrument`` first)."""
    rows = result.sql.query(
        "SELECT SUM(v.Value) FROM ReportData v JOIN ReportDataDictionary d "
        "ON d.ReportDataDictionaryIndex = v.ReportDataDictionaryIndex "
        "WHERE d.IsMeter = 1 AND d.ReportingFrequency = ? AND d.Name LIKE ?",
        (METER_FREQUENCY, f"{end_use}:%"),
    )
    total = rows[0][0] if rows else None
    return float(total) / 1e9 if isinstance(total, int | float) else 0.0


@dataclass(frozen=True)
class Symptom:
    """What a symptom prompt claims, as a number read from a design-day run and a margin over the reference.

    ``kind`` is ``"hours"`` (holds when ``value >= reference + UNMET_MARGIN_HOURS``) or ``"energy"`` (holds when
    ``value >= ENERGY_RATIO * reference`` and the reference is not zero).
    """

    template: str
    kind: str
    measure: Callable[[SimulationResult], float]

    def holds(self, value: float, reference: float) -> bool:
        if self.kind == "hours":
            return value >= reference + UNMET_MARGIN_HOURS
        return reference > 0 and value >= ENERGY_RATIO * reference


def _hours(*columns: str) -> Callable[[SimulationResult], float]:
    return lambda result: sum(unmet_hours(result, column) for column in columns)


def _energy(end_use: str) -> Callable[[SimulationResult], float]:
    return lambda result: end_use_energy(result, end_use)


SYMPTOMS: dict[str, Symptom] = {
    s.template: s
    for s in (
        Symptom("symptom.unmet_cooling", "hours", _hours("During Cooling")),
        Symptom("symptom.unmet_setpoints", "hours", _hours("During Heating", "During Cooling")),
        Symptom("symptom.heating_energy_high", "energy", _energy("Heating")),
        Symptom("symptom.cooling_energy_high", "energy", _energy("Cooling")),
        Symptom("symptom.water_heating_energy_high", "energy", _energy("WaterSystems")),
    )
}
"""Prompt template key (``eval/prompts.toml``) -> how the symptom it states is measured."""


# --- the .err file ---------------------------------------------------------------------------------------------------


def messages(result: SimulationResult) -> list[str]:
    """Every warning, severe and fatal message of a run, with its continuation lines, case-folded."""
    errors = result.errors
    found: list[str] = []
    for message in (*errors.warnings, *errors.severe, *errors.fatal):
        found.append(" ".join((message.message, *message.details)).casefold())
    return found


def names_mentioned(result: SimulationResult, names: Iterable[str]) -> set[str]:
    """The ``names`` (objects or nodes) that some warning, severe or fatal message of the run contains."""
    texts = messages(result)
    return {name for name in names if name.strip() and any(name.casefold() in text for text in texts)}


# --- model facts the silent faults share -------------------------------------------------------------------------------


def zone_floor_area(doc: AnyIDFDocument, zone_name: str) -> float:
    """A zone's floor area from its surfaces; 0 when it cannot be computed."""
    from idfkit.geometry import calculate_zone_floor_area

    try:
        return float(calculate_zone_floor_area(doc, zone_name))
    except Exception:
        return 0.0


def setpoint_managers_on(doc: AnyIDFDocument, node: str) -> list[IDFObject]:
    """Every ``SetpointManager:*`` whose setpoint node, or node list, holds ``node``; sorted by (type, name)."""
    found: list[IDFObject] = []
    for obj_type in sorted(doc.keys(), key=str.casefold):
        if not obj_type.casefold().startswith("setpointmanager:"):
            continue
        for manager in sorted(doc.get_collection(obj_type), key=lambda o: o.name.casefold()):
            target = str(manager.data.get("setpoint_node_or_nodelist_name") or "").strip()
            node_list = find(doc, "NodeList", target)
            members = (
                [target]
                if node_list is None
                else [str(item.get("node_name") or "").strip() for item in node_list.extensible_items("nodes")]
            )
            if any(same(member, node) for member in members):
                found.append(manager)
    return found
