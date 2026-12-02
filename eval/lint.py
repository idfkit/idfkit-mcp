"""Prompt lint (FR-042b, contract "Rules").

A rendered prompt fails when it contains, case-insensitively:

- the injected object's name,
- the field name (as written, and with underscores and spaces swapped),
- the fault id (as written, and with underscores, hyphens and spaces swapped),
- a word starting with "fault", "injected" or "bug" ("faults", "faulty", "bugs" fail; "default" and "debug" do
  not, because they do not start with a banned word).

**The answer instruction.** A question prompt must end with the one fixed instruction that tells the agent how to
give its answer (``answers.ANSWER_INSTRUCTION``), must contain it once, and may carry the list hint
(``answers.LIST_INSTRUCTION``) only directly before it. No other prompt may contain either. The instruction is a
constant, and a task has one rendered prompt that both conditions receive, so the instruction cannot differ
between conditions; the lint makes sure no template words it differently. Pass ``question=True`` or ``False`` to
check it; ``None`` leaves it unchecked.

Templates are linted before rendering with ``lint_template``: banned words and the fault id only, since object and
field names are known only after injection.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal

from eval.answers import ANSWER_INSTRUCTION, ANSWER_PREFIX, LIST_INSTRUCTION

BANNED_WORDS = ("fault", "injected", "bug")

_BANNED = re.compile(r"\b(" + "|".join(BANNED_WORDS) + r")", re.IGNORECASE)

ViolationKind = Literal["object_name", "field_name", "fault_id", "banned_word", "answer_instruction"]


@dataclass(frozen=True)
class LintViolation:
    """One reason a prompt fails the lint."""

    kind: ViolationKind
    term: str

    def __str__(self) -> str:
        if self.kind == "answer_instruction":
            return f"answer instruction: {self.term}"
        return f"prompt contains {self.kind.replace('_', ' ')} {self.term!r}"


class PromptLintError(Exception):
    """A prompt failed the lint (exit code 2)."""

    def __init__(self, label: str, prompt: str, violations: list[LintViolation]) -> None:
        self.label = label
        self.prompt = prompt
        self.violations = violations
        reasons = "; ".join(str(v) for v in violations)
        super().__init__(f"{label}: {reasons}: {prompt!r}")


def lint_prompt(
    prompt: str,
    *,
    object_names: Iterable[str] = (),
    field_names: Iterable[str] = (),
    fault_id: str | None = None,
    question: bool | None = None,
) -> list[LintViolation]:
    """Every reason ``prompt`` fails the lint; empty when it passes."""
    violations = [LintViolation("banned_word", m.group(0)) for m in _BANNED.finditer(prompt)]
    folded = prompt.casefold()
    for name in object_names:
        if name.strip() and name.casefold() in folded:
            violations.append(LintViolation("object_name", name))
    for name in field_names:
        if any(variant in folded for variant in _variants(name, "_ ")):
            violations.append(LintViolation("field_name", name))
    if fault_id is not None and any(variant in folded for variant in _variants(fault_id, "_- ")):
        violations.append(LintViolation("fault_id", fault_id))
    if question is not None:
        violations += _answer_instruction(prompt, question=question)
    return violations


def _answer_instruction(prompt: str, *, question: bool) -> list[LintViolation]:
    def bad(reason: str) -> list[LintViolation]:
        return [LintViolation("answer_instruction", reason)]

    text = prompt.rstrip()
    if not question:
        if ANSWER_PREFIX.casefold() in text.casefold() or LIST_INSTRUCTION in text:
            return bad("only a question prompt may ask for an answer line")
        return []
    if not text.endswith(ANSWER_INSTRUCTION):
        return bad(f"a question prompt must end with {ANSWER_INSTRUCTION!r}")
    before = text[: -len(ANSWER_INSTRUCTION)]
    if ANSWER_PREFIX.casefold() in before.casefold():
        return bad("the instruction must appear once, at the end")
    if LIST_INSTRUCTION in before and not before.rstrip().endswith(LIST_INSTRUCTION):
        return bad(f"{LIST_INSTRUCTION!r} must directly precede the instruction")
    if before.count(LIST_INSTRUCTION) > 1:
        return bad(f"{LIST_INSTRUCTION!r} must appear once")
    return []


def lint_template(template: str, *, fault_id: str | None = None, question: bool | None = None) -> list[LintViolation]:
    """Lint an unrendered template: banned words, the fault id and, when ``question`` is given, the answer
    instruction."""
    return lint_prompt(template, fault_id=fault_id, question=question)


def check_prompt(
    label: str,
    prompt: str,
    *,
    object_names: Iterable[str] = (),
    field_names: Iterable[str] = (),
    fault_id: str | None = None,
    question: bool | None = None,
) -> None:
    """Raise ``PromptLintError`` when ``prompt`` fails the lint."""
    violations = lint_prompt(
        prompt, object_names=object_names, field_names=field_names, fault_id=fault_id, question=question
    )
    if violations:
        raise PromptLintError(label, prompt, violations)


def _variants(term: str, separators: str) -> set[str]:
    """``term`` case-folded, plus each spelling with its separators replaced by each other separator."""
    folded = term.strip().casefold()
    if not folded:
        return set()
    variants = {folded}
    for old in separators:
        for new in separators:
            if old != new:
                variants.add(folded.replace(old, new))
    return variants
