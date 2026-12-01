"""Fit movement topics on the other walls' cards and judge one wall's routes.

For every wall the model is fitted on the remaining walls only, then that
wall's own counts are used both to score the held-out gain (the release gate)
and to decide which routes are mixed (highest topic weight below the cutoff).
"""
import hashlib
import json

import numpy as np

from src.domain import algorithm, decision
from src.domain.numeric import matrix, number


FIT_COLUMNS = algorithm.COLUMNS


def fit_input_sha256(other_rows, params):
    """Content hash of exactly what a wall's fit consumes: the other walls."""
    payload = {
        "columns": list(FIT_COLUMNS),
        "topic_count": params.topic_count,
        "model_seed": algorithm.MODEL_SEED,
        "rows": sorted(
            [[row["id"], *(int(row[column]) for column in FIT_COLUMNS)] for row in other_rows]
        ),
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(encoded.encode()).hexdigest()


def judge(rows, wall_sector, params, components=None):
    """Judge one wall. ``components`` reuses a stored fit instead of refitting."""
    own = [row for row in rows if row["wall_sector"] == wall_sector]
    other = [row for row in rows if row["wall_sector"] != wall_sector]
    if not own:
        raise ValueError(f"Wall {wall_sector} has no route observations.")
    if not other:
        raise ValueError(f"Wall {wall_sector} needs other walls' cards before it can be judged.")

    own_counts = matrix(own, FIT_COLUMNS).astype(int)
    other_counts = matrix(other, FIT_COLUMNS).astype(int)
    if np.any(own_counts.sum(axis=1) < 4):
        raise ValueError(f"Wall {wall_sector} needs at least four classified moves per route.")
    if np.count_nonzero(other_counts.sum(axis=0)) < params.topic_count:
        raise ValueError(f"There are fewer movement types than requested topics on the walls feeding {wall_sector}.")

    fit_source = "reused" if components is not None else "computed"
    if components is None:
        components, distribution = algorithm.fit_model(other_counts, params)
    else:
        distribution = algorithm.distribution_of(components)
    model = algorithm.restore_model(components, params)
    order = algorithm.topic_order(distribution)
    topic_names, movement_topics = algorithm.topic_diagnostics(distribution, order)

    observed, target = algorithm.heldout_tokens(own_counts)
    predicted = model.transform(observed) @ distribution
    baseline = other_counts.sum(axis=0) + 0.5
    baseline /= baseline.sum()
    gain = (target * (np.log(np.clip(predicted, 1e-12, None)) - np.log(baseline))).sum() / target.sum()

    posterior = model.transform(own_counts)[:, order]
    labels = posterior.argmax(axis=1)
    confidence = posterior.max(axis=1)
    records = [
        {
            "id": row["id"], "wall_sector": row["wall_sector"],
            "rollover_week": bool(row["rollover_week"]),
            "movement_topic": topic_names[int(label)], "topic_strength": number(strength),
            "movement_count": int(own_counts[i].sum()),
            "review": bool(strength < algorithm.UNCERTAINTY_CUTOFF),
        }
        for i, (row, label, strength) in enumerate(zip(own, labels, confidence))
    ]
    judged = decision.wall_handoff(number(gain))
    return {
        "wall_sector": wall_sector,
        "fit_source": fit_source,
        "components": components,
        "metrics": {
            "holdout_token_log_gain": number(gain),
            "mixed_route_share": number(np.mean(confidence < algorithm.UNCERTAINTY_CUTOFF)),
            "active_topic_count": int(len(np.unique(labels))),
            "judged_routes": len(own),
        },
        "diagnostics": {
            "model_seed": algorithm.MODEL_SEED,
            "fit_routes": len(other),
            "judged_routes": len(own),
            "evaluated_moves": int(target.sum()),
            "mixed_below_share": algorithm.UNCERTAINTY_CUTOFF,
            "movement_topics": movement_topics,
        },
        "handoff": judged,
        "records": records,
    }


def flatten(walls):
    """Route records across walls in the artifact's stable column order."""
    records = []
    for wall in sorted(walls, key=lambda item: item["wall_sector"]):
        records.extend(wall["records"])
    return records
