from src.database import pool
from src.enums import RunState, Verdict
from src.errors import Problem
from src.models import audit, reviews, runs
from src.services import tickets as ticket_service


def read(run_id):
    with pool.connection() as conn:
        review = reviews.retrieve(conn, run_id)
    if review is None:
        raise Problem(404, "review_missing", "The run has no final review.")
    return review


def decide(run_id, actor_id, data):
    with pool.connection() as conn:
        run = runs.retrieve(conn, run_id, lock=True)
        if run is None:
            raise Problem(404, "run_missing", "Run was not found.")
        existing = reviews.retrieve(conn, run_id)
        if existing is not None:
            if existing["verdict"] == data.verdict and existing["note"] == data.note:
                return existing, None
            raise Problem(409, "review_finalized", "This run already has a final review.")
        if run["state"] != RunState.SUCCEEDED:
            raise Problem(409, "run_not_complete", "Review requires a successful run.")
        if data.verdict == Verdict.APPROVE and not run["report"]["handoff"].get("eligible_walls"):
            raise Problem(409, "gate_not_met", "No judged wall reached the handoff rule, so there is nothing to dispatch.")
        review = reviews.create(conn, run_id, actor_id, data)
        audit.record(conn, actor_id, "review.finalized", run_id, {"verdict": data.verdict.value})
        dispatch = None
        if data.verdict == Verdict.APPROVE:
            dispatch = ticket_service.rejudge(conn, run, actor_id)
    return review, dispatch


def release_guard(run_id):
    """Raise unless the run is approved, unchanged by corrections, and ready to publish."""
    with pool.connection() as conn:
        run = runs.retrieve(conn, run_id)
        if run is None:
            raise Problem(404, "run_missing", "Run was not found.")
        review = reviews.retrieve(conn, run_id)
        if review is None or review["verdict"] != Verdict.APPROVE:
            raise Problem(409, "release_not_approved", "Publication requires reviewer approval.")
        if not run["report"]["handoff"]["eligible"]:
            raise Problem(409, "gate_not_met", "The full coverage release needs every judged wall at the handoff rule.")
        current = conn.execute(
            "SELECT superseded_by FROM datasets WHERE id=%s", (run["dataset_id"],),
        ).fetchone()
    if current is None or current["superseded_by"] is not None:
        raise Problem(409, "judgment_superseded", "A newer correction superseded this run's counts.")
    return run
