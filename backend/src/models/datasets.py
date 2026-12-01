from uuid import uuid4

from psycopg.types.json import Jsonb


SUMMARY = "id, name, family, revision, superseded_by, checksum, row_count, created_at"


def insert(conn, name, checksum, rows, actor_id):
    created = conn.execute(
        f"INSERT INTO datasets(id,name,family,revision,checksum,rows,row_count,created_by) "
        f"VALUES (%s,%s,%s,1,%s,%s,%s,%s) ON CONFLICT(name) DO NOTHING RETURNING {SUMMARY}",
        (uuid4(), name, name, checksum, Jsonb(rows), len(rows), actor_id),
    ).fetchone()
    if created:
        return created, True
    return conn.execute(f"SELECT {SUMMARY} FROM datasets WHERE name=%s", (name,)).fetchone(), False


def revise(conn, family, checksum, rows, actor_id):
    """Append a new revision of a family, superseding the current head."""
    head = conn.execute(
        f"SELECT {SUMMARY} FROM datasets WHERE family=%s AND superseded_by IS NULL FOR UPDATE",
        (family,),
    ).fetchone()
    if head is None:
        return None
    if head["checksum"] == checksum:
        return head, False
    revision = conn.execute(
        "SELECT coalesce(max(revision), 0) + 1 AS next FROM datasets WHERE family=%s", (family,),
    ).fetchone()["next"]
    created = conn.execute(
        f"INSERT INTO datasets(id,name,family,revision,checksum,rows,row_count,created_by) "
        f"VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING {SUMMARY}",
        (uuid4(), f"{family}#r{revision}", family, revision, checksum, Jsonb(rows), len(rows), actor_id),
    ).fetchone()
    conn.execute("UPDATE datasets SET superseded_by=%s WHERE id=%s", (created["id"], head["id"]))
    return created, True


def head(conn, family):
    return conn.execute(
        "SELECT * FROM datasets WHERE family=%s AND superseded_by IS NULL", (family,),
    ).fetchone()


def record_correction(conn, dataset_id, revision_id, revision, note, changed_routes, changed_walls, actor_id):
    conn.execute(
        """INSERT INTO dataset_corrections(id,dataset_id,revision_id,revision,note,changed_routes,changed_walls,created_by)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""",
        (uuid4(), dataset_id, revision_id, revision, note, changed_routes, changed_walls, actor_id),
    )


def corrections(conn, family):
    return conn.execute(
        """SELECT c.* FROM dataset_corrections c JOIN datasets d ON d.id=c.revision_id
        WHERE d.family=%s ORDER BY c.revision""", (family,),
    ).fetchall()


def retrieve(conn, dataset_id):
    return conn.execute("SELECT * FROM datasets WHERE id=%s", (dataset_id,)).fetchone()


def latest(conn, limit, offset):
    return conn.execute(
        f"SELECT {SUMMARY} FROM datasets ORDER BY created_at DESC, id DESC LIMIT %s OFFSET %s",
        (limit, offset),
    ).fetchall()
