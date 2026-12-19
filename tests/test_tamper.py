"""Week 7: chain verification and tamper detection (FR10; report 4.4).

Done when: editing a database row makes verification report the broken link.
Every tampering below uses raw SQL, the one path Django cannot block (Week 6).
TC numbers refer to section 6.2 of the report.
"""

import json

import pytest
from django.core.management import CommandError, call_command
from django.db import connection

from audit.models import AuditEntry
from audit.services import GENESIS_HASH, entry_hash, verify_chain
from workflows.services import perform_transition

pytestmark = pytest.mark.django_db

VERIFY = "/api/audit/verify/"


def sql(statement: str, *params) -> None:
    with connection.cursor() as cursor:
        cursor.execute(statement, params)


@pytest.fixture
def trail(org, leave_request):
    """A realistic chain: the org's accounts, the workflow, alice's request
    submitted and approved. Returns the sequence of a middle entry to attack."""
    perform_transition(leave_request, "submit", org.alice)
    perform_transition(leave_request, "approve", org.bob, comment="Enjoy")
    return AuditEntry.objects.get(action="request.created").sequence


def broken(sequence: int, error: str) -> dict:
    result = verify_chain()
    assert (result["valid"], result["broken_at"], result["error"]) == (False, sequence, error), result
    assert result["checked"] == AuditEntry.objects.filter(sequence__lt=sequence).count()
    return result


# --- An intact chain (TC12) ------------------------------------------------------------


def test_tc12_a_fresh_chain_verifies(trail, django_assert_num_queries):
    last = AuditEntry.objects.last()

    with django_assert_num_queries(1):
        result = verify_chain()

    assert result == {"valid": True, "checked": last.sequence, "last_hash": last.hash}


def test_an_empty_chain_verifies():
    assert verify_chain() == {"valid": True, "checked": 0, "last_hash": GENESIS_HASH}


# --- Week 7 'done when': editing any column is reported at that entry (TC13) -------------


@pytest.mark.parametrize(
    "column, value",
    [
        ("payload", '{"title": "Leave 2-30 Jan"}'),  # TC13
        ("action", "request.deleted"),
        ("entity_id", "999"),
        ("entity_type", "workflow"),
        ("timestamp", "2020-01-01 00:00:00"),
        ("hash", "0" * 64),
    ],
)
def test_tc13_editing_an_entry_is_reported_at_that_entry(trail, column, value):
    sql(f"UPDATE audit_auditentry SET {column} = %s WHERE sequence = %s", value, trail)

    result = broken(trail, "hash_mismatch")

    assert result["detail"] == f"Entry #{trail} no longer matches its hash."


def test_changing_who_acted_is_reported(trail, org):
    sql("UPDATE audit_auditentry SET actor_id = %s WHERE sequence = %s", org.bob.pk, trail)

    broken(trail, "hash_mismatch")


def test_editing_the_link_itself_is_reported(trail):
    sql("UPDATE audit_auditentry SET prev_hash = %s WHERE sequence = %s", "f" * 64, trail)

    result = broken(trail, "prev_hash_mismatch")

    assert result["detail"] == f"Entry #{trail} does not point at entry #{trail - 1}."


def test_the_first_entry_must_start_from_the_genesis_hash(trail):
    entry = AuditEntry.objects.get(sequence=1)
    entry.prev_hash = "f" * 64  # re-hashed too, so only the link to genesis is wrong
    sql("UPDATE audit_auditentry SET prev_hash = %s, hash = %s WHERE sequence = 1",
        entry.prev_hash, entry_hash(entry))

    assert broken(1, "prev_hash_mismatch")["detail"] == "Entry #1 does not point at the genesis hash."


def test_an_edit_with_a_recomputed_hash_is_reported_at_the_next_entry(trail):
    """A smarter attacker re-hashes the entry they changed. It now matches
    itself, but the next entry still points at the old hash."""
    entry = AuditEntry.objects.get(sequence=trail)
    entry.payload = {"title": "Leave 2-30 Jan"}
    sql("UPDATE audit_auditentry SET payload = %s, hash = %s WHERE sequence = %s",
        json.dumps(entry.payload), entry_hash(entry), trail)

    assert AuditEntry.objects.get(sequence=trail).hash == entry_hash(AuditEntry.objects.get(sequence=trail))
    broken(trail + 1, "prev_hash_mismatch")


# --- Deleting and inserting (TC14) -------------------------------------------------------


def test_tc14_deleting_an_entry_from_the_middle_is_reported(trail):
    sql("DELETE FROM audit_auditentry WHERE sequence = %s", trail)

    result = broken(trail + 1, "sequence_gap")

    assert result["detail"] == f"Expected entry #{trail}, found #{trail + 1}."


def test_deleting_the_first_entry_is_reported(trail):
    sql("DELETE FROM audit_auditentry WHERE sequence = 1")

    broken(2, "sequence_gap")


def test_renumbering_to_hide_a_deletion_is_reported(trail):
    """Delete an entry, then close the gap by renumbering everything after it."""
    sql("DELETE FROM audit_auditentry WHERE sequence = %s", trail)
    # In two steps, because sequence is unique and PostgreSQL checks it row by row.
    sql("UPDATE audit_auditentry SET sequence = sequence + 1000000 WHERE sequence > %s", trail)
    sql("UPDATE audit_auditentry SET sequence = sequence - 1000001 WHERE sequence > 1000000")

    broken(trail, "prev_hash_mismatch")


def test_inserting_a_forged_entry_in_the_middle_is_reported(trail, org):
    """Make room after entry k, then insert a forged entry that links
    correctly to k and carries a valid hash of its own."""
    sql("UPDATE audit_auditentry SET sequence = sequence + 1000000 WHERE sequence > %s", trail)
    sql("UPDATE audit_auditentry SET sequence = sequence - 999999 WHERE sequence > 1000000")
    before = AuditEntry.objects.get(sequence=trail)
    forged = AuditEntry(
        sequence=trail + 1, actor=org.bob, action="request.transitioned", entity_type="request",
        entity_id=before.entity_id, payload={"to_state": "APPROVED"}, timestamp=before.timestamp,
        prev_hash=before.hash,
    )
    forged.hash = entry_hash(forged)
    AuditEntry.objects.bulk_create([forged])  # adds a row; save() would add too, the guard only stops changes

    broken(trail + 2, "prev_hash_mismatch")  # the forged entry itself checks out; the one after it does not


# --- What the chain cannot see (report 4.4, 8.1): pinned so nobody overclaims ---------------


def test_known_limit_removing_the_newest_entries_goes_unnoticed(trail):
    sql("DELETE FROM audit_auditentry WHERE sequence > %s", trail)

    assert verify_chain()["valid"] is True  # only an anchor kept elsewhere (last_hash) reveals it


def test_known_limit_a_rewrite_with_every_hash_recomputed_goes_unnoticed(trail):
    entries = list(AuditEntry.objects.filter(sequence__gte=trail))
    prev = AuditEntry.objects.get(sequence=trail - 1).hash
    for entry in entries:
        entry.payload = {**entry.payload, "comment": "forged"} if entry.sequence == trail else entry.payload
        entry.prev_hash = prev
        entry.hash = prev = entry_hash(entry)
    sql("DELETE FROM audit_auditentry WHERE sequence >= %s", trail)
    AuditEntry.objects.bulk_create(entries)

    result = verify_chain()
    assert result["valid"] is True
    assert result["last_hash"] == prev  # differs from the original: an anchor would catch it


def test_known_limit_editing_a_request_in_its_own_table_goes_unnoticed(trail, as_user, org, leave_request):
    """The chain protects its own entries, not the business tables. The log
    still says APPROVED, but nothing compares the two yet (Week 7 decision 3)."""
    rejected = leave_request.workflow.states.get(name="REJECTED")
    sql("UPDATE workflows_request SET current_state_id = %s WHERE id = %s", rejected.pk, leave_request.pk)

    assert verify_chain()["valid"] is True
    assert as_user(org.admin).get(f"/api/requests/{leave_request.pk}/").data["current_state"] == "REJECTED"
    logged = AuditEntry.objects.filter(entity_type="request", entity_id=str(leave_request.pk)).last()
    assert logged.payload["to_state"] == "APPROVED"


# --- The API (report 4.5) and the command ----------------------------------------------------


def test_admin_verifies_through_the_api(as_user, org, trail):
    response = as_user(org.admin).get(VERIFY)

    assert response.status_code == 200
    assert response.data == {"valid": True, "checked": AuditEntry.objects.count(),
                             "last_hash": AuditEntry.objects.last().hash}


def test_the_api_reports_the_broken_link(as_user, org, trail):
    sql("UPDATE audit_auditentry SET payload = %s WHERE sequence = %s", '{"title": "x"}', trail)

    response = as_user(org.admin).get(VERIFY)

    assert response.status_code == 200
    assert response.data == {
        "valid": False, "checked": trail - 1, "broken_at": trail,
        "error": "hash_mismatch", "detail": f"Entry #{trail} no longer matches its hash.",
    }


def test_a_word_where_an_entry_number_belongs_is_404_not_500(as_user, org, trail):
    """verify is matched before the entry route; any other word is no entry."""
    assert as_user(org.admin).get("/api/audit/latest/").status_code == 404


def test_the_command_passes_on_an_intact_chain(trail, capsys):
    call_command("verify_audit_chain")

    assert "Audit chain intact" in capsys.readouterr().out


def test_the_command_fails_on_a_broken_chain(trail):
    sql("DELETE FROM audit_auditentry WHERE sequence = %s", trail)

    with pytest.raises(CommandError, match=f"BROKEN at entry #{trail + 1} \\(sequence_gap\\)"):
        call_command("verify_audit_chain")
