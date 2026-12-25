from pathlib import Path

import pytest

from twsp_pipeline.model import Camera
from twsp_pipeline.overrides import apply_overrides, load_overrides, outdated_limits


def cam(source: str, description: str) -> Camera:
    return Camera("id", 24.0, 120.6, "fixed", None, None, "臺中市", description, source, "2026-10-08T00:00")


def test_drop_matches_exact_source_and_description_and_reports_unmatched():
    overrides = [
        {"source": "gov.tw:7320", "description": "北屯區北屯路與松竹路口(往市區方向)", "keep": "gov.tw:83881"},
        {"source": "gov.tw:83881", "description": "vanished row", "keep": "gov.tw:7320"},
    ]
    cameras = [
        cam("gov.tw:7320", "北屯區北屯路與松竹路口(往市區方向)"),
        cam("gov.tw:83881", "北屯區北屯路與松竹路口(往市區方向)"),  # the kept copy: other source
        cam("gov.tw:7320", "unrelated"),
    ]
    kept, dropped, unmatched = apply_overrides(cameras, overrides)
    assert [c.source for c in kept] == ["gov.tw:83881", "gov.tw:7320"]
    assert dropped == {"gov.tw:7320": 1}
    assert [o["description"] for o in unmatched] == ["vanished row"]


def test_shipped_overrides_file_is_well_formed_and_keeps_name_another_source():
    overrides = load_overrides(Path(__file__).resolve().parents[2] / "pipeline/data/overrides.yaml")
    assert overrides, "overrides.yaml should list the curated drops"
    for entry in overrides:
        assert entry["keep"] != entry["source"], entry
        assert entry["evidence"], entry


def test_missing_file_means_no_overrides(tmp_path: Path):
    assert load_overrides(tmp_path / "none.yaml") == []


def test_entry_without_description_is_rejected(tmp_path: Path):
    path = tmp_path / "bad.yaml"
    path.write_text("drop:\n  - source: gov.tw:7320\n", encoding="utf-8")
    with pytest.raises(ValueError):
        load_overrides(path)


def test_a_limit_that_changed_upstream_is_reported():
    def limited(source: str, limit: int | None) -> Camera:
        row = cam(source, "西屯區西屯路三段與遠東街口")
        row.speed_limit = limit
        return row

    overrides = [{"source": "gov.tw:7320", "description": "西屯區西屯路三段與遠東街口", "keep": "curated:points.yaml"}]
    ours = limited("curated:points.yaml", 50)
    assert outdated_limits([limited("gov.tw:7320", 50), ours], overrides) == []
    assert outdated_limits([limited("gov.tw:7320", None), ours], overrides) == []
    assert outdated_limits([limited("gov.tw:83881", 60), ours], overrides) == []  # not a row the copy replaces
    (line,) = outdated_limits([limited("gov.tw:7320", 40), ours], overrides)
    assert "says 40" in line and "50" in line
