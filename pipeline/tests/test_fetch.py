import threading
import time
from collections import defaultdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
import requests
from twsp_pipeline import fetch


@pytest.fixture(autouse=True)
def _clean_host_cache(monkeypatch):
    monkeypatch.setattr(fetch, "_timed_out_hosts", set())
    monkeypatch.setattr(fetch, "_wasted_s", defaultdict(float))


def test_connect_timeout_fails_fast_for_the_whole_host(monkeypatch):
    calls = []

    def timing_out_get(url, **kwargs):
        calls.append(url)
        raise requests.exceptions.ConnectTimeout(f"connect to {url} timed out")

    monkeypatch.setattr(fetch._session, "get", timing_out_get)

    with pytest.raises(fetch.FetchError):
        fetch._get("https://data.kcg.gov.tw/File/DirectDownload/aaa")
    assert len(calls) == 1  # no retry loop after a 60 s connect timeout

    with pytest.raises(fetch.FetchError, match="already timed out"):
        fetch._get("https://data.kcg.gov.tw/File/DirectDownload/bbb")
    assert len(calls) == 1  # second dataset on the dead host never hits the network

    # Other hosts are unaffected by the kcg timeout.
    with pytest.raises(fetch.FetchError):
        fetch._get("https://data.gov.tw/api/v2/rest/dataset/7320")
    assert len(calls) == 2


class _Handler(BaseHTTPRequestHandler):
    """/fast answers at once; /drip promises 100 kB and sends a byte at a time."""

    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path == "/fast":
            body = b"id,name\n1,ok\n"
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_response(200)
        self.send_header("Content-Length", "100000")
        self.end_headers()
        try:
            for _ in range(100000):
                self.wfile.write(b"x")
                self.wfile.flush()
                time.sleep(0.02)
        except (BrokenPipeError, ConnectionResetError):
            pass


@pytest.fixture
def local_server():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


def test_ssl_context_bundles_the_twca_intermediate():
    subjects = [dict(rdn[0] for rdn in cert["subject"]) for cert in fetch._ssl_context().get_ca_certs()]
    names = {s.get("commonName") for s in subjects}
    assert "TWCA Secure SSL Certification Authority" in names  # bundled: ws.kinmen.gov.tw omits it
    assert "TWCA Global Root CA" in names  # its issuer, from certifi — the chain still ends at a public root


def test_every_bundled_intermediate_chains_to_a_certifi_root_and_is_valid():
    import ssl

    import certifi

    def common_name(name):
        return dict(rdn[0] for rdn in name).get("commonName")

    roots = {common_name(c["subject"]) for c in ssl.create_default_context(cafile=certifi.where()).get_ca_certs()}
    for bundle in fetch._EXTRA_CA_DIR.glob("*.pem"):
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.load_verify_locations(cafile=str(bundle))
        certs = {common_name(c["subject"]): c for c in ctx.get_ca_certs()}
        for cert in certs.values():
            assert ssl.cert_time_to_seconds(cert["notAfter"]) > time.time(), bundle.name
            issuer = common_name(cert["issuer"])
            assert issuer in roots or common_name(certs[issuer]["issuer"]) in roots, (bundle.name, issuer)


def test_a_bundled_file_can_complete_a_chain_but_never_anchor_one():
    import ssl

    assert not fetch._ssl_context().verify_flags & ssl.VERIFY_X509_PARTIAL_CHAIN


def test_fast_response_returns_body(local_server):
    assert fetch._get(f"{local_server}/fast") == b"id,name\n1,ok\n"


def test_drip_feed_hits_wall_clock_deadline_and_writes_host_off(local_server, monkeypatch):
    monkeypatch.setattr(fetch, "DEADLINE_S", 0.3)
    started = time.monotonic()
    with pytest.raises(fetch.FetchError, match="wall clock"):
        fetch._get(f"{local_server}/drip")
    assert time.monotonic() - started < 5  # one attempt, not RETRIES x 2 identities
    with pytest.raises(fetch.FetchError, match="already timed out"):
        fetch._get(f"{local_server}/drip-again")


def test_size_cap_stops_the_download_early(local_server, monkeypatch):
    monkeypatch.setattr(fetch, "MAX_DOWNLOAD_BYTES", 8)
    with pytest.raises(fetch.FetchError, match="larger than 8 bytes"):
        fetch._get(f"{local_server}/fast")


def test_split_resource_urls_handles_crlf_joined_fields():
    field = "https://a.gov.tw/download?id=1%3D%3D\r\n\r\nhttps://a.gov.tw/download?id=2\r\n\r\nhttps://a.gov.tw/x.csv\r\n"
    assert fetch.split_resource_urls(field) == [
        "https://a.gov.tw/download?id=1%3D%3D",
        "https://a.gov.tw/download?id=2",
        "https://a.gov.tw/x.csv",
    ]
    assert fetch.split_resource_urls("https://a.gov.tw/one.csv") == ["https://a.gov.tw/one.csv"]
    assert fetch.split_resource_urls("") == []


def test_direct_dataset_resolves_to_its_own_urls_without_the_portal_api():
    from twsp_pipeline.fetch import DirectDataset, resolve_csv_url, resolve_csv_urls

    dataset = DirectDataset("e-land:fixed", "opendata.e-land.gov.tw", ("https://example.test/a.csv", "https://example.test/b.csv"))
    assert resolve_csv_urls(dataset) == ["https://example.test/a.csv", "https://example.test/b.csv"]
    assert resolve_csv_url(dataset) == "https://example.test/a.csv"


class _Clock:
    """time.monotonic() that only moves when a fake request spends time."""

    def __init__(self):
        self.now = 0.0

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


@pytest.mark.parametrize(
    ("error", "spent"),
    [
        # newdatacenter.taichung.gov.tw: accepts, never answers
        (requests.exceptions.ReadTimeout("read timed out"), 60),
        # www.klg.gov.tw: IPv4 hangs, then its IPv6 address is unreachable
        (requests.exceptions.ConnectionError("[Errno 101] Network is unreachable"), 20),
    ],
)
def test_any_kind_of_dead_host_is_written_off_within_its_budget(monkeypatch, error, spent):
    clock = _Clock()
    monkeypatch.setattr(fetch, "time", clock)

    def failing_get(url, **kwargs):
        clock.now += spent
        raise error

    monkeypatch.setattr(fetch._session, "get", failing_get)
    with pytest.raises(fetch.FetchError, match="written off"):
        fetch._get("https://slow.gov.tw/a.csv")
    first = clock.now
    assert first <= fetch.HOST_BUDGET_S + spent + 10  # was 363 s per dataset
    with pytest.raises(fetch.FetchError, match="already timed out"):
        fetch._get("https://slow.gov.tw/b.csv")
    assert clock.now == first  # its second dataset costs nothing


def test_the_dataset_api_itself_is_never_written_off(monkeypatch):
    clock = _Clock()
    monkeypatch.setattr(fetch, "time", clock)

    def failing_get(url, **kwargs):
        clock.now += 60
        raise requests.exceptions.ReadTimeout("read timed out")

    monkeypatch.setattr(fetch._session, "get", failing_get)
    for _ in range(2):
        with pytest.raises(fetch.FetchError) as caught:
            fetch._get("https://data.gov.tw/api/v2/rest/dataset/7320")
        assert "already timed out" not in str(caught.value)


def test_a_maintenance_page_is_a_fetch_error_not_a_crash(monkeypatch):
    monkeypatch.setattr(fetch, "_get", lambda url: b"<html>maintenance</html>")
    with pytest.raises(fetch.FetchError, match="not JSON"):
        fetch._get_json("https://data.gov.tw/api/v2/rest/dataset/7320")
    with pytest.raises(fetch.FetchError, match="corrupt ZIP"):
        fetch.extract_csv_payloads(b"PK\x03\x04 truncated")


def _distributions(*entries):
    return {
        "success": True,
        "result": {
            "distribution": [
                {"resourceFormat": "CSV", "resourceDescription": text, "resourceDownloadUrl": url} for text, url in entries
            ]
        },
    }


def test_the_latest_edition_is_read_when_all_are_listed(monkeypatch):
    # 高雄 176558, order as published: the first entry is the oldest list.
    listing = _distributions(
        ("高雄市115年交通局建置科技執法設備設置地點第1次公告", "https://k.tw/1"),
        ("高雄市115年交通局建置科技執法設備設置地點第4次公告", "https://k.tw/4"),
        ("高雄市115年交通局建置科技執法設備設置地點第3次公告", "https://k.tw/3"),
    )
    monkeypatch.setattr(fetch, "_get_json", lambda url: listing)
    assert fetch.resolve_csv_urls(176558) == ["https://k.tw/4"]


def test_a_second_csv_that_is_no_edition_is_ignored(monkeypatch):
    # 臺北 130111: the list, then a table of ticket counts.
    listing = _distributions(("設置地點一覽表", "https://t.tw/list"), ("取締件數統計表", "https://t.tw/counts"))
    monkeypatch.setattr(fetch, "_get_json", lambda url: listing)
    assert fetch.resolve_csv_urls(130111) == ["https://t.tw/list"]
