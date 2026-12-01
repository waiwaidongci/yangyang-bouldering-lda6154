"""Generate six movement tallies per synthetic route across six wall sectors."""
import numpy as np


MOVES = ("sidepull", "stem", "heelhook", "toehook", "mantle", "sloper")
PATTERNS = np.array([
    [0.42, 0.44, 0.04, 0.02, 0.04, 0.04],
    [0.04, 0.03, 0.47, 0.37, 0.05, 0.04],
    [0.03, 0.04, 0.04, 0.04, 0.43, 0.42],
])


def sample_rows():
    rng = np.random.default_rng(76528)
    rows = []
    for i in range(180):
        sector = i % 6
        topic = sector % 3 if rng.random() < 0.53 else int(rng.integers(0, 3))
        topic_mix = 0.55 if i % 17 == 8 else float(rng.uniform(0.86, 1.0))
        mix = topic_mix * PATTERNS[topic] + (1.0 - topic_mix) * PATTERNS[(topic + 1) % 3]
        counts = rng.multinomial(int(rng.integers(12, 23)), mix)
        rows.append({
            "id": f"fb-route-{i + 1:03d}",
            "wall_sector": f"FB-{sector + 1}",
            "rollover_week": int((i // 6) % 4 == 3),
            **{f"{name}_moves": int(count) for name, count in zip(MOVES, counts)},
        })
    return rows
