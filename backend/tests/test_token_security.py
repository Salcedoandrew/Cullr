"""Launch-token handling: the credential must not leak into logs, URLs the
browser keeps, or JS-readable storage. See the token-security audit."""

from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _load_desktop():
    spec = importlib.util.spec_from_file_location(
        "cullr_desktop", ROOT / "desktop" / "cullr_desktop.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_ready_line_omits_the_token_unless_smoke_opt_in():
    """--server-only stdout is captured into logs; the token may only ride
    the ready line when a packaging smoke test explicitly asks for it."""
    desktop = _load_desktop()
    line = desktop._ready_line("http://127.0.0.1:8123", "sekret", environ={})
    assert line == "ready http://127.0.0.1:8123/"
    assert "sekret" not in line
    opted = desktop._ready_line("http://127.0.0.1:8123", "sekret",
                                environ={"CULLR_SMOKE_TOKEN": "1"})
    assert opted == "ready http://127.0.0.1:8123/?token=sekret"


def _client(tmp_path):
    from fastapi.testclient import TestClient

    from culler.api import create_app

    app = create_app(tmp_path / "data")
    return app, TestClient(app, base_url="http://127.0.0.1")


def test_session_exchange_sets_httponly_cookie(tmp_path):
    """Dev UI: token presented once in a header, cookie carries the rest;
    no JS-readable copy and no token in any URL the UI builds."""
    app, client = _client(tmp_path)
    with client:
        assert client.post("/api/session").status_code == 401
        exchanged = client.post(
            "/api/session", headers={"X-Cullr-Token": app.state.auth_token})
        assert exchanged.status_code == 200
        cookie = exchanged.headers.get("set-cookie", "")
        assert "httponly" in cookie.lower()
        assert "samesite=strict" in cookie.lower()
        assert "path=/" in cookie.lower()
        assert client.get("/api/libraries").status_code == 200


def test_cookie_mutation_needs_the_custom_header(tmp_path):
    """CSRF: a same-site page on another loopback port could form-POST with
    the cookie; without the custom header (which forces a CORS preflight
    it cannot pass) the mutation is refused and nothing is created."""
    app, client = _client(tmp_path)
    with client:
        client.post("/api/session",
                    headers={"X-Cullr-Token": app.state.auth_token})
        forged = client.post("/api/folders",
                             json={"parent": str(tmp_path), "name": "nope"})
        assert forged.status_code == 403
        assert not (tmp_path / "nope").exists()
        legit = client.post(
            "/api/folders", json={"parent": str(tmp_path), "name": "made"},
            headers={"X-Cullr-Request": "1"})
        assert legit.status_code == 201
        # Header-token callers are not ambient credentials: no extra header.
        scripted = client.post(
            "/api/folders", json={"parent": str(tmp_path), "name": "script"},
            headers={"X-Cullr-Token": app.state.auth_token})
        assert scripted.status_code == 201


def test_origin_must_be_same_origin_or_the_dev_server(tmp_path):
    """Any loopback port used to pass as an Origin; only this app's own
    origin and the Vite dev origin may drive the API."""
    app, client = _client(tmp_path)
    headers = {"X-Cullr-Token": app.state.auth_token}
    with client:
        other_app = client.get(
            "/api/capabilities",
            headers={**headers, "Origin": "http://127.0.0.1:9999"})
        assert other_app.status_code == 403
        dev = client.get(
            "/api/capabilities",
            headers={**headers, "Origin": "http://127.0.0.1:5173"})
        assert dev.status_code == 200
        own = client.get(
            "/api/capabilities",
            headers={**headers, "Host": "127.0.0.1:8123",
                     "Origin": "http://127.0.0.1:8123"})
        assert own.status_code == 200
        # The old test-harness host allowance is gone from production.
        harness = client.get("/api/capabilities",
                             headers={**headers, "Host": "testserver"})
        assert harness.status_code == 403


def test_preflight_is_the_only_unauthenticated_api_request(tmp_path):
    app, client = _client(tmp_path)
    with client:
        preflight = client.options(
            "/api/libraries",
            headers={"Origin": "http://127.0.0.1:5173",
                     "Access-Control-Request-Method": "POST"})
        assert preflight.status_code == 200
        assert preflight.headers.get("access-control-allow-origin") == \
            "http://127.0.0.1:5173"
        foreign = client.options(
            "/api/libraries",
            headers={"Origin": "https://evil.example.com",
                     "Access-Control-Request-Method": "POST"})
        assert foreign.status_code == 403
        plain = client.options("/api/libraries")
        assert plain.status_code == 401


def test_junk_token_is_a_401_not_a_500(tmp_path):
    """Non-ASCII token bytes must fail closed, not raise in compare_digest."""
    app, client = _client(tmp_path)
    with client:
        response = client.get("/api/capabilities",
                              headers={b"X-Cullr-Token": "café".encode("latin-1")})
        assert response.status_code == 401


def test_serve_refuses_a_non_loopback_host(capsys):
    """culler serve --host 0.0.0.0 would put a filesystem API and its bearer
    token on the LAN; loopback-only is enforced, not just documented."""
    from types import SimpleNamespace

    from culler.cli import _is_loopback_host, cmd_serve

    assert _is_loopback_host("127.0.0.1")
    assert _is_loopback_host("::1")
    assert _is_loopback_host("localhost")
    assert not _is_loopback_host("0.0.0.0")
    assert not _is_loopback_host("192.168.1.10")
    assert not _is_loopback_host("example.com")
    args = SimpleNamespace(host="0.0.0.0", port=8000, data_dir=None)
    assert cmd_serve(args) == 2
    assert "non-loopback" in capsys.readouterr().err
