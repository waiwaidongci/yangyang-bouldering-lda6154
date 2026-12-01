from uuid import uuid4

from psycopg.types.json import Jsonb


SUMMARY = """id, family, wall_sector, route_id, rollover_week, status, run_id, dataset_id,
    dataset_revision, dataset_sha256, fit_input_sha256, wall_gain, movement_topic,
    topic_strength, movement_count, claim_token, claimed_by, claimed_at, claim_until,
    completed_by, completed_at, returned_counts, superseded_by_run, created_at"""

COUNTS = ("sidepull", "stem", "heelhook", "toehook", "mantle", "sloper")


def upsert(conn, ticket):
    """Create (or refresh an open) ticket. Claimed, completed and held tickets are never mutated."""
    existing = conn.execute(
        f"""SELECT {SUMMARY} FROM recount_tickets
        WHERE family=%s AND wall_sector=%s AND route_id=%s AND dataset_revision=%s""",
        (ticket["family"], ticket["wall_sector"], ticket["route_id"], ticket["dataset_revision"]),
    ).fetchone()
    if existing is None:
        return conn.execute(
            f"""INSERT INTO recount_tickets(id,family,wall_sector,route_id,rollover_week,run_id,dataset_id,
                dataset_revision,dataset_sha256,fit_input_sha256,wall_gain,movement_topic,topic_strength,movement_count)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING {SUMMARY}""",
            (uuid4(), ticket["family"], ticket["wall_sector"], ticket["route_id"], ticket["rollover_week"],
             ticket["run_id"], ticket["dataset_id"], ticket["dataset_revision"], ticket["dataset_sha256"],
             ticket["fit_input_sha256"], ticket["wall_gain"], ticket["movement_topic"], ticket["topic_strength"],
             ticket["movement_count"]),
        ).fetchone()
    if existing["status"] != "open":
        return existing
    return conn.execute(
        f"""UPDATE recount_tickets SET run_id=%s, dataset_id=%s, dataset_sha256=%s, fit_input_sha256=%s,
            wall_gain=%s, movement_topic=%s, topic_strength=%s, movement_count=%s, updated_at=now()
        WHERE id=%s RETURNING {SUMMARY}""",
        (ticket["run_id"], ticket["dataset_id"], ticket["dataset_sha256"], ticket["fit_input_sha256"],
         ticket["wall_gain"], ticket["movement_topic"], ticket["topic_strength"], ticket["movement_count"],
         existing["id"]),
    ).fetchone()


def list_family(conn, family, status=None, wall_sector=None):
    query = f"SELECT {SUMMARY} FROM recount_tickets WHERE family=%s"
    args = [family]
    if status is not None:
        query += " AND status=%s"
        args.append(status)
    if wall_sector is not None:
        query += " AND wall_sector=%s"
        args.append(wall_sector)
    return conn.execute(query + " ORDER BY wall_sector, route_id, dataset_revision", args).fetchall()


def retrieve(conn, ticket_id, lock=False):
    statement = f"SELECT {SUMMARY} FROM recount_tickets WHERE id=%s"
    if lock:
        statement += " FOR UPDATE"
    return conn.execute(statement, (ticket_id,)).fetchone()


def claim(conn, ticket_id, actor_id, lease_minutes):
    return conn.execute(
        f"""UPDATE recount_tickets SET status='claimed', claim_token=%s, claimed_by=%s,
            claimed_at=now(), claim_until=now()+make_interval(mins=>%s), updated_at=now()
        WHERE id=%s AND status='open'
        RETURNING {SUMMARY}""",
        (uuid4(), actor_id, lease_minutes, ticket_id),
    ).fetchone()


def reopen_expired(conn):
    return conn.execute(
        f"""UPDATE recount_tickets SET status='open', claim_token=NULL, claimed_by=NULL,
            claimed_at=NULL, claim_until=NULL, updated_at=now()
        WHERE status='claimed' AND claim_until<now() RETURNING {SUMMARY}"""
    ).fetchall()


def hold(conn, ticket_id):
    return conn.execute(
        f"""UPDATE recount_tickets SET status='held', claim_token=NULL, claimed_by=NULL,
            claimed_at=NULL, claim_until=NULL, updated_at=now()
        WHERE id=%s AND status IN ('open','claimed') RETURNING {SUMMARY}""",
        (ticket_id,),
    ).fetchone()


def reopen(conn, ticket_id):
    return conn.execute(
        f"""UPDATE recount_tickets SET status='open', updated_at=now()
        WHERE id=%s AND status='held' RETURNING {SUMMARY}""",
        (ticket_id,),
    ).fetchone()


def complete(conn, ticket_id, claim_token, actor_id, counts):
    payload = {f"{name}_moves": counts[f"{name}_moves"] for name in COUNTS}
    return conn.execute(
        f"""UPDATE recount_tickets SET status='completed', completed_by=%s, completed_at=now(),
            returned_counts=%s, claim_token=NULL, claim_until=NULL, updated_at=now()
        WHERE id=%s AND status='claimed' AND claim_token=%s RETURNING {SUMMARY}""",
        (actor_id, Jsonb(payload), ticket_id, claim_token),
    ).fetchone()


def event(conn, ticket_id, action, actor_id, run_id, details):
    conn.execute(
        """INSERT INTO recount_ticket_events(ticket_id,action,actor_id,run_id,details)
        VALUES (%s,%s,%s,%s,%s)""",
        (ticket_id, action, actor_id, run_id, Jsonb(details)),
    )


def events(conn, ticket_id):
    return conn.execute(
        """SELECT id, action, run_id, details, created_at FROM recount_ticket_events
        WHERE ticket_id=%s ORDER BY id""", (ticket_id,),
    ).fetchall()
