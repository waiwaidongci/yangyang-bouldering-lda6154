"""Extract recurring movement combinations and score held-out movement counts.

Fitting is exposed as two separate steps — producing the topic distribution and
restoring a fitted model from stored components — so a caller can persist a fit
and resume without refitting. See :mod:`src.domain.walls`.
"""
import numpy as np
from scipy.special import digamma
from sklearn.decomposition import LatentDirichletAllocation

from src.domain.numeric import matrix, number


MOVES = ("sidepull", "stem", "heelhook", "toehook", "mantle", "sloper")
COLUMNS = tuple(f"{name}_moves" for name in MOVES)
MODEL_SEED = 19813
DOC_TOPIC_PRIOR = 0.22
TOPIC_WORD_PRIOR = 0.35
MAX_ITER = 35
UNCERTAINTY_CUTOFF = 0.68


def heldout_tokens(counts):
    rng = np.random.default_rng(MODEL_SEED + 1)
    observed = rng.binomial(counts, 0.55)
    for i, row in enumerate(counts):
        if observed[i].sum() == 0:
            observed[i, row.argmax()] = 1
        if observed[i].sum() == row.sum():
            observed[i, row.argmax()] -= 1
    return observed, counts - observed


def _model(params):
    return LatentDirichletAllocation(
        n_components=params.topic_count,
        doc_topic_prior=DOC_TOPIC_PRIOR,
        topic_word_prior=TOPIC_WORD_PRIOR,
        learning_method="batch",
        max_iter=MAX_ITER,
        random_state=MODEL_SEED,
    )


def fit_model(counts, params):
    """Fit a fresh model. Returns (components as nested lists, distribution)."""
    model = _model(params).fit(counts)
    return model.components_.tolist(), distribution_of(model.components_)


def restore_model(components, params):
    """Rebuild a fitted model from persisted components without refitting."""
    model = _model(params)
    model.components_ = np.asarray(components, dtype=float)
    # exp(E[log beta]) as sklearn computes it, reproduced from the components.
    model.exp_dirichlet_component_ = np.exp(
        digamma(model.components_) - digamma(model.components_.sum(axis=1, keepdims=True))
    )
    model.n_features_in_ = model.components_.shape[1]
    model.doc_topic_prior_ = DOC_TOPIC_PRIOR
    model.topic_word_prior_ = TOPIC_WORD_PRIOR
    return model


def distribution_of(components):
    components = np.asarray(components, dtype=float)
    return components / components.sum(axis=1, keepdims=True)


def topic_order(distribution):
    return sorted(
        range(len(distribution)),
        key=lambda i: (distribution[i].argmax(), tuple(-distribution[i])),
    )


def topic_diagnostics(distribution, order):
    names = [f"T{i + 1}" for i in range(len(distribution))]
    return names, [
        {
            "movement_topic": label,
            "leading_moves": [MOVES[i] for i in np.argsort(-distribution[topic])[:2]],
            "move_fractions": dict(zip(MOVES, map(number, distribution[topic]))),
        }
        for topic, label in zip(order, names)
    ]


def evaluate(rows, params):
    """Whole-batch fit and judgment (retained for callers that pass one pool)."""
    counts = matrix(rows, COLUMNS).astype(int)
    if np.any(counts.sum(axis=1) < 4):
        raise ValueError("Each route needs at least four classified moves for an observed and evaluation tally.")
    ordered = np.array(sorted(range(len(rows)), key=lambda i: rows[i]["id"]))
    indices = np.random.default_rng(MODEL_SEED).permutation(ordered)
    holdout = indices[::5]
    training = np.delete(indices, np.s_[::5])
    if np.count_nonzero(counts[training].sum(axis=0)) < params.topic_count:
        raise ValueError("There are fewer observed movement types than requested topics.")

    model = _model(params).fit(counts[training])
    distribution = distribution_of(model.components_)
    order = topic_order(distribution)
    topic_names, movement_topics = topic_diagnostics(distribution, order)

    observed, target = heldout_tokens(counts[holdout])
    predicted = model.transform(observed) @ distribution
    baseline = counts[training].sum(axis=0) + 0.5
    baseline /= baseline.sum()
    gain = (target * (np.log(predicted) - np.log(baseline))).sum() / target.sum()

    posterior = model.transform(counts)[:, order]
    labels = posterior.argmax(axis=1)
    confidence = posterior.max(axis=1)
    return {
        "metrics": {
            "holdout_token_log_gain": number(gain),
            "mixed_route_share": number(np.mean(confidence < UNCERTAINTY_CUTOFF)),
            "active_topic_count": int(len(np.unique(labels))),
        },
        "diagnostics": {
            "model_seed": MODEL_SEED, "fit_routes": len(training), "holdout_routes": len(holdout),
            "evaluated_moves": int(target.sum()), "mixed_below_share": UNCERTAINTY_CUTOFF,
            "movement_topics": movement_topics,
        },
        "records": [
            {
                "id": row["id"], "wall_sector": row["wall_sector"], "rollover_week": bool(row["rollover_week"]),
                "movement_topic": topic_names[int(label)], "topic_strength": number(strength),
                "movement_count": int(counts[i].sum()),
                "review": bool(strength < UNCERTAINTY_CUTOFF),
            }
            for i, (row, label, strength) in enumerate(zip(rows, labels, confidence))
        ],
    }
