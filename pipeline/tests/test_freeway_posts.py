"""Misplaced freeway rows go back to the kilometre their own text names."""

import json
import math
from pathlib import Path

import pytest

from twsp_pipeline.freeway_posts import FreewayPosts, move_to_posts
from twsp_pipeline.model import Camera

SHIPPED = Path(__file__).resolve().parents[1] / "data/freeway_posts.json"

# A straight freeway running south: km k sits k km south of 25°N, posts 200 m apart.
STRAIGHT = FreewayPosts({"1": [(k / 5, 25.0 - k / 5 / 110.94, 121.0) for k in range(0, 1001)]})


def cam(lat, lon, description, source="gov.tw:7320"):
    return Camera(id="x", lat=lat, lon=lon, type="fixed", speed_limit=100, bearing=180.0, city="國道",
                  description=description, source=source, last_seen="2026-12-26")


def test_a_row_off_its_freeway_moves_to_its_kilometre():
    ghost = cam(24.55137, 121.10067, "國道一號北向66.6公里")
    (moved,), report = move_to_posts([ghost], STRAIGHT)
    assert moved.lat == pytest.approx(25.0 - 66.6 / 110.94, abs=1e-5) and moved.lon == pytest.approx(121.0)
    # Everything the list says stays: the id too, or a source restored from the
    # previous database would come back under another one.
    assert (moved.id, moved.bearing, moved.speed_limit, moved.description) == ("x", 180.0, 100, ghost.description)
    assert len(report) == 1 and report[0].startswith("moved 1")
    again, report = move_to_posts([moved], STRAIGHT)
    assert again == [moved] and not report


def test_a_row_on_the_freeway_at_another_kilometre_is_left_in_doubt():
    # 國道八號東向4.2公里 stood at km 1.8: the text could be the mistake.
    doubtful = cam(25.0 - 10 / 110.94, 121.001, "國道一號南向30公里")
    kept, report = move_to_posts([doubtful], STRAIGHT)
    assert kept == [doubtful]
    assert len(report) == 1 and report[0].startswith("in doubt, kept")


@pytest.mark.parametrize(
    "row",
    [
        cam(25.0 - 30.6 / 110.94, 121.003, "國道一號南向30公里"),  # 0.7 km from its post
        cam(23.0, 120.0, "國道五號南向30公里"),  # no posts for that freeway
        cam(23.0, 120.0, "國道一號南向400公里"),  # beyond the last post
        cam(23.0, 120.0, "臺灣大道三段99號前"),
    ],
)
def test_other_rows_are_not_touched(row):
    assert move_to_posts([row], STRAIGHT) == ([row], [])


def test_without_a_table_nothing_moves(tmp_path):
    row = cam(24.55137, 121.10067, "國道一號北向66.6公里")
    assert move_to_posts([row], FreewayPosts.load(tmp_path / "none.json")) == ([row], [])


def test_the_shipped_table_is_a_road():
    posts = FreewayPosts.load(SHIPPED)
    assert {"1", "2", "3", "3甲", "4", "5", "6", "8", "10"} <= set(posts.roads)
    for road, rows in json.loads(SHIPPED.read_text(encoding="utf-8")).items():
        for (km_a, lat_a, lon_a), (km_b, lat_b, lon_b) in zip(rows, rows[1:]):
            chord = math.hypot((lat_b - lat_a) * 110.94, (lon_b - lon_a) * 111.32 * math.cos(math.radians(lat_a)))
            assert 0 < km_b - km_a and chord <= (km_b - km_a) * 1.1 + 0.02, (road, km_a, km_b)
    lat, lon = posts.locate("1", 51.195)
    assert (lat, lon) == (pytest.approx(25.0261, abs=2e-4), pytest.approx(121.2819, abs=2e-4))  # 桃園, not 中壢
