"""The definition validator (Week 3) and the conditions (Week 9). Pure
functions, no database."""

import copy
from decimal import Decimal
from types import SimpleNamespace

import pytest

from workflows.conditions import condition_errors, evaluate_condition, input_errors
from workflows.definitions import BUILT_IN, LEAVE_APPROVAL
from workflows.services import validate_definition

ROLES = {"EMPLOYEE", "MANAGER", "FINANCE", "ADMIN"}


def leave():
    return copy.deepcopy(LEAVE_APPROVAL)


def problems_for(defn):
    return validate_definition(defn, ROLES)


@pytest.mark.parametrize("definition", BUILT_IN, ids=lambda d: d["name"])
def test_builtin_definitions_are_valid(definition):
    assert problems_for(definition) == []


def _two_initial(d):
    d["states"][1]["is_initial"] = True


def _no_initial(d):
    d["states"][0]["is_initial"] = False


def _no_final(d):
    for s in d["states"]:
        s["is_final"] = False


def _unknown_state(d):
    d["transitions"][0]["to_state"] = "PENDNG"


def _unknown_role(d):
    d["transitions"][1]["allowed_roles"] = ["MANGER"]


def _no_roles(d):
    d["transitions"][1]["allowed_roles"] = []


def _exit_from_final(d):
    d["transitions"].append(
        {"name": "reopen", "from_state": "APPROVED", "to_state": "PENDING", "allowed_roles": ["MANAGER"]}
    )


def _unreachable_state(d):
    d["states"].append({"name": "ARCHIVED", "is_final": True})


def _dead_end(d):
    # PENDING loses both exits: requests submitted would be stuck forever.
    d["transitions"] = [d["transitions"][0]]


def _duplicate_state(d):
    d["states"].append({"name": "PENDING"})


def _bad_names(d):
    d["states"][1]["name"] = "pending"
    d["transitions"][0]["name"] = "Submit"


def _ambiguous_twin(d):
    # Two "approve" actions from PENDING with no condition to choose between them.
    d["transitions"].append(
        {"name": "approve", "from_state": "PENDING", "to_state": "REJECTED", "allowed_roles": ["MANAGER"]}
    )


def _initial_and_final(d):
    d["states"][0]["is_final"] = True


def _self_loop(d):
    d["transitions"][0]["to_state"] = "DRAFT"


def _duplicate_transition(d):
    d["transitions"].append(dict(d["transitions"][0]))


def _bad_condition(d):
    d["transitions"][1]["condition"] = {"field": "amount", "op": "=>", "value": 5}


def twins(d, first, second):
    """Two 'approve' routes from PENDING, told apart by these conditions."""
    d["transitions"][1]["condition"] = first
    d["transitions"].append({"name": "approve", "from_state": "PENDING", "to_state": "REJECTED",
                             "allowed_roles": ["MANAGER"], "condition": second})
    return d


def amount(op, value=50000):
    return {"field": "amount", "op": op, "value": value}


def kind(op, value):
    return {"field": "data.type", "op": op, "value": value}


def _route_gap(d):
    twins(d, amount("<"), amount(">"))  # an off-by-one at the limit


def _route_overlap(d):
    twins(d, amount("<="), amount(">="))


def _text_route_gap(d):
    twins(d, kind("==", "sick"), kind("==", "annual"))


def _text_and_number(d):
    twins(d, kind("==", "sick"), kind(">", 3))


@pytest.mark.parametrize(
    "break_it, expected_fragment",
    [
        (_two_initial, "Exactly one state must be initial (found 2)"),
        (_no_initial, "Exactly one state must be initial (found 0)"),
        (_no_final, "At least one state must be final"),
        (_unknown_state, "to_state 'PENDNG' is not a state"),
        (_unknown_role, "unknown role(s) MANGER"),
        (_no_roles, "needs at least one allowed role"),
        (_exit_from_final, "final state APPROVED cannot have outgoing transitions"),
        (_unreachable_state, "State ARCHIVED cannot be reached"),
        (_dead_end, "State PENDING is not final but has no outgoing transitions"),
        (_duplicate_state, "State PENDING is defined more than once"),
        (_bad_names, "must be UPPER_SNAKE_CASE"),
        (_ambiguous_twin, "each of them needs a condition"),
        (_initial_and_final, "State DRAFT cannot be both initial and final"),
        (_self_loop, "from_state and to_state must differ"),
        (_duplicate_transition, "duplicate of an earlier transition DRAFT --submit--> PENDING"),
        (_bad_condition, "condition.op must be one of"),
        (_route_gap, "amount = 50000 fits none of them"),
        (_route_overlap, "amount = 50000 fits 2 of them"),
        (_text_route_gap, "data.type = any other text fits none of them"),
        (_text_and_number, "compare data.type with both text and numbers"),
    ],
    ids=lambda v: v.__name__.strip("_") if callable(v) else None,
)
def test_broken_definitions_are_rejected_with_a_clear_reason(break_it, expected_fragment):
    defn = leave()
    break_it(defn)

    problems = problems_for(defn)

    assert any(expected_fragment in p for p in problems), problems


def test_validator_reports_every_problem_at_once():
    defn = leave()
    _no_final(defn)
    _unknown_role(defn)
    _bad_condition(defn)

    assert len(problems_for(defn)) >= 3


@pytest.mark.parametrize(
    "first, second",
    [
        (amount("<="), amount(">")),  # the expense rule
        (kind("==", "sick"), kind("!=", "sick")),
        (amount("==", 0), amount(">", 0)),  # amounts are never negative, so nothing is left out
    ],
    ids=["amount", "text", "zero"],
)
def test_twins_that_give_every_value_one_route_are_allowed(first, second):
    assert problems_for(twins(leave(), first, second)) == []


@pytest.mark.parametrize(
    "condition, ok",
    [
        (None, True),
        ({"field": "amount", "op": ">", "value": 50000}, True),
        ({"field": "data.days", "op": "<=", "value": 3}, True),
        ({"field": "data.type", "op": "==", "value": "sick"}, True),
        ({"field": "amount", "op": ">", "value": True}, False),  # bool is not a number here
        ({"field": "amount", "op": ">", "value": "50000"}, False),  # string with >
        ({"field": "salary", "op": ">", "value": 1}, False),  # unknown field
        ({"field": "amount", "op": ">"}, False),  # missing key
        ([1, 2, 3], False),
        (amount("<", 0.5), True),
        (amount("<", float("nan")), False),  # the admin's JSON field accepts NaN
        (amount("==", "high"), False),  # amount is a number: this could never hold
    ],
)
def test_condition_shape_validation(condition, ok):
    assert (condition_errors(condition) == []) is ok


# --- Evaluation (Week 9) ---------------------------------------------------------------


def req(amount=None, **data):
    return SimpleNamespace(amount=amount, data=data)


@pytest.mark.parametrize(
    "condition, request_, holds",
    [
        (None, req(), True),  # no condition: always
        (amount("<="), req(Decimal("50000.00")), True),  # TC09: AT the limit stays with the manager
        (amount(">"), req(Decimal("50000.00")), False),
        (amount(">"), req(Decimal("50000.01")), True),  # TC10
        (amount("==", 0.1), req(Decimal("0.1")), True),  # exact decimals, no float noise
        (amount(">"), req(None), False),  # missing: fails closed ...
        (amount("!=", 0), req(None), False),  # ... even for !=
        ({"field": "data.days", "op": ">", "value": 3}, req(days=5), True),
        ({"field": "data.days", "op": ">", "value": 3}, req(days="5"), False),  # "5" is not 5
        ({"field": "data.days", "op": ">", "value": 0}, req(days=True), False),  # true is not 1
        ({"field": "data.days", "op": ">", "value": 3}, SimpleNamespace(amount=None, data=[5]), False),
        (kind("==", "sick"), req(type="sick"), True),
        (kind("==", "sick"), req(type="Sick"), False),
        (kind("!=", "sick"), req(), False),
        ({"field": "amount", "op": "=>", "value": 1}, req(5), False),  # written around validation
    ],
)
def test_evaluate_condition(condition, request_, holds):
    assert evaluate_condition(condition, request_) is holds


@pytest.mark.parametrize(
    "request_, problems",
    [
        (req(85000, type="sick"), []),
        (req(None, type="sick"), ["amount is required, as a number: this workflow routes on it."]),
        (req(1, type=3), ["data.type is required, as text: this workflow routes on it."]),
    ],
)
def test_a_new_request_must_carry_what_its_routes_read(request_, problems):
    assert input_errors([None, amount(">"), kind("==", "sick")], request_) == problems
