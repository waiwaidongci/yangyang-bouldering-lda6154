"""Input contract for 抱石馆改线动作覆盖排程."""
from pydantic import BaseModel, ConfigDict, Field


SLUG = 'yangyang-bouldering-lda'
TITLE = '抱石馆改线动作覆盖排程'
METHOD = '潜在狄利克雷分配 LDA'
TEAM = '折桥抱石馆三人改线小组，负责六个墙区的线路轮换'
WORKFLOW = '领班每周用动作卡给线路上常见的六种动作录频数。单一标签忽略了复合动作，热门动作占满抽样名额，同一墙区容易在改线前留下盲区。'
DOWNSTREAM = '向改线计划员交接每条线路的主题构成和分墙区覆盖复看次序，按可用复看名额分配多样化样线。'
RESOURCE = 'bouldering-route-movement-logs'
SAMPLE_FILE = 'foldbridge-route-moves-W48.csv'
MIN_ROWS = 35
# A wall's fit needs other walls' cards, so revisions must keep enough routes
# to judge every wall on its own counts.
MIN_WALLS = 2
RECOUNT_RULE = {
    "fit": 'other_walls_cards',
    "judge": 'own_wall_counts',
    "gate": 'holdout_token_log_gain per wall',
    "mixed": 'topic_strength below 0.68',
    "dispatch": 'an approved run dispatches the mixed routes of every wall that meets the gate',
    "release": 'the full coverage walkthrough release needs every judged wall at the gate',
    "correction": 'unclaimed tickets wait for a new judgment; claimed tickets finish on their original basis',
    "late_calculation": 'a run on a superseded revision dispatches nothing',
}


class Observation(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False, strict=True)
    id: str = Field(min_length=1, max_length=48, pattern=r"^[A-Za-z0-9._-]+$")
    wall_sector: str = Field(min_length=1, max_length=32, pattern=r"^[A-Za-z0-9._-]+$")
    rollover_week: int = Field(ge=0, le=1)
    sidepull_moves: int = Field(ge=0, le=30)
    stem_moves: int = Field(ge=0, le=30)
    heelhook_moves: int = Field(ge=0, le=30)
    toehook_moves: int = Field(ge=0, le=30)
    mantle_moves: int = Field(ge=0, le=30)
    sloper_moves: int = Field(ge=0, le=30)


class Parameters(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, strict=True)
    topic_count: int = Field(3, ge=2, le=5)


def normalize(rows):
    identifiers = {row["id"] for row in rows}
    if len(identifiers) != len(rows):
        raise ValueError("Observation IDs must be unique within a batch.")
    return rows


def changed_routes(old_rows, new_rows):
    """IDs whose counts or wall membership differ between two revisions."""
    before = {row["id"]: row for row in old_rows}
    after = {row["id"]: row for row in new_rows}
    changed = set()
    for route_id in before.keys() | after.keys():
        if before.get(route_id) != after.get(route_id):
            changed.add(route_id)
    return sorted(changed)


def changed_walls(old_rows, new_rows, changed_ids):
    walls = {row["wall_sector"] for row in old_rows if row["id"] in changed_ids}
    walls |= {row["wall_sector"] for row in new_rows if row["id"] in changed_ids}
    return sorted(walls)


def wall_counts(rows):
    counts = {}
    for row in rows:
        counts[row["wall_sector"]] = counts.get(row["wall_sector"], 0) + 1
    return counts
