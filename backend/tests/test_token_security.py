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
