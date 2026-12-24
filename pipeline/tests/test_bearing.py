import pytest
from twsp_pipeline.normalize import parse_bearing, parse_limit, slow_lane_limit, states_both_directions

# Real values observed in dataset 7320 (拍攝方向 / direct column).
CASES = [
    ("雙向", None),
    ("南北雙向", None),
    ("東西雙向", None),
    ("北向南", 180.0),
    ("南向北", 0.0),
    ("西向東", 90.0),
    ("東向西", 270.0),
    ("往南", 180.0),
    ("往北", 0.0),
    ("南向", 180.0),
    ("北向", 0.0),
    ("北往南", 180.0),
    ("南往北", 0.0),
    ("西南向東北", 45.0),
    ("東北向西南", 225.0),
    ("東南向西北", 315.0),
    ("", None),
    (None, None),
    ("不詳", None),  # unparseable → both directions (fail-safe)
    ("南北向", None),  # both directions without 雙 marker
    (" 往北 ", 0.0),
    ("南向北(超速闖紅燈)", 0.0),  # the note names no direction
    ("南北雙向(超速闖紅燈)", None),
    ("南向北(雙向)", None),
    ("往北方向", 0.0),
    ("北上方向", None),  # a route word, not a compass one
]


@pytest.mark.parametrize(("text", "expected"), CASES)
def test_parse_bearing(text, expected):
    assert parse_bearing(text) == expected


def test_from_to_text_is_read_from_the_approach_side():
    # Straight movements: the "to" side equals the opposite of the "from" side.
    assert parse_bearing("北向南") == 180.0
    assert parse_bearing("西往東") == 90.0
    assert parse_bearing("東北向西南") == 225.0
    # Turn movements (Kaohsiung 違規左轉 cameras): the rider approaches from the
    # west heading east; the camera must alert eastbound riders, not northbound.
    assert parse_bearing("西往北") == 90.0
    assert parse_bearing("北往西") == 180.0


def test_states_both_directions_only_when_the_source_says_so():
    for text in ("雙向", "南北雙向", "全向", "多向", "東西南北", "南北向", "東西向", "北向南、南向北", "東、西\n雙向"):
        assert states_both_directions(text), text
    for text in (None, "", "不詳", "往大溪方向", "北上車道", "北向南", "往北"):
        assert not states_both_directions(text), text


def test_the_slow_lane_limit_is_the_one_a_scooter_must_keep():
    assert parse_limit("快車道60\n機慢車道40") == 40
    assert slow_lane_limit("台74甲線3.4公里(慢車道速限40公里/小時)") == 40
    assert slow_lane_limit("中門路與南星路口(慢車道)") is None
    assert parse_limit("50") == 50 and parse_limit("90/80") is None
