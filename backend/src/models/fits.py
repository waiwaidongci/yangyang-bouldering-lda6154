from uuid import uuid4

from psycopg.types.json import Jsonb


def retrieve(conn, wall_sector, fit_input_sha256, topic_count, model_seed):
    return conn.execute(
        """SELECT components FROM movement_fits
        WHERE wall_sector=%s AND fit_input_sha256=%s AND topic_count=%s AND model_seed=%s""",
        (wall_sector, fit_input_sha256, topic_count, model_seed),
    ).fetchone()


def save(conn, wall_sector, fit_input_sha256, parameters, components, model_seed):
    conn.execute(
        """INSERT INTO movement_fits(id,wall_sector,fit_input_sha256,parameters,topic_count,model_seed,components)
        VALUES (%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (wall_sector,fit_input_sha256,topic_count,model_seed) DO NOTHING""",
        (uuid4(), wall_sector, fit_input_sha256, Jsonb(parameters), parameters["topic_count"],
         model_seed, Jsonb(components)),
    )
