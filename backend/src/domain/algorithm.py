"""Extract recurring movement combinations and score held-out movement counts."""
import numpy as np
from sklearn.decomposition import LatentDirichletAllocation

from src.domain.numeric import matrix, number


MOVES = ("sidepull", "stem", "heelhook", "toehook", "mantle", "sloper")
COLUMNS = tuple(f"{name}_moves" for name in MOVES)
MODEL_SEED = 19813


def heldout_tokens(counts):
    rng = np.random.default_rng(MODEL_SEED + 1)
    observed = rng.binomial(counts, 0.55)
    for i, row in enumerate(counts):
        if observed[i].sum() == 0:
            observed[i, row.argmax()] = 1
        if observed[i].sum() == row.sum():
            observed[i, row.argmax()] -= 1
    return observed, counts - observed


def evaluate(rows, params):
    counts = matrix(rows, COLUMNS).astype(int)
    if np.any(counts.sum(axis=1) < 4):
        raise ValueError("Each route needs at least four classified moves for an observed and evaluation tally.")
    ordered = np.array(sorted(range(len(rows)), key=lambda i: rows[i]["id"]))
    indices = np.random.default_rng(MODEL_SEED).permutation(ordered)
    holdout = indices[::5]
    training = np.delete(indices, np.s_[::5])
    if np.count_nonzero(counts[training].sum(axis=0)) < params.topic_count:
        raise ValueError("There are fewer observed movement types than requested topics.")

    model = LatentDirichletAllocation(
        n_components=params.topic_count,
        doc_topic_prior=0.22,
        topic_word_prior=0.35,
        learning_method="batch",
        max_iter=35,
        random_state=MODEL_SEED,
    ).fit(counts[training])
    distribution = model.components_ / model.components_.sum(axis=1, keepdims=True)
    order = sorted(range(params.topic_count), key=lambda i: (distribution[i].argmax(), tuple(-distribution[i])))
    topic_names = [f"T{i + 1}" for i in range(params.topic_count)]

    observed, target = heldout_tokens(counts[holdout])
    predicted = model.transform(observed) @ distribution
    baseline = counts[training].sum(axis=0) + 0.5
    baseline /= baseline.sum()
    gain = (target * (np.log(predicted) - np.log(baseline))).sum() / target.sum()

    posterior = model.transform(counts)[:, order]
    labels = posterior.argmax(axis=1)
    confidence = posterior.max(axis=1)
    uncertainty_cutoff = 0.68
    return {
        "metrics": {
            "holdout_token_log_gain": number(gain),
            "mixed_route_share": number(np.mean(confidence < uncertainty_cutoff)),
            "active_topic_count": int(len(np.unique(labels))),
        },
        "diagnostics": {
            "model_seed": MODEL_SEED, "fit_routes": len(training), "holdout_routes": len(holdout),
            "evaluated_moves": int(target.sum()), "mixed_below_share": uncertainty_cutoff,
            "movement_topics": [
                {
                    "movement_topic": label,
                    "leading_moves": [MOVES[i] for i in np.argsort(-distribution[topic])[:2]],
                    "move_fractions": dict(zip(MOVES, map(number, distribution[topic]))),
                }
                for topic, label in zip(order, topic_names)
            ],
        },
        "records": [
            {
                "id": row["id"], "wall_sector": row["wall_sector"], "rollover_week": bool(row["rollover_week"]),
                "movement_topic": topic_names[int(label)], "topic_strength": number(strength),
                "movement_count": int(counts[i].sum()),
                "review": bool(strength < uncertainty_cutoff),
            }
            for i, (row, label, strength) in enumerate(zip(rows, labels, confidence))
        ],
    }
