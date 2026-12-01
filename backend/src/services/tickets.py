"""Recount tickets: issue on approval, suspend on correction, reopen on re-judgment.

Lifecycle
---------
* Approval of a run opens one ticket per mixed route of each wall that reached
  the gate. Because every wall's fit consumes the other walls' counts, a change
  anywhere can alter every wall's drawing.
* A correction is a ledger entry. Every open (unclaimed) ticket is held and
  becomes unclaimable at once; claimed tickets keep their original basis and
  complete, only flagged so the return can be reconciled.
* A new judgment (a later approved run on the current revision) cancels old
  tickets that will not be reissued and reopens still-mixed routes on eligible
  walls. A calculation finishing after a correction is superseded: it
  dispatches nothing.
"""
from src.database import pool
from src.enums import RunState, Verdict
from src.errors import Problem
from src.models import audit, datasets, reviews, runs, tickets


ACTIVE = ("open", "claimed", "held")


def _family_of(conn, dataset_id):
    dataset = datasets.retrieve(conn, dataset_id)
    if dataset is None:
        raise Problem(404, "dataset_missing", "Observation batch was not found.")
    return dataset


def _current(conn, dataset_id):
    row = conn.execute("SELECT superseded_by FROM datasets WHERE id=%s", (dataset_id,)).fetchone()
    return row is not None and row["superseded_by"] is None


def _is_mixed(record):
    return bool(record["review"])


def _ticket_from(run, family, wall, record):
    return {
        "family": family,
        "wall_sector": record["wall_sector"],
        "route_id": record["id"],
        "rollover_week": record["rollover_week"],
        "run_id": run["id"],
        "dataset_id": run["dataset_id"],
        "dataset_revision": run["report"]["dataset_revision"],
        "dataset_sha256": run["report"]["dataset_sha256"],
        "fit_input_sha256": wall["fit_input_sha256"],
        "wall_gain": wall["metrics"]["holdout_token_log_gain"],
        "movement_topic": record["movement_topic"],
        "topic_strength": record["topic_strength"],
        "movement_count": record["movement_count"],
    }


def rejudge(conn, run, actor_id):
    """Open, refresh or retire tickets from a newly approved run.

    Runs computed on a superseded revision are ignored, so a late old
    calculation cannot dispatch anything.
    """
    if run["state"] != RunState.SUCCEEDED or run.get("report") is None:
        return {"opened": [], "refreshed": [], "retired": [], "ignored": "run_not_successful"}
    if not _current(conn, run["dataset_id"]):
        return {"opened": [], "refreshed": [], "retired": [], "ignored": "superseded_revision"}

    dataset = _family_of(conn, run["dataset_id"])
    family = dataset["family"]
    revision = run["report"]["dataset_revision"]
    judged_walls = run["report"]["diagnostics"]["walls"]

    eligible_walls = set()
    mixed = {}
    for wall in judged_walls:
        if not wall["handoff"]["eligible"]:
            continue
        eligible_walls.add(wall["wall_sector"])
        mixed[wall["wall_sector"]] = {record["id"] for record in wall["records"] if _is_mixed(record)}

    retired = []
    for ticket in tickets.list_family(conn, family):
        if ticket["status"] not in ("open", "held"):
            continue
        still_mixed = ticket["route_id"] in mixed.get(ticket["wall_sector"], set())
        # Same data basis (revision + checksum) yields the same judgment, so a
        # ticket on that basis is kept instead of being cancelled and re-opened.
        same_basis = (ticket["dataset_revision"] == revision
                      and ticket["dataset_sha256"] == run["report"]["dataset_sha256"])
        if still_mixed and same_basis:
            continue
        cancelled = conn.execute(
            """UPDATE recount_tickets SET status='cancelled', superseded_by_run=%s, updated_at=now()
            WHERE id=%s AND status IN ('open','held') RETURNING id""",
            (run["id"], ticket["id"]),
        ).fetchone()
        if cancelled:
            tickets.event(conn, ticket["id"], "ticket.cancelled", actor_id, run["id"], {
                "reason": "not_mixed_in_new_judgment" if not still_mixed else "superseded_by_new_judgment",
                "current_revision": revision,
                "still_mixed": still_mixed,
            })
            retired.append(ticket["id"])

    opened, refreshed = [], []
    for wall in judged_walls:
        if wall["wall_sector"] not in eligible_walls:
            continue
        for record in wall["records"]:
            if not _is_mixed(record):
                continue
            existing = conn.execute(
                """SELECT id, status FROM recount_tickets
                WHERE family=%s AND wall_sector=%s AND route_id=%s AND dataset_revision=%s""",
                (family, wall["wall_sector"], record["id"], revision),
            ).fetchone()
            prior = existing["status"] if existing is not None else None
            ticket = tickets.upsert(conn, _ticket_from(run, family, wall, record))
            if prior in ("open", "held"):
                ticket = tickets.reopen(conn, ticket["id"]) if ticket["status"] == "held" else ticket
            if prior in ("open", "held"):
                tickets.event(conn, ticket["id"], "ticket.refreshed", actor_id, run["id"], {
                    "wall_gain": wall["metrics"]["holdout_token_log_gain"], "dataset_revision": revision,
                })
                refreshed.append(ticket["id"])
            else:
                tickets.event(conn, ticket["id"], "ticket.opened", actor_id, run["id"], {
                    "wall_gain": wall["metrics"]["holdout_token_log_gain"], "dataset_revision": revision,
                    "dataset_sha256": run["report"]["dataset_sha256"],
                })
                opened.append(ticket["id"])
    audit.record(conn, actor_id, "tickets.dispatched", run["id"], {
        "family": family, "revision": revision, "opened": len(opened), "refreshed": len(refreshed), "retired": len(retired),
    })
    return {"opened": opened, "refreshed": refreshed, "retired": retired, "ignored": None}


def on_correction(conn, family, changed_routes, changed_walls, actor_id):
    """A correction lands before any new judgment.

    Because every wall's fit consumes the *other* walls' cards, any changed
    route invalidates the drawing each wall was judged under. Unclaimed tickets
    are therefore held and become unclaimable until a new judgment is approved;
    claimed tickets keep working on their original basis and are only flagged,
    so their returned counts can be read against what was actually claimed.
    """
    held, flagged = [], []
    changed = set(changed_routes)
    walls = set(changed_walls)
    for ticket in tickets.list_family(conn, family):
        if ticket["status"] not in ACTIVE:
            continue
        if ticket["status"] == "claimed":
            tickets.event(conn, ticket["id"], "ticket.stale", actor_id, None, {
                "reason": "correction_after_claim", "changed_walls": sorted(walls),
                "changed_routes": sorted(changed),
            })
            flagged.append(ticket["id"])
            continue
        if ticket["status"] == "open":
            held_ticket = tickets.hold(conn, ticket["id"])
            if held_ticket:
                tickets.event(conn, ticket["id"], "ticket.held", actor_id, None, {
                    "reason": "await_new_judgment", "changed_walls": sorted(walls),
                    "changed_routes": sorted(changed),
                })
                held.append(ticket["id"])
    return {"held": held, "claimed_flagged": flagged}


def claim(ticket_id, actor_id, lease_minutes):
    with pool.connection() as conn:
        expired = tickets.reopen_expired(conn)
        for ticket in expired:
            tickets.event(conn, ticket["id"], "ticket.reopened", None, ticket["run_id"], {
                "reason": "claim_expired",
            })
        ticket = tickets.retrieve(conn, ticket_id, lock=True)
        if ticket is None:
            raise Problem(404, "ticket_missing", "Recount ticket was not found.")
        if ticket["status"] == "held":
            raise Problem(409, "ticket_held", "A correction on this wall holds the ticket until a new judgment is approved.")
        if ticket["status"] == "cancelled":
            raise Problem(409, "ticket_cancelled", "A newer judgment replaced this ticket.")
        if ticket["status"] != "open":
            raise Problem(409, "ticket_unavailable", "Only an open, unclaimed ticket can be claimed.")
        review = reviews.retrieve(conn, ticket["run_id"])
        if review is None or review["verdict"] != Verdict.APPROVE:
            raise Problem(409, "ticket_not_released", "The issuing run is not approved.")
        if not _current(conn, ticket["dataset_id"]):
            raise Problem(409, "ticket_superseded", "A correction superseded this ticket's counts.")
        claimed = tickets.claim(conn, ticket_id, actor_id, lease_minutes)
        if claimed is None:
            raise Problem(409, "ticket_unavailable", "Another worker claimed the ticket first.")
        tickets.event(conn, ticket_id, "ticket.claimed", actor_id, ticket["run_id"], {
            "lease_minutes": lease_minutes, "claim_until": claimed["claim_until"].isoformat(),
        })
        audit.record(conn, actor_id, "ticket.claimed", ticket_id, {"run_id": str(ticket["run_id"])})
        return claimed


def complete(ticket_id, actor_id, claim_token, counts):
    with pool.connection() as conn:
        ticket = tickets.retrieve(conn, ticket_id, lock=True)
        if ticket is None:
            raise Problem(404, "ticket_missing", "Recount ticket was not found.")
        if ticket["status"] == "completed":
            raise Problem(409, "ticket_completed", "This ticket already has returned counts.")
        if ticket["status"] != "claimed":
            raise Problem(409, "ticket_not_claimed", "Claim the ticket before returning counts.")
        if str(ticket["claimed_by"]) != str(actor_id):
            raise Problem(409, "ticket_claimed_elsewhere", "Only the current claimant can return counts.")
        if str(ticket["claim_token"]) != str(claim_token):
            raise Problem(409, "claim_token_mismatch", "Use the claim token issued with this ticket.")
        finished = tickets.complete(conn, ticket_id, ticket["claim_token"], actor_id, counts.model_dump())
        if finished is None:
            raise Problem(409, "ticket_not_claimed", "The claim expired before the counts were returned.")
        tickets.event(conn, ticket_id, "ticket.completed", actor_id, ticket["run_id"], {
            "returned_counts": finished["returned_counts"],
            "basis_dataset_revision": ticket["dataset_revision"],
            "basis_dataset_sha256": ticket["dataset_sha256"],
        })
        audit.record(conn, actor_id, "ticket.completed", ticket_id, {"run_id": str(ticket["run_id"])})
        return finished


def read(ticket_id):
    """The ticket plus the judgment it was issued under, for re-reading."""
    with pool.connection() as conn:
        ticket = tickets.retrieve(conn, ticket_id)
        if ticket is None:
            raise Problem(404, "ticket_missing", "Recount ticket was not found.")
        evidence_run = runs.retrieve(conn, ticket["run_id"])
        review = reviews.retrieve(conn, ticket["run_id"])
        events = tickets.events(conn, ticket_id)
        current = _current(conn, ticket["dataset_id"])
        current_revision = conn.execute(
            "SELECT revision FROM datasets WHERE family=%s AND superseded_by IS NULL", (ticket["family"],),
        ).fetchone()
    basis = None
    if evidence_run and evidence_run["report"]:
        wall = next(
            (item for item in evidence_run["report"]["diagnostics"]["walls"]
             if item["wall_sector"] == ticket["wall_sector"]), None,
        )
        if wall is not None:
            strength = next(
                (record["topic_strength"] for record in wall["records"] if record["id"] == ticket["route_id"]), None)
            basis = {
                "wall_sector": wall["wall_sector"],
                "mixed": True,
                "topic_strength": strength,
                "mixed_below_share": evidence_run["report"]["diagnostics"].get("mixed_below_share", 0.68),
                "handoff": wall["handoff"],
                "fit_input_sha256": wall["fit_input_sha256"],
                "fit_source": wall["fit_source"],
                "evidence": {
                    "metric": "holdout_token_log_gain",
                    "wall_gain": ticket["wall_gain"],
                    "threshold": wall["handoff"]["threshold"],
                    "operator": wall["handoff"]["operator"],
                },
                "run_id": ticket["run_id"],
                "dataset_sha256": ticket["dataset_sha256"],
                "dataset_revision": ticket["dataset_revision"],
                "current_revision": current_revision["revision"] if current_revision else None,
                "review": review,
                # A claimed ticket is worked on its original basis even after a
                # correction; it is still the current drawing until superseded.
                "basis_is_current": current or ticket["status"] == "claimed",
            }
    return {**ticket, "current_revision": current_revision["revision"] if current_revision else None,
            "basis": basis, "events": events}


def overview(run_id):
    with pool.connection() as conn:
        run = runs.retrieve(conn, run_id)
        if run is None:
            raise Problem(404, "run_missing", "Run was not found.")
        for expired in tickets.reopen_expired(conn):
            tickets.event(conn, expired["id"], "ticket.reopened", None, expired["run_id"], {"reason": "claim_expired"})
        family = _family_of(conn, run["dataset_id"])["family"]
        ticket_rows = [ticket for ticket in tickets.list_family(conn, family) if ticket["run_id"] == run_id]
        review = reviews.retrieve(conn, run_id)
    walls = {}
    if run["report"]:
        for wall in run["report"]["diagnostics"]["walls"]:
            walls[wall["wall_sector"]] = {
                "wall_gain": wall["metrics"]["holdout_token_log_gain"],
                "eligible": wall["handoff"]["eligible"],
                "mixed_routes": sum(record["review"] for record in wall["records"]),
                "fit_input_sha256": wall["fit_input_sha256"],
                "fit_source": wall["fit_source"],
            }
    status_by_wall = {}
    for ticket in ticket_rows:
        status_by_wall.setdefault(ticket["wall_sector"], {})
        status_by_wall[ticket["wall_sector"]][ticket["status"]] = status_by_wall[ticket["wall_sector"]].get(ticket["status"], 0) + 1
    return {
        "run_id": run_id,
        "approved": review is not None and review["verdict"] == Verdict.APPROVE,
        "threshold": (run["report"] or {}).get("handoff", {}).get("threshold"),
        "walls": walls,
        "tickets": ticket_rows,
        "status_by_wall": status_by_wall,
    }
