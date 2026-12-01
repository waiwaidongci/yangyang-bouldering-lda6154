import csv
import io

from src.database import pool
from src.domain import handoff
from src.domain.contract import RESOURCE
from src.enums import Verdict
from src.errors import Problem
from src.models import reviews, runs
from src.services import reviews as review_service


def publication(run_id):
    run = review_service.release_guard(run_id)
    with pool.connection() as conn:
        review = reviews.retrieve(conn, run_id)
    return {
        "release_id": run_id,
        "resource": RESOURCE,
        "dataset_id": run["dataset_id"],
        "dataset_revision": run["report"]["dataset_revision"],
        "dataset_sha256": run["report"]["dataset_sha256"],
        "handoff": run["report"]["handoff"],
        "artifact": run["report"]["artifact"],
        "review": review,
    }


def render_csv(release):
    artifact = release["artifact"]
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=artifact["columns"])
    writer.writeheader()
    for row in artifact["records"]:
        # Untrusted sample IDs and categories must not become spreadsheet formulas.
        safe = {
            key: "'" + value if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")) else value
            for key, value in row.items()
        }
        writer.writerow(safe)
    return buffer.getvalue()


def allocation(run_id, capacity):
    released = publication(run_id)
    plan = handoff.plan(released["artifact"]["records"], capacity)
    return {
        **plan,
        "capacity": capacity,
        "release_id": released["release_id"],
        "dataset_revision": released["dataset_revision"],
        "dataset_sha256": released["dataset_sha256"],
        "action": released["handoff"]["action"],
    }
