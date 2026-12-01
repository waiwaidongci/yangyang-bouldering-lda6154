import hashlib
import json

from src.database import pool
from src.domain.contract import MIN_ROWS, MIN_WALLS, changed_routes, changed_walls, normalize, wall_counts
from src.errors import Problem
from src.models import audit, datasets


def prepare(data):
    try:
        rows = normalize([row.model_dump() for row in data.rows])
    except ValueError as error:
        raise Problem(422, "invalid_observations", str(error)) from None
    if len(rows) < MIN_ROWS:
        raise Problem(422, "insufficient_rows", f"This project requires at least {MIN_ROWS} observations.")
    if len(wall_counts(rows)) < MIN_WALLS:
        raise Problem(422, "insufficient_walls", f"A wall is judged on the other walls' cards; keep at least {MIN_WALLS} walls.")
    checksum = hashlib.sha256(
        json.dumps(rows, sort_keys=True, separators=(",", ":"), allow_nan=False).encode(),
    ).hexdigest()
    return rows, checksum


def ingest(data, actor_id):
    rows, checksum = prepare(data)
    with pool.connection() as conn:
        item, created = datasets.insert(conn, data.name, checksum, rows, actor_id)
        if item["checksum"] != checksum:
            raise Problem(409, "dataset_name_conflict", "That name already identifies different observations.")
        if created:
            audit.record(conn, actor_id, "dataset.ingested", item["id"], {"rows": len(rows), "checksum": checksum})
    return item


def correct(data, actor_id):
    """Append a corrected revision to an existing family and record what changed.

    Corrections are ledger entries: any open ticket for a changed wall or route
    is held until a new judgment is approved. A claimed ticket keeps its original
    basis and is only flagged so the return can be reconciled afterwards.
    """
    from src.services import tickets as ticket_service

    rows, checksum = prepare(data)
    with pool.connection() as conn:
        family = conn.execute(
            "SELECT id FROM datasets WHERE family=%s ORDER BY revision LIMIT 1", (data.name,),
        ).fetchone()
        if family is None:
            raise Problem(404, "family_missing", "That observation family was not found.")
        current = datasets.head(conn, data.name)
        item, created = datasets.revise(conn, data.name, checksum, rows, actor_id)
        if item["checksum"] != checksum:
            raise Problem(409, "correction_conflict", "That correction did not produce the expected revision.")
        if not created:
            return {"dataset": item, "revision": item["revision"], "changed_routes": [],
                    "changed_walls": [], "affected_tickets": {"held": [], "claimed_flagged": []}, "created": False}
        changed = changed_routes(current["rows"] if current else [], rows)
        touched = changed_walls(current["rows"] if current else [], rows, changed)
        datasets.record_correction(conn, current["id"], item["id"], item["revision"], data.note, changed, touched, actor_id)
        audit.record(conn, actor_id, "dataset.corrected", item["id"], {
            "family": data.name, "revision": item["revision"], "changed_routes": changed, "changed_walls": touched,
        })
        affected = ticket_service.on_correction(conn, data.name, changed, touched, actor_id)
    return {
        "dataset": item, "revision": item["revision"],
        "changed_routes": changed, "changed_walls": touched,
        "affected_tickets": affected, "created": True,
    }


def detail(dataset_id):
    with pool.connection() as conn:
        record = datasets.retrieve(conn, dataset_id)
        if record is None:
            raise Problem(404, "dataset_missing", "Observation batch was not found.")
        corrections = datasets.corrections(conn, record["family"])
    return {**record, "preview": record["rows"][:5], "corrections": corrections}


def list_batches(limit, offset):
    with pool.connection() as conn:
        return datasets.latest(conn, limit, offset)
