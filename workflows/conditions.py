"""
Transition conditions, stored as JSON on Transition.condition (SDLC report 4.2):

    {"field": "amount", "op": ">", "value": 50000}

`field` is "amount" (the Request.amount column) or "data.<key>" (a key of
Request.data). `value` is a number, or text compared with == or != only.

Week 3 validates the shape, so malformed rules are never stored. Week 9 adds:

    evaluate_condition(condition, request)  does this request meet it? (the engine, report 4.3)
    input_errors(conditions, request)       what a NEW request lacks for its routes to be judged
    route_errors(conditions)                twins that give some value no route, or two
    field_type_errors(conditions)           a field compared with both text and numbers

Comparison is strict: numbers as exact Decimals (50000 == 50000.00), text
with text; "3" is not 3, and true is not 1.

This module imports no models on purpose: models.py uses it as a field
validator, and services.py uses it for whole-definition checks.
"""

import math
import operator
import re
from collections import defaultdict
from decimal import Decimal
from itertools import pairwise

from django.core.exceptions import ValidationError

OPERATORS = {
    "==": operator.eq, "!=": operator.ne,
    ">": operator.gt, ">=": operator.ge, "<": operator.lt, "<=": operator.le,
}
ALLOWED_OPS = tuple(OPERATORS)

# Either the Request.amount column, or a key inside Request.data, e.g. "data.days".
FIELD_PATTERN = re.compile(r"^(amount|data\.[a-z_][a-z0-9_]*)$")


def condition_errors(condition) -> list[str]:
    """Return a list of problems with a condition. Empty list means valid.
    None means "no condition" and is valid."""
    if condition is None:
        return []
    if not isinstance(condition, dict):
        return ["condition must be a JSON object or null."]

    keys = set(condition)
    if keys != {"field", "op", "value"}:
        return [
            "condition must have exactly the keys field, op and value "
            f"(got: {', '.join(sorted(keys)) or 'none'})."
        ]

    errors = []
    field, op, value = condition["field"], condition["op"], condition["value"]
    if not isinstance(field, str) or not FIELD_PATTERN.match(field):
        errors.append('condition.field must be "amount" or "data.<key>" (lowercase key).')
    if op not in ALLOWED_OPS:
        errors.append(f"condition.op must be one of {', '.join(ALLOWED_OPS)}.")
    # bool is a subclass of int in Python; reject it explicitly.
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        errors.append("condition.value must be a number or a string.")
    elif isinstance(value, float) and not math.isfinite(value):
        errors.append("condition.value must be a finite number.")  # the admin's JSON accepts NaN
    elif isinstance(value, str) and op not in ("==", "!="):
        errors.append("condition.value is a string, so condition.op must be == or !=.")
    elif isinstance(value, str) and field == "amount":
        errors.append("amount is a number, so condition.value must be a number.")
    return errors


def validate_condition(condition) -> None:
    """Django field validator wrapper around condition_errors()."""
    errors = condition_errors(condition)
    if errors:
        raise ValidationError(errors)


# --- Evaluation (Week 9) ---------------------------------------------------------------


def _read(field: str, request):
    """The request's value for `field`, or None if it has none."""
    if field == "amount":
        return request.amount
    data = request.data if isinstance(request.data, dict) else {}  # a raw write can store a list
    return data.get(field.removeprefix("data."))


def _number(value) -> Decimal | None:
    """`value` as a finite Decimal, or None if it is not a number."""
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        return None
    number = Decimal(str(value))  # str first: Decimal(0.1) would keep float noise
    return number if number.is_finite() else None


def _operands(condition: dict, value) -> tuple | None:
    """(value, the condition's value), ready for its operator, or None if
    `value` cannot be compared with it: missing, or of the wrong type."""
    expected = condition["value"]
    if isinstance(expected, str):
        return (value, expected) if isinstance(value, str) else None
    number = _number(value)
    return None if number is None else (number, Decimal(str(expected)))


def _holds(condition: dict, value) -> bool:
    operands = _operands(condition, value)
    return operands is not None and OPERATORS[condition["op"]](*operands)


def evaluate_condition(condition, request) -> bool:
    """Does `request` meet `condition`? No condition: always. A value that is
    missing or of the wrong type meets no condition, not even "!=", and
    neither does a condition written around validation (raw SQL): fail
    closed, so such a request matches no route instead of the wrong one."""
    if condition is None:
        return True
    return not condition_errors(condition) and _holds(condition, _read(condition["field"], request))


def input_errors(conditions, request) -> list[str]:
    """What a new request lacks for its workflow's conditions (all valid) to be
    judged. Checked at creation: an expense without an amount is refused at
    once instead of stalling at its manager, where no route would fit it."""
    kinds = {
        c["field"]: "text" if isinstance(c["value"], str) else "a number"
        for c in conditions
        if c is not None and _operands(c, _read(c["field"], request)) is None
    }
    return [
        f"{field} is required, as {kind}: this workflow routes on it."
        for field, kind in sorted(kinds.items())
    ]


def route_errors(conditions: list[dict]) -> list[str]:
    """Twins (transitions with one name and one source state) need exactly one
    condition to hold for every value. Checked when all of them read the same
    field: probing each boundary, the gaps between boundaries and beyond the
    outermost ones covers every value, because no condition changes its
    answer between two boundaries. amount < 50000 / amount > 50000 leaves
    50000 with no route; <= 50000 / >= 50000 gives it two. Twins on different
    fields are judged at run time (the engine refuses 0 or 2+ matches)."""
    fields = {c["field"] for c in conditions}
    texts = [c["value"] for c in conditions if isinstance(c["value"], str)]
    if len(fields) != 1 or 0 < len(texts) < len(conditions):  # mixed: field_type_errors()
        return []
    field = fields.pop()
    if texts:  # the last probe is longer than every value, so equals none of them
        probes = {repr(v): v for v in texts} | {"any other text": "\0".join(texts) + "\0"}
    else:
        cuts = sorted({Decimal(str(c["value"])) for c in conditions})
        points = {*cuts, *((a + b) / 2 for a, b in pairwise(cuts)), cuts[0] - 1, cuts[-1] + 1}
        probes = {str(p): p for p in sorted(points) if field != "amount" or p >= 0}  # no negative amounts
    fits = {label: sum(_holds(c, probe) for c in conditions) for label, probe in probes.items()}
    return [f"{field} = {label} fits {n or 'none'} of them" for label, n in fits.items() if n != 1]


def field_type_errors(conditions) -> list[str]:
    """A field compared with text in one condition and a number in another
    could never satisfy input_errors(): no request could be created."""
    kinds = defaultdict(set)
    for c in conditions:
        kinds[c["field"]].add(isinstance(c["value"], str))
    return [
        f"Conditions compare {field} with both text and numbers; no request could meet them all."
        for field, both in sorted(kinds.items()) if len(both) > 1
    ]
