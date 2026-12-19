"""
Audit service (Week 6; SDLC report 4.4). Other apps write audit entries ONLY
through write_entry(), so the hash-chain logic lives in one place (5.2).

    hash(n)      = SHA-256 of canonical JSON [prev_hash, sequence, actor_id,
                   action, entity_type, entity_id, payload, timestamp]
    prev_hash(n) = hash(n - 1); the first entry uses GENESIS_HASH (64 zeros)

verify_chain() (Week 7) walks the chain and reports the first broken link.
"""

import hashlib
import json
from datetime import UTC

from django.db import connection, transaction
from django.utils import timezone

from .models import AuditEntry

GENESIS_HASH = "0" * 64

# One lock for the whole chain (week06_bugs BUG-01 explains why not a row lock).
CHAIN_LOCK_ID = 0x464C4F57  # "FLOW"


def canonical_json(value) -> str:
    """Report 4.4: fixed key order and spacing, so equal data always gives
    equal text and therefore an equal hash."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def plain(value):
    """Payloads hold only str, int, bool, None, lists and dicts. Anything else
    (Decimal, float, datetime) becomes a string, so the payload reads back
    from SQLite or PostgreSQL exactly as it was hashed."""
    if isinstance(value, dict):
        return {str(k): plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [plain(v) for v in value]
    if value is None or isinstance(value, (bool, int, str)):
        return value
    return str(value)


def sha256_json(value) -> str:
    return hashlib.sha256(canonical_json(value).encode()).hexdigest()


def entry_hash(entry: AuditEntry) -> str:
    """Report 4.4: SHA-256 over the entry's fields, as ONE canonical JSON list
    rather than plain concatenation, where sequence 1 + actor 23 and
    sequence 12 + actor 3 would both read "123"."""
    return sha256_json([
        entry.prev_hash, entry.sequence, entry.actor_id, entry.action,
        entry.entity_type, entry.entity_id, entry.payload,
        entry.timestamp.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
    ])


def _lock_chain() -> None:
    """Writers append one after another (report 4.4). The report locks the
    latest row, but on PostgreSQL a writer that waited for that lock gets the
    SAME row back once it is free, not the entry just added after it, and so
    reuses its sequence number (5 of 8 concurrent writers failed). An advisory
    lock taken BEFORE reading has no such gap; it is released at COMMIT or
    ROLLBACK. SQLite takes no lock here: it allows one writer at a time, so a
    second writer waits or fails with "database is locked", but never forks."""
    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(%s)", [CHAIN_LOCK_ID])


def write_entry(*, actor, action: str, entity, payload: dict) -> AuditEntry:
    """Append one entry to the chain. Must run inside the CALLER's transaction,
    so the action and its audit entry are saved together or not at all (NFR4)."""
    if not transaction.get_connection().in_atomic_block:
        raise RuntimeError("write_entry() must run inside the caller's transaction (NFR4).")
    _lock_chain()
    last = AuditEntry.objects.last()
    sequence, prev_hash = (last.sequence + 1, last.hash) if last else (1, GENESIS_HASH)
    entry = AuditEntry(
        sequence=sequence,
        actor=actor,
        action=action,
        entity_type=entity._meta.model_name,
        entity_id=str(entity.pk),
        payload=plain(payload),
        timestamp=timezone.now(),
        prev_hash=prev_hash,
    )
    entry.hash = entry_hash(entry)
    entry.save()
    return entry


def verify_chain() -> dict:
    """FR10, report 4.4: read the entries in sequence order, recompute each
    hash, and stop at the FIRST break. Three checks per entry:

        sequence_gap        not the next number: entries deleted or renumbered
        prev_hash_mismatch  does not point at the entry before: that entry was
                            changed AND re-hashed, or entries were swapped in
        hash_mismatch       its content no longer matches its own hash: edited

    Cannot detect (report 4.4, 8.1): entries removed from the END, or a whole
    suffix rewritten with recomputed hashes. Only an anchor kept outside the
    database (last_hash, written down elsewhere) catches those.
    """
    sequence, prev_hash = 0, GENESIS_HASH
    for entry in AuditEntry.objects.order_by("sequence").iterator(chunk_size=2000):
        if problem := _link_problem(entry, sequence, prev_hash):
            error, detail = problem
            return {"valid": False, "checked": sequence, "broken_at": entry.sequence,
                    "error": error, "detail": detail}
        sequence, prev_hash = entry.sequence, entry.hash
    return {"valid": True, "checked": sequence, "last_hash": prev_hash}


def _link_problem(entry: AuditEntry, sequence: int, prev_hash: str) -> tuple[str, str] | None:
    """Why entry cannot follow the entry numbered `sequence` with hash `prev_hash`."""
    if entry.sequence != sequence + 1:
        return "sequence_gap", f"Expected entry #{sequence + 1}, found #{entry.sequence}."
    if entry.prev_hash != prev_hash:
        points_at = f"entry #{sequence}" if sequence else "the genesis hash"
        return "prev_hash_mismatch", f"Entry #{entry.sequence} does not point at {points_at}."
    if entry_hash(entry) != entry.hash:
        return "hash_mismatch", f"Entry #{entry.sequence} no longer matches its hash."
    return None
