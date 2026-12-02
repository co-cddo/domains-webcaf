"""Shared identity comparison and transaction locks for Admin and CSV imports."""

from hashlib import sha256

from django.db import connection
from django.db.transaction import TransactionManagementError


def normalise_organisation_name(name: str) -> str:
    return " ".join(name.split()).casefold()


def lock_organisation_identities(*, names=(), gss_codes=()) -> None:
    """Hold destination-name and GSS-code locks until the transaction ends.

    Acquire every identity in a batch before taking row locks. Stable, sorted keys
    prevent lock-order inversions; Python's process-randomised hash() cannot be
    used here. Hashing also keeps raw names out of SQL logs.
    """
    if not connection.in_atomic_block:
        raise TransactionManagementError("Organisation identity locks require an active transaction.")
    identities = {f"name:{normalise_organisation_name(value)}" for value in names if value and value.strip()}
    identities.update(f"gss:{value.strip()}" for value in gss_codes if value and value.strip())
    keys = {
        int.from_bytes(sha256(f"webcaf.organisation.{identity}".encode()).digest()[:8], "big", signed=True)
        for identity in identities
    }
    with connection.cursor() as cursor:
        for key in sorted(keys):
            # The single-bigint advisory key space is separate from the
            # importer's two-integer serialization lock.
            cursor.execute("SELECT pg_advisory_xact_lock(%s)", [key])
