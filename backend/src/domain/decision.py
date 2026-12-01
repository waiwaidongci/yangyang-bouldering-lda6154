"""Handoff criterion for 抱石馆改线动作覆盖排程.

The gain gate is judged per wall: each wall's routes are scored against a topic
fit learned from the other walls' cards. Approval is recorded on the run, and a
wall dispatches its own recount tickets as soon as that wall reaches the gate.
The full coverage walkthrough release still needs every wall.
"""


RULE = {"metric": 'holdout_token_log_gain', "operator": '>=', "threshold": 0.06,
        "success_action": 'release_wall_coverage_walkthroughs', "fallback_action": 'repeat_route_movement_tallies'}


def wall_handoff(gain):
    eligible = gain >= RULE["threshold"]
    return {
        **RULE, "observed": gain, "eligible": eligible,
        "action": RULE["success_action"] if eligible else RULE["fallback_action"],
    }


def handoff(walls):
    """Combine per-wall judgments into one run-level handoff."""
    judged = {wall["wall_sector"]: wall["handoff"] for wall in walls}
    eligible = bool(judged) and all(item["eligible"] for item in judged.values())
    eligible_walls = sorted(wall for wall, item in judged.items() if item["eligible"])
    failing = sorted(wall for wall, item in judged.items() if not item["eligible"])
    review_ids = [
        record["id"]
        for wall in sorted(walls, key=lambda item: item["wall_sector"])
        for record in wall["records"] if record["review"]
    ]
    return {
        **RULE,
        "observed": min((item["observed"] for item in judged.values()), default=None),
        "eligible": eligible,
        "eligible_walls": eligible_walls,
        "failing_walls": failing,
        "action": RULE["success_action"] if eligible else RULE["fallback_action"],
        "review_ids": review_ids,
        "walls": judged,
        "walls_judged": len(judged),
    }
