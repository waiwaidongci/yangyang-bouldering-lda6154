"""Select expiring references for topics underrepresented on each wall."""
from collections import Counter


def plan(records, capacity):
    active = Counter(
        (row["wall_sector"], row["movement_topic"])
        for row in records if not row["rollover_week"] and not row["review"]
    )
    retiring = [
        row for row in records if row["rollover_week"] and not row["review"]
    ]
    retiring.sort(key=lambda row: (
        active[(row["wall_sector"], row["movement_topic"])],
        -row["topic_strength"], row["wall_sector"], row["id"],
    ))

    items = []
    covered = set()
    for row in retiring:
        if len(items) == capacity:
            break
        sector_topic = row["wall_sector"], row["movement_topic"]
        if sector_topic in covered:
            continue
        covered.add(sector_topic)
        items.append({
            "id": row["id"], "wall_sector": row["wall_sector"], "movement_topic": row["movement_topic"],
            "topic_strength": row["topic_strength"], "continuing_examples": active[sector_topic],
            "reason": "archive_before_removal" if active[sector_topic] == 0 else "compare_before_removal",
        })
    possible_cells = {(row["wall_sector"], row["movement_topic"]) for row in retiring}
    return {
        "items": items,
        "capacity_unit": "route_walkthrough_slots",
        "eligible_sector_topic_pairs": len(possible_cells),
        "deferred_sector_topic_pairs": len(possible_cells - covered),
        "retiring_mixed_routes": sum(row["rollover_week"] and row["review"] for row in records),
    }
