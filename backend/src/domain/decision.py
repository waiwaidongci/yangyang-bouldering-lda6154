"""Handoff criterion for 抱石馆改线动作覆盖排程."""


RULE = {"metric": 'holdout_token_log_gain', "operator": '>=', "threshold": 0.06,
        "success_action": 'release_wall_coverage_walkthroughs', "fallback_action": 'repeat_route_movement_tallies'}


def handoff(result):
    value = result["metrics"][RULE["metric"]]
    eligible = value >= RULE["threshold"]
    return {
        **RULE, "observed": value, "eligible": eligible,
        "action": RULE["success_action"] if eligible else RULE["fallback_action"],
        "review_ids": [row["id"] for row in result["records"] if row["review"]],
    }
