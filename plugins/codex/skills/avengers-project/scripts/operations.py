"""Reconciliation contract for an isolated fake service. No network adapter."""
from pathlib import Path
import sys

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))

import roadmap

fleet, _ = roadmap._mission_modules()


def reconcile(path, operation, request, service, authorize, *, allow_lookup=None):
    """The caller supplies a trusted authoritative lookup and policy verifier.

    lookup returns ("absent", None), ("unknown", None), or ("found", receipt).
    A receipt binds key, request digest and resource ID. No delete is inferred.
    """
    fleet.require(fleet.slug(operation), "Invalid operation")
    digest = fleet.digest(request)
    key = fleet.digest([str(path.resolve()), operation, digest])
    with fleet.locked(path):
        record = (fleet.load_state(path) if path.exists() else
                  dict(operation=operation, request=digest, key=key, attempts=0, status="new"))
        fleet.require((record["operation"], record["request"], record["key"]) ==
                      (operation, digest, key), "Conflicting operation")
        if record["status"] in ("confirmed", "conflict"):
            return record
        if record["status"] == "observed":
            authorize()
            record.update(status="confirmed")
            fleet.save(path, record)
            return record
        # Read-only lookup needs its own permission when execution is revoked.
        (authorize if allow_lookup is None else allow_lookup)()
        state, receipt = service.lookup(key)
        if state == "absent" and receipt is None:
            if record["attempts"]:
                fleet.require(service.deduplicates is True and record["attempts"] < 2,
                              "Unsafe or exhausted retry")
            record.update(status="unknown", attempts=record["attempts"] + 1)
            fleet.save(path, record)
            authorize()
            try:
                receipt = service.submit(key, request)
            except TimeoutError:
                return record
            state = "found"
        if state == "found" and isinstance(receipt, dict):
            if (receipt.get("key") == key and receipt.get("request") == digest
                    and fleet.slug(receipt.get("id"))):
                record.update(status="observed", remote_id=receipt["id"])
                fleet.save(path, record)
                authorize()
                record.update(status="confirmed")
            else:
                record.update(status="conflict", conflicting_receipt=receipt)
        else:
            record.update(status="unknown")
        fleet.save(path, record)
        return record
