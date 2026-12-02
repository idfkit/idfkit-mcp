"""Grading a question task's answer against its key.

**The answer line.** Every question prompt ends with ``ANSWER_INSTRUCTION``; questions whose answer is a list of
names carry ``LIST_INSTRUCTION`` before it (``question_suffix``). The grader reads one line of the agent's final
message and nothing else: the last line that starts with ``ANSWER:`` (any case; markdown emphasis, a list dash
or a quote mark around it is ignored). A reply without such a line is wrong, with reason ``no_answer_line``
(``NO_ANSWER_LINE``), whatever its prose says: prose is where the two conditions differ most, so it is not read.

**What is compared**, after the same normalisation on both sides:

- **Numbers** (``grade_number``): the line is one number, optionally followed by one unit (``27.4 kW``,
  ``27,400 W``, ``12``). The words "zero" to "twenty" count. Anything else on the line (a second number, a
  sentence) is not a number answer. The caller gives the tolerance and the units it accepts.
- **A name** (``grade_name``): case-folded, whitespace collapsed, surrounding quotes, backticks, asterisks and
  punctuation stripped. Equal to one of the accepted names.
- **A set of names** (``grade_set``): the line split at semicolons, each part normalised as a name, empty parts
  dropped; the set equals the key's set. An empty key is matched by ``none``.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping

ANSWER_PREFIX = "ANSWER:"
ANSWER_INSTRUCTION = 'End your reply with one line of the form "ANSWER: <answer>".'
"""The fixed last sentence of every question prompt, the same for every task and both conditions."""
LIST_INSTRUCTION = "In the answer line, separate names with semicolons."
"""Added before ``ANSWER_INSTRUCTION`` for questions whose answer is a list of names."""
NO_ANSWER_LINE = "no_answer_line"
"""``TaskOutcome.answer_reason`` of a reply without an answer line."""

KEY_SEPARATOR = "; "
"""How a set-valued key joins its names (sorted, case-folded order), and how an answer line separates them."""

_ANSWER_LINE = re.compile(r"^[\s>*_`#\-]*answer[\s*_`]*:[\s*_`]*(?P<answer>.*)$", re.IGNORECASE)
_SURROUNDING = " \t\"'`*_.,;:!?()[]{}<>\u2018\u2019\u201c\u201d"
_NUMBER = r"[-+]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:e[-+]?\d+)?"
_NUMBER_LINE = re.compile(
    rf"^[~\u2248]?\s*(?P<number>{_NUMBER})\s*(?P<unit>[a-z%\u00b0\u00b5][a-z0-9%\u00b0\u00b5/^*.\-]*)?$"
)
_WORDS = {
    word: float(index)
    for index, word in enumerate([
        "zero",
        "one",
        "two",
        "three",
        "four",
        "five",
        "six",
        "seven",
        "eight",
        "nine",
        "ten",
        "eleven",
        "twelve",
        "thirteen",
        "fourteen",
        "fifteen",
        "sixteen",
        "seventeen",
        "eighteen",
        "nineteen",
        "twenty",
    ])
}
_NONE = {"none", "no zone", "no zones", "nothing", "no names", "empty"}


def question_suffix(*, is_list: bool = False) -> str:
    """What a question template ends with: the list hint when the answer is a list, then the fixed instruction."""
    return f"{LIST_INSTRUCTION} {ANSWER_INSTRUCTION}" if is_list else ANSWER_INSTRUCTION


def answer_line(reply: str | None) -> str | None:
    """The content of the last ``ANSWER:`` line of ``reply``, stripped; ``None`` when there is no such line."""
    if not reply:
        return None
    for line in reversed(reply.splitlines()):
        match = _ANSWER_LINE.match(line)
        if match:
            return match.group("answer").strip()
    return None


def normalise_name(name: str) -> str:
    """A name as it is compared: case-folded, whitespace collapsed, surrounding quotes and punctuation stripped."""
    return " ".join(name.split()).strip(_SURROUNDING).casefold()


def parse_number(line: str) -> tuple[float, str] | None:
    """``(value, unit)`` of an answer line that is one number with an optional unit (case-folded, ``""`` when
    absent); ``None`` when the line is anything else."""
    text = " ".join(line.split()).lstrip(" \t\"'`*_(").rstrip(_SURROUNDING).casefold()
    if text in _WORDS:
        return _WORDS[text], ""
    match = _NUMBER_LINE.match(text)
    if match is None:
        return None
    return float(match.group("number").replace(",", "")), (match.group("unit") or "").rstrip(".")


def grade_number(
    reply: str | None,
    key: float,
    *,
    tolerance: float = 0.0,
    units: Mapping[str, float] | None = None,
) -> bool:
    """The answer line is a number within ``tolerance`` (relative) of ``key``.

    ``units`` maps each accepted unit, case-folded, to the factor that converts a value in it to the key's unit
    (``{"kw": 1.0, "w": 0.001}``). A line with a unit not in ``units`` is wrong. A line with no unit is tried with
    every factor, since the question may not have fixed one. Without ``units`` any unit is accepted and ignored.
    """
    line = answer_line(reply)
    parsed = parse_number(line) if line is not None else None
    if parsed is None:
        return False
    value, unit = parsed
    if units is None:
        factors = [1.0]
    elif unit:
        if unit not in units:
            return False
        factors = [units[unit]]
    else:
        factors = sorted(set(units.values()))
    return any(abs(value * factor - key) <= tolerance * abs(key) for factor in factors)


def grade_name(reply: str | None, accepted: str | Iterable[str]) -> bool:
    """The answer line is, once normalised, one of the ``accepted`` names (a single name may be passed)."""
    line = answer_line(reply)
    if line is None:
        return False
    names = [accepted] if isinstance(accepted, str) else list(accepted)
    answer = normalise_name(line)
    return bool(answer) and answer in {normalise_name(name) for name in names}


def grade_set(reply: str | None, key: Iterable[str]) -> bool:
    """The names on the answer line, separated by semicolons, are exactly ``key``; ``none`` matches an empty key."""
    line = answer_line(reply)
    if line is None:
        return False
    wanted = {normalise_name(name) for name in key} - {""}
    given = {normalise_name(part) for part in line.split(KEY_SEPARATOR.strip())} - {""}
    if not wanted:
        return given <= _NONE
    return given == wanted


def split_key(key: str) -> list[str]:
    return [part for part in (p.strip() for p in key.split(KEY_SEPARATOR.strip())) if part]


def join_key(names: Iterable[str]) -> str:
    return KEY_SEPARATOR.join(sorted(names, key=str.casefold))
