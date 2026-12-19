"""
Built-in workflow definitions, as DATA.

These dicts are exactly what an admin would POST to /api/workflows/. They
live in code only so `seed_demo` can recreate the demo; the engine itself
knows nothing about leave or expenses.

Leave approval (SDLC report, section 4.3):

    DRAFT --submit--> PENDING --approve--> APPROVED
                         |
                         +----reject-----> REJECTED

Expense approval (report 3.4 and 4.3; FR7), Week 9. The two "approve" routes
from PENDING_MANAGER are told apart by their conditions; the limit is data,
so changing it means copying the workflow, not changing code:

    DRAFT --submit--> PENDING_MANAGER --approve [amount <= 50,000]--> APPROVED
                         |       |
                         |       +--approve [amount > 50,000]--> PENDING_FINANCE --approve--> APPROVED
                         |                                             |
                         +--reject--> REJECTED <--------reject---------+
"""

from accounts.models import RoleName

LEAVE_APPROVAL = {
    "name": "Leave approval",
    "description": "Employee submits a leave request; their team manager approves or rejects it.",
    "is_active": True,
    "states": [
        {"name": "DRAFT", "is_initial": True},
        {"name": "PENDING"},
        {"name": "APPROVED", "is_final": True},
        {"name": "REJECTED", "is_final": True},
    ],
    "transitions": [
        {
            "name": "submit",
            "from_state": "DRAFT",
            "to_state": "PENDING",
            "allowed_roles": [RoleName.EMPLOYEE],
        },
        {
            "name": "approve",
            "from_state": "PENDING",
            "to_state": "APPROVED",
            "allowed_roles": [RoleName.MANAGER],
        },
        {
            "name": "reject",
            "from_state": "PENDING",
            "to_state": "REJECTED",
            "allowed_roles": [RoleName.MANAGER],
        },
    ],
}

FINANCE_LIMIT = 50000  # NPR (report 3.4)

EXPENSE_APPROVAL = {
    "name": "Expense approval",
    "description": (
        "Employee submits an expense claim; their team manager approves or rejects it. "
        f"Claims above NPR {FINANCE_LIMIT:,} then need finance approval as well."
    ),
    "is_active": True,
    "states": [
        {"name": "DRAFT", "is_initial": True},
        {"name": "PENDING_MANAGER"},
        {"name": "PENDING_FINANCE"},
        {"name": "APPROVED", "is_final": True},
        {"name": "REJECTED", "is_final": True},
    ],
    "transitions": [
        {
            "name": "submit",
            "from_state": "DRAFT",
            "to_state": "PENDING_MANAGER",
            "allowed_roles": [RoleName.EMPLOYEE],
        },
        {
            "name": "approve",
            "from_state": "PENDING_MANAGER",
            "to_state": "APPROVED",
            "allowed_roles": [RoleName.MANAGER],
            "condition": {"field": "amount", "op": "<=", "value": FINANCE_LIMIT},
        },
        {
            "name": "approve",
            "from_state": "PENDING_MANAGER",
            "to_state": "PENDING_FINANCE",
            "allowed_roles": [RoleName.MANAGER],
            "condition": {"field": "amount", "op": ">", "value": FINANCE_LIMIT},
        },
        {
            "name": "reject",
            "from_state": "PENDING_MANAGER",
            "to_state": "REJECTED",
            "allowed_roles": [RoleName.MANAGER],
        },
        {
            "name": "approve",
            "from_state": "PENDING_FINANCE",
            "to_state": "APPROVED",
            "allowed_roles": [RoleName.FINANCE],
        },
        {
            "name": "reject",
            "from_state": "PENDING_FINANCE",
            "to_state": "REJECTED",
            "allowed_roles": [RoleName.FINANCE],
        },
    ],
}

BUILT_IN = [LEAVE_APPROVAL, EXPENSE_APPROVAL]
