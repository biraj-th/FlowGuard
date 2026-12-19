"""Week 6: the hash-chained audit log (SDLC report 4.4; FR8, FR9, NFR3, NFR4).
TC numbers refer to section 6.2 of the report."""

import threading
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from django.db import connection, transaction
from django.test import Client

from audit.models import AuditEntry, AuditImmutableError
from audit.services import GENESIS_HASH, canonical_json, entry_hash, sha256_json, write_entry
from workflows.models import Request
from workflows.services import (
    create_request,
    definition_from_workflow,
    perform_transition,
)

from .conftest import REQUESTS, act

pytestmark = pytest.mark.django_db

AUDIT = "/api/audit/"


def chain() -> list[AuditEntry]:
    """Every entry, freshly read from the database."""
    return list(AuditEntry.objects.order_by("sequence"))


def assert_chain_intact(entries):
    assert [e.sequence for e in entries] == list(range(1, len(entries) + 1))
    for prev, entry in zip([None, *entries], entries, strict=False):
        assert entry.prev_hash == (prev.hash if prev else GENESIS_HASH)
        assert entry.hash == entry_hash(entry)


# --- Week 6 'done when': every action creates a chained entry ----------------------


def test_every_action_creates_a_chained_entry(as_user, org, leave_workflow):
    """Workflow created (fixture), request created, submitted, approved: four
    actions, four entries, each pointing at the one before. Since Week 7 the
    org fixture's users, teams and roles come first in the chain."""
    body = {"workflow": leave_workflow.pk, "title": "x"}
    created = as_user(org.alice).post(REQUESTS, body, format="json")
    approval = Request.objects.get(pk=created.data["id"])
    act(as_user(org.alice), approval, "submit")
    act(as_user(org.bob), approval, "approve", comment="Enjoy")

    entries = chain()

    assert [(e.action, e.actor) for e in entries[-4:]] == [
        ("workflow.created", None),  # fixture runs create_workflow without an actor, like seed_demo
        ("request.created", org.alice),
        ("request.transitioned", org.alice),
        ("request.transitioned", org.bob),
    ]
    assert entries[0].prev_hash == GENESIS_HASH
    assert_chain_intact(entries)  # the account entries before them included


def test_tc11_each_transition_creates_exactly_one_entry(as_user, org, leave_request):
    before = AuditEntry.objects.count()

    act(as_user(org.alice), leave_request, "submit")

    assert AuditEntry.objects.count() == before + 1


def test_transition_entry_records_who_how_and_why(org, leave_request):
    perform_transition(leave_request, "submit", org.alice)
    perform_transition(leave_request, "approve", org.bob, comment="Enjoy")

    entry = chain()[-1]

    assert (entry.entity_type, entry.entity_id) == ("request", str(leave_request.pk))
    assert entry.payload == {
        "transition": "approve",
        "transition_id": leave_request.history.last().transition_id,
        "from_state": "PENDING",
        "to_state": "APPROVED",
        "comment": "Enjoy",
        "history_id": leave_request.history.last().pk,
        "acting_roles": ["MANAGER"],     # bob also holds EMPLOYEE; it is not what he acted as
        "actor_team": "Engineering",
    }


def test_request_entry_pins_the_rules_and_keeps_out_free_form_data(org, leave_workflow):
    approval = create_request(
        workflow=leave_workflow, created_by=org.alice, title="Trip",
        data={"reason": "medical"}, amount=Decimal("85000.00"),
    )

    entry = chain()[-1]

    assert entry.action == "request.created"
    assert entry.payload["amount"] == "85000.00"  # a string: no float rounding, same on every database
    rules = definition_from_workflow(leave_workflow)
    assert entry.payload["workflow_definition_sha256"] == sha256_json(rules)
    assert entry.payload["state"] == "DRAFT"
    assert "data" not in entry.payload and "medical" not in canonical_json(entry.payload)
    assert approval.pk == int(entry.entity_id)


def test_workflow_created_through_the_api_records_the_admin(as_user, org, roles, leave_definition):
    leave_definition["name"] = "Audited leave"

    response = as_user(org.admin).post("/api/workflows/", leave_definition, format="json")

    entry = chain()[-1]
    assert response.status_code == 201
    assert (entry.action, entry.actor) == ("workflow.created", org.admin)
    assert entry.entity_id == str(response.data["id"])
    assert entry.payload["name"] == "Audited leave"
    assert [t["name"] for t in entry.payload["transitions"]] == ["submit", "approve", "reject"]


# --- NFR4 / TC16: the action and its entry are one transaction -------------------


def test_failed_audit_write_rolls_back_the_request_creation(org, leave_workflow, monkeypatch):
    monkeypatch.setattr("workflows.services.write_entry", lambda **kw: 1 / 0)

    with pytest.raises(ZeroDivisionError):
        create_request(workflow=leave_workflow, created_by=org.alice, title="x")

    assert not Request.objects.exists()


@pytest.mark.django_db(transaction=True)
def test_write_entry_refuses_to_run_outside_a_transaction(org):
    with pytest.raises(RuntimeError, match="NFR4"):
        write_entry(actor=None, action="x", entity=org.alice, payload={})


# --- The hash itself ---------------------------------------------------------------


BASE = {
    "prev_hash": GENESIS_HASH, "sequence": 1, "actor_id": 2, "action": "request.created",
    "entity_type": "request", "entity_id": "7", "payload": {"title": "x"},
    "timestamp": datetime(2026, 12, 13, 9, 0, tzinfo=UTC),
}


def hash_of(**changes) -> str:
    return entry_hash(AuditEntry(**{**BASE, **changes}))


@pytest.mark.parametrize(
    "field, other",
    [
        ("prev_hash", "f" * 64), ("sequence", 2), ("actor_id", 3), ("action", "request.deleted"),
        ("entity_type", "workflow"), ("entity_id", "8"), ("payload", {"title": "y"}),
        ("timestamp", datetime(2026, 12, 13, 9, 0, 0, 1, tzinfo=UTC)),
    ],
)
def test_changing_any_field_changes_the_hash(field, other):
    assert hash_of() != hash_of(**{field: other})


def test_fields_cannot_run_into_each_other():
    """Plain concatenation (the report's '||') would hash sequence 1 + actor
    23 and sequence 12 + actor 3 identically: both '123'."""
    assert hash_of(sequence=1, actor_id=23) != hash_of(sequence=12, actor_id=3)


def test_key_order_does_not_change_the_hash():
    assert hash_of(payload={"a": 1, "b": 2}) == hash_of(payload={"b": 2, "a": 1})


def test_awkward_payloads_hash_the_same_after_a_database_round_trip(org):
    """Runs on SQLite and on PostgreSQL (jsonb reorders keys and rewrites
    numbers): what is read back must hash exactly like what was written."""
    payload = {
        "z": 1, "a": [3, 2, 1], "nested": {"é": "naïve ✓", "n": None, "t": True},
        "amount": Decimal("85000.10"), "big_float": 1e20, "small": 0.1,
        "when": datetime(2026, 1, 2, tzinfo=UTC),
    }
    with transaction.atomic():
        written = write_entry(actor=org.alice, action="test.payload", entity=org.alice, payload=payload)

    stored = AuditEntry.objects.get(pk=written.pk)

    assert stored.payload["amount"] == "85000.10"
    assert stored.payload["big_float"] == "1e+20"
    assert entry_hash(stored) == stored.hash == written.hash


# --- Append-only (NFR3) ---------------------------------------------------------------


@pytest.mark.parametrize(
    "attempt",
    [
        lambda e: e.save(),
        lambda e: e.delete(),
        lambda e: AuditEntry.objects.filter(pk=e.pk).update(payload={"forged": True}),
        lambda e: AuditEntry.objects.bulk_update([e], ["payload"]),
        lambda e: AuditEntry.objects.all().delete(),
    ],
    ids=["save", "delete", "queryset update", "bulk_update", "queryset delete"],
)
def test_entries_cannot_be_changed_or_deleted_through_django(org, leave_request, attempt):
    entry = chain()[-1]
    entry.payload = {"forged": True}

    # Savepoint: Django runs some of these inside its own atomic block, and
    # an error there would break the test's transaction (week04_bugs BUG-02).
    with pytest.raises(AuditImmutableError), transaction.atomic():
        attempt(entry)

    assert_chain_intact(chain())


def test_raw_sql_gets_past_django_but_not_past_the_hash(org, leave_request):
    """The one path Django cannot block. Week 7's verify_chain() exists for
    exactly this; here we only show the stored hash no longer matches."""
    entry = chain()[-1]
    with connection.cursor() as cursor:
        cursor.execute(
            "UPDATE audit_auditentry SET payload = %s WHERE id = %s", ['{"title": "forged"}', entry.pk]
        )

    tampered = AuditEntry.objects.get(pk=entry.pk)
    assert tampered.payload == {"title": "forged"}
    assert entry_hash(tampered) != tampered.hash


# --- API (report 4.5; TC17) -----------------------------------------------------------


def test_admin_reads_the_chain_in_order(as_user, org, leave_request, django_assert_num_queries):
    perform_transition(leave_request, "submit", org.alice)
    client = as_user(org.admin)

    with django_assert_num_queries(3):  # admin's roles + count (Week 10 pagination) + entries with actors
        response = client.get(AUDIT, {"page_size": 100})

    assert response.status_code == 200
    page = response.data["results"]
    assert [e["sequence"] for e in page] == list(range(1, AuditEntry.objects.count() + 1))
    assert page[-1]["actor"] == {"id": org.alice.pk, "username": "alice"}
    assert set(page[0]) == {
        "sequence", "timestamp", "actor", "action", "entity_type", "entity_id", "payload",
        "prev_hash", "hash",
    }


def test_one_entry_is_addressed_by_its_sequence(as_user, org, leave_request):
    response = as_user(org.admin).get(f"{AUDIT}{chain()[-1].sequence}/")

    assert (response.status_code, response.data["action"]) == (200, "request.created")


def test_admin_site_shows_the_trail_read_only(org, leave_request):
    client = Client()
    client.force_login(org.admin)

    listing = client.get("/admin/audit/auditentry/")
    change = client.get(f"/admin/audit/auditentry/{chain()[-1].pk}/change/")

    assert listing.status_code == 200 and b"request.created" in listing.content
    assert change.status_code == 200 and b'name="payload"' not in change.content
    assert client.get("/admin/audit/auditentry/add/").status_code == 403


# --- Concurrency: only meaningful on PostgreSQL ------------------------------------------


postgresql_only = pytest.mark.skipif(
    connection.vendor != "postgresql",
    reason="SQLite allows one writer at a time; runs on PostgreSQL, the default since Week 10.",
)


def race(n, action):
    """Run action(i) in n threads released at the same instant; return errors."""
    from django.db import connections

    barrier, errors = threading.Barrier(n), []

    def run(i):
        try:
            barrier.wait()
            action(i)
        except Exception as exc:  # noqa: BLE001 - record every failure, not just one type
            errors.append(repr(exc))
        finally:
            connections.close_all()

    threads = [threading.Thread(target=run, args=(i,)) for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return errors


@postgresql_only
@pytest.mark.django_db(transaction=True)
def test_concurrent_writers_never_fork_or_lose_the_chain(org, leave_workflow):
    """Report 4.4: if two writers read the same latest entry at once, the
    chain would fork. Eight requests created at the same instant must give
    eight more entries, numbered one after another, each linked to the last."""
    before = AuditEntry.objects.count()  # the org's accounts and the workflow
    errors = race(8, lambda i: create_request(workflow=leave_workflow, created_by=org.alice, title=str(i)))

    assert errors == []
    entries = chain()
    assert len(entries) == before + 8
    assert_chain_intact(entries)


@postgresql_only
@pytest.mark.django_db(transaction=True)
def test_concurrent_first_entries_on_an_empty_chain(org):
    """With no entry yet there is no row to lock at all."""
    with connection.cursor() as cursor:  # the org's account entries (Week 7) must go first
        cursor.execute("DELETE FROM audit_auditentry")

    def first(i):
        with transaction.atomic():
            write_entry(actor=org.alice, action="test.race", entity=org.alice, payload={"i": i})

    assert race(8, first) == []
    assert_chain_intact(chain())
    assert len(chain()) == 8
