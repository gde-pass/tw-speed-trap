"""The build as a whole, on tiny fake sources: one bad source must never cost
the others their update, and nothing may disappear without a word."""

import sqlite3
from pathlib import Path

import pytest
from twsp_pipeline import cli, raw_store, watch
from twsp_pipeline.fetch import FetchError

HEADER = "CityName,RegionName,Address,DeptNm,BranchNm,Longitude,Latitude,direct,limit\n"
TODAY = "2026-12-25T01:00"
DISTRICTS = Path(__file__).resolve().parents[1] / "data/districts.json"


def csv_7320(count, start=0, city="臺中市"):
    rows = (
        f"{city},西屯區,測試路{i}號前,某某局,某某分局,{120.60 + i * 0.002:.4f},24.17,往北,50\n"
        for i in range(start, start + count)
    )
    return HEADER + "".join(rows)


def parse_a(text, today):
    from twsp_pipeline.parse import parse_7320

    return parse_7320(text, today)


def parse_b(text, today):
    """A second source with the same columns under its own name."""
    cameras, unresolved, stats = parse_a(text, today)
    for cam in cameras:
        cam.source, cam.id = "gov.tw:2", "b" + cam.id
        cam.lat -= 0.05
        cam.description = "乙" + cam.description
    return cameras, unresolved, stats


@pytest.fixture
def build(tmp_path, monkeypatch):
    """build(a=…, b=…) runs the CLI with those texts (or errors) as sources 1 and 2."""
    monkeypatch.setattr(cli, "DATASETS", ((1, parse_a, "gov.tw:7320"), (2, parse_b, "gov.tw:2")))
    monkeypatch.setattr(cli, "resolve_csv_urls", lambda dataset: [f"https://x.tw/{dataset}"])
    db = tmp_path / "assets.db"

    def run(a, b, *extra):
        def download(url):
            body = a if url.endswith("/1") else b
            if isinstance(body, Exception):
                raise body
            return body.encode()

        monkeypatch.setattr(cli, "download", download)
        code = cli.main(
            [
                "--out", str(tmp_path / "out"), "--geojson", str(tmp_path / "c.geojson"),
                "--assets-db", str(db), "--fallback-db", str(db), "--raw-store", str(tmp_path / "raw"),
                "--districts", str(DISTRICTS), "--min-count", "1", "--problems", str(tmp_path / "problems.md"),
                "--summary", str(tmp_path / "summary.md"),
                "--sections", str(tmp_path / "none"), "--curated-points", str(tmp_path / "none"),
                "--overrides", str(tmp_path / "none"), "--road-bearings", str(tmp_path / "none"), *extra,
            ]
        )
        conn = sqlite3.connect(db)
        counts = dict(conn.execute("SELECT source, count(*) FROM cameras GROUP BY source"))
        conn.close()
        problems = tmp_path / "problems.md"
        return code, counts, problems.read_text(encoding="utf-8") if problems.exists() else ""

    run.tmp = tmp_path
    return run


def test_a_renamed_column_costs_only_its_own_source(build):
    assert build(csv_7320(20), csv_7320(20)) == (0, {"gov.tw:7320": 20, "gov.tw:2": 20}, "")
    code, counts, problems = build(csv_7320(22), csv_7320(22).replace("Address", "地址"))
    assert code == 0
    assert counts == {"gov.tw:7320": 22, "gov.tw:2": 20}  # the good source moved on
    assert "gov.tw:2" in problems and "missing columns" in problems
    assert "Needs a maintainer" in (build.tmp / "summary.md").read_text(encoding="utf-8")


def test_an_html_page_or_an_emptied_sheet_is_not_published(build):
    build(csv_7320(20), csv_7320(20))
    for body in ("<html>維護中</html>", HEADER, csv_7320(5)):
        code, counts, problems = build(csv_7320(20), body)
        assert (code, counts["gov.tw:2"]) == (0, 20) and "gov.tw:2" in problems, body[:20]


def test_a_real_shrink_can_be_accepted(build):
    build(csv_7320(20), csv_7320(20))
    code, counts, _ = build(csv_7320(20), csv_7320(12), "--accept-shrink", "gov.tw:2")
    assert code == 1  # the total still fell by a fifth: that needs its own word
    code, counts, problems = build(csv_7320(20), csv_7320(12), "--accept-shrink", "all")
    assert (code, counts["gov.tw:2"], problems) == (0, 12, "")


def test_an_unreachable_host_is_no_maintenance_problem(build):
    build(csv_7320(20), csv_7320(20))
    code, counts, problems = build(csv_7320(20), FetchError("connect timeout"))
    assert (code, counts["gov.tw:2"], problems) == (0, 20, "")


def test_rows_merged_into_a_twin_survive_the_twin(build, monkeypatch):
    # 大中一路/鼎中路口: merged into the national row, then the national list
    # dropped it while 高雄's host was unreachable. The database alone no longer
    # knew the pole; the stored file does.
    def twin(text, today):
        cameras, unresolved, stats = parse_a(text, today)
        for cam in cameras:
            cam.source, cam.id = "gov.tw:2", "b" + cam.id
        return cameras, unresolved, stats

    monkeypatch.setattr(cli, "DATASETS", ((1, parse_a, "gov.tw:7320"), (2, twin, "gov.tw:2")))
    _, counts, _ = build(csv_7320(20), csv_7320(20))
    assert counts == {"gov.tw:7320": 20}
    _, counts, _ = build(csv_7320(19, start=1), FetchError("connect timeout"))
    assert counts == {"gov.tw:7320": 19, "gov.tw:2": 1}


def test_raw_store_round_trip(tmp_path):
    texts = ['a,"拍攝\n行向"\r\n1,北\r\n', "second"]
    raw_store.save(tmp_path, "e-land:fixed", texts, TODAY)
    assert raw_store.load(tmp_path, "e-land:fixed") == raw_store.Stored(texts, TODAY)
    raw_store.save(tmp_path, "e-land:fixed", ["only one"], TODAY)
    assert raw_store.load(tmp_path, "e-land:fixed").texts == ["only one"]
    assert sorted(p.name for p in tmp_path.iterdir()) == ["e-land-fixed.csv", "index.json"]
    assert raw_store.load(tmp_path, "gov.tw:1") is None
    assert raw_store.load(None, "gov.tw:1") is None


@pytest.mark.parametrize("command", [cli.main, watch.main])
def test_help_can_be_printed(command, capsys, monkeypatch):
    # A bare % in a help text: Python 3.14 (GitHub's) refuses to start, older ones crash on --help.
    monkeypatch.setattr("sys.argv", ["command", "--help"])
    with pytest.raises(SystemExit) as stop:
        command()
    assert stop.value.code == 0 and "usage:" in capsys.readouterr().out
