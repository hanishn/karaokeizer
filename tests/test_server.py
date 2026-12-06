import threading
import urllib.error
import urllib.request
from functools import partial
from http.server import ThreadingHTTPServer

import pytest
from karaokeizer.serve_karaoke import KaraokeHTTPServer, RangeRequestHandler


@pytest.fixture
def local_server(tmp_path):
    (tmp_path / "media.bin").write_bytes(b"0123456789")
    (tmp_path / "Karaoke Validation.html").write_text("launcher", encoding="utf-8")
    ssli = tmp_path / "karaoke" / "ssli"
    ssli.mkdir(parents=True)
    (ssli / "index.html").write_text("SSLI", encoding="utf-8")
    handler = partial(RangeRequestHandler, directory=str(tmp_path))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def request(server, path, *, host=None, headers=None):
    port = server.server_port
    request_headers = {"Host": host or f"127.0.0.1:{port}", **(headers or {})}
    return urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{port}{path}", headers=request_headers))


def test_server_supports_ranges_and_security_headers(local_server):
    with request(local_server, "/media.bin", headers={"Range": "bytes=2-5"}) as response:
        assert response.status == 206
        assert response.read() == b"2345"
        assert response.headers["X-Content-Type-Options"] == "nosniff"
        assert "connect-src 'self'" in response.headers["Content-Security-Policy"]
        assert f"media-src 'self' http://127.0.0.1:{local_server.server_port} http://localhost:{local_server.server_port}" in response.headers["Content-Security-Policy"]
        assert "frame-ancestors 'none'" in response.headers["Content-Security-Policy"]


def test_server_allows_only_packaged_ssli_to_be_same_origin_framed(local_server):
    with request(local_server, "/karaoke/ssli/index.html?exhibitHost=1") as response:
        assert "frame-ancestors 'self'" in response.headers["Content-Security-Policy"]


def test_server_allows_launcher_to_probe_same_origin_players(local_server):
    with request(local_server, "/Karaoke%20Validation.html") as response:
        policy = response.headers["Content-Security-Policy"]
        assert "connect-src 'self'" in policy
        assert "frame-ancestors 'none'" in policy
        assert b"Karaoke Party Library" in response.read()


def test_server_allows_packaged_ssli_under_album_subdirectory(local_server, tmp_path):
    nested = tmp_path / "album" / "karaoke" / "ssli"
    nested.mkdir(parents=True)
    (nested / "index.html").write_text("SSLI", encoding="utf-8")
    with request(local_server, "/album/karaoke/ssli/index.html") as response:
        assert "frame-ancestors 'self'" in response.headers["Content-Security-Policy"]


def test_server_rejects_bad_host_and_directory_listing(local_server):
    with pytest.raises(urllib.error.HTTPError) as bad_host:
        request(local_server, "/media.bin", host="attacker.example")
    assert bad_host.value.code == 421
    with pytest.raises(urllib.error.HTTPError) as listing:
        request(local_server, "/")
    assert listing.value.code == 403


def test_server_backlog_supports_multistem_fanout():
    assert KaraokeHTTPServer.request_queue_size >= 32
