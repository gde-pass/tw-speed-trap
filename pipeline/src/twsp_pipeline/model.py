"""Normalized camera model shared by every pipeline stage."""

from dataclasses import asdict, dataclass

# "section" cameras are average-speed (區間測速) endpoints; they carry a
# section_id and section_role linking the entry and exit points.
CAMERA_TYPES = ("fixed", "mobile", "red_light", "section", "tech", "other")


@dataclass
class Camera:
    id: str
    lat: float
    lon: float
    type: str
    speed_limit: int | None
    bearing: float | None
    city: str
    description: str
    source: str
    last_seen: str  # ISO date of the pipeline run that last saw this point
    section_id: str | None = None
    section_role: str | None = None  # "start" | "end"
    # The compass tag the source published, kept when `bearing` no longer is
    # that tag: corrected against the road (road_bearing.py) or widened to
    # both directions by a twin (dedupe.py). A source restored from the
    # previous snapshot gets its tag back before it is compared again.
    tag_bearing: float | None = None
    # The source says in so many words that both directions are enforced
    # (雙向), as opposed to a null bearing that only means "unknown".
    # In-memory only: dedupe needs it, the artifacts do not.
    explicit_both: bool = False
    # The source flags the row as an average-speed zone (區間測速): one
    # coordinate for a whole stretch, not a camera. In-memory only: a curated
    # section replaces it, or the build says that none does.
    zone_row: bool = False

    def to_dict(self) -> dict:
        data = asdict(self)
        del data["explicit_both"]
        del data["zone_row"]
        return data


@dataclass
class Unresolved:
    """A source row we could not turn into a camera. Never silently dropped:
    these are counted in the report and written to unresolved.csv."""

    source: str
    reason: str
    raw: dict
