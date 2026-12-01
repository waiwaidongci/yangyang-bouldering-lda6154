import hashlib
import json
import logging

from src.database import pool
from src.domain import algorithm, decision, walls
from src.domain.contract import Parameters
from src.models import audit, datasets, fits, runs


logger = logging.getLogger(__name__)


class Interrupted(Exception):
    """Raised between walls when the worker is asked to stop.

    The job is handed back to the queue instead of being marked failed, so a
    restart resumes it and reuses the fits already committed for untouched walls.
    """


def calculate(rows, parameters, should_stop=None):
    """Judge every wall, reusing a stored fit when its other-walls input is unchanged.

    Each wall commits on its own so an interruption keeps the fits already
    computed for walls whose cards were not touched by a later correction.
    """
    wall_sectors = sorted({row["wall_sector"] for row in rows})
    if len(wall_sectors) < 2:
        raise ValueError("At least two walls are needed before a wall can be judged against the others.")
    judged = []
    for wall_sector in wall_sectors:
        if should_stop is not None and should_stop():
            raise Interrupted()
        other = [row for row in rows if row["wall_sector"] != wall_sector]
        fingerprint = walls.fit_input_sha256(other, parameters)
        with pool.connection() as conn:
            stored = fits.retrieve(conn, wall_sector, fingerprint, parameters.topic_count, algorithm.MODEL_SEED)
            components = stored["components"] if stored is not None else None
            result = walls.judge(rows, wall_sector, parameters, components=components)
            if stored is None:
                fits.save(conn, wall_sector, fingerprint, parameters.model_dump(), result["components"], algorithm.MODEL_SEED)
        result["fit_input_sha256"] = fingerprint
        result.pop("components")
        judged.append(result)
    return judged


def _fit_fingerprint(judged):
    payload = json.dumps(
        sorted([wall["wall_sector"], wall["fit_input_sha256"]] for wall in judged),
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode()).hexdigest()


def process_one(should_stop=None):
    with pool.connection() as conn:
        job = runs.claim(conn)
        if job is None:
            return False
        dataset = datasets.retrieve(conn, job["dataset_id"])
    report = None
    failure = None
    interrupted = False
    try:
        parameters = Parameters.model_validate(job["parameters"])
        rows = dataset["rows"]
        judged = calculate(rows, parameters, should_stop=should_stop)
        records = walls.flatten(judged)
        if not records or any(set(record) != set(records[0]) for record in records):
            raise ValueError("Calculation returned inconsistent output rows.")
        report = {
            "dataset_sha256": dataset["checksum"],
            "dataset_revision": dataset["revision"],
            "observations": dataset["row_count"],
            "metrics": {
                "holdout_token_log_gain": min(wall["metrics"]["holdout_token_log_gain"] for wall in judged),
                "mixed_route_share": round(
                    sum(wall["metrics"]["mixed_route_share"] * wall["metrics"]["judged_routes"] for wall in judged)
                    / len(records), 6),
                "active_topic_count": max(wall["metrics"]["active_topic_count"] for wall in judged),
            },
            "diagnostics": {
                "model_seed": algorithm.MODEL_SEED,
                "wall_count": len(judged),
                "fit_fingerprint": _fit_fingerprint(judged),
                "walls": judged,
            },
            "handoff": decision.handoff(judged),
            "artifact": {"columns": list(records[0]), "records": records},
        }
        json.dumps(report, allow_nan=False)
    except Interrupted:
        interrupted = True
        report = None
    except ValueError as error:
        failure = str(error)[:300]
        report = None
    except Exception:
        logger.exception("Run %s failed", job["id"])
        failure = "Calculation failed. Review the runtime log and submit a new run."
        report = None
    with pool.connection() as conn:
        if interrupted:
            # Hand the job back so the next start resumes it; stored fits survive.
            runs.release(conn, job["id"], job["claim_token"])
            return True
        saved = runs.finish(conn, job["id"], job["claim_token"], report, failure)
        if saved:
            audit.record(conn, job["created_by"], "run.failed" if failure else "run.succeeded", job["id"], {"attempt": job["attempts"]})
    return True
