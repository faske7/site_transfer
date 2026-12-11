"""Cookie-only scope, cancellation, redaction and export regression."""
from contextlib import contextmanager
from copy import deepcopy
import hashlib
import json
from zipfile import ZipFile

import pytest
from PIL import Image

from site_transfer import cookie_capture as capture
from site_transfer.browser import origin, context_for
from site_transfer.cookie_lifecycle import lifecycle_path, capture_lifecycle
from site_transfer.pipeline import CaptureCancelled
from test_cookie_consent import browser
from test_cookie_lifecycle import automatic_options, URL, VIEW


def config():
    return {"source": {"url": URL, "pages": ["/catalog", "/contact"]},
            "target": {"project_name": "cookie_fixture"},
            "discovery": {"enabled": True, "max_pages": 30}}


def fake_runtime(monkeypatch, calls):
    @contextmanager
    def chromium():
        yield object()

    def lifecycle(browser, factory, viewport, expected, root, url, consent, branch, cancelled, **kwargs):
        assert kwargs["capture_unrecognized"] is True
        assert consent["lifecycle"]["allow_accept_all"] is True
        assert consent["lifecycle"]["mode"] == "automatic"
        calls.append((url, viewport["name"], branch))
        name = lifecycle_path(url, viewport["name"], branch, "fresh")
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (16, 16), "blue").save(path)
        return {"url": url, "viewport": viewport["name"], "branch": branch,
                "status": "partial", "code": "missing_banner", "network_status": "inconclusive",
                "steps": [{"phase": "fresh", "status": "failed",
                           "image": {"status": "captured", "path": name,
                                     "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                                     "quality": {"status": "valid"}}}]}
    monkeypatch.setattr(capture, "chromium", chromium)
    monkeypatch.setattr(capture, "public_url", origin)
    monkeypatch.setattr(capture, "capture_lifecycle", lifecycle)


def test_cookie_only_requires_explicit_authorization(tmp_path):
    with pytest.raises(ValueError, match="Explicit authorization"):
        capture.capture_cookie_only(config(), tmp_path / "run")
    assert not (tmp_path / "run").exists()


def test_cookie_only_isolated_scope_and_archive(monkeypatch, tmp_path):
    calls, checkpoints = [], []
    fake_runtime(monkeypatch, calls)
    cfg = config()
    original = deepcopy(cfg)
    root = tmp_path / "run"
    result = capture.capture_cookie_only(cfg, root, checkpoints.append, allow_accept_all=True)
    assert cfg == original
    assert result["routes"] == [URL]
    assert calls == [(URL, view, branch) for view in ("desktop", "mobile")
                     for branch in ("reject", "accept", "custom")]
    assert [m["completed"] for m in checkpoints] == [0, 1, 2, 3, 4, 5, 6, 6]
    assert result["completed"] == result["total"] == 6
    assert result["artifacts"] == []
    assert len(result["errors"]) == 12
    assert {p.name for p in root.iterdir()} == {"routes.json", "capture-manifest.json", "screenshots"}
    assert len(capture.cookie_images(result)) == 6
    job = {"capture_mode": capture.MODE, "status": "partial", "manifest": result}
    output = tmp_path / "cookie.zip"
    capture.build_cookie_archive(job, root, output)
    with ZipFile(output) as archive:
        assert set(archive.namelist()) == {"README.md", "capture-manifest.json", *capture.cookie_images(result)}
        assert json.loads(archive.read("capture-manifest.json")) == result
    path = root / next(iter(capture.cookie_images(result)))
    path.write_bytes(b"tampered")
    with pytest.raises(ValueError, match="checksum"):
        capture.build_cookie_archive(job, root, tmp_path / "bad.zip")


def test_cookie_only_cancel_at_branch_boundary(monkeypatch, tmp_path):
    calls = []
    fake_runtime(monkeypatch, calls)
    root = tmp_path / "run"
    with pytest.raises(CaptureCancelled):
        capture.capture_cookie_only(config(), root, cancelled=lambda: bool(calls),
                                    allow_accept_all=True)
    assert len(calls) == 1
    assert json.loads((root / "capture-manifest.json").read_text())["completed"] == 1


def test_unrecognized_banner_keeps_diagnostic_screenshot(browser, tmp_path):
    html = ("<!doctype html><meta charset=utf-8><style>body{background:#cceeff;"
            "color:#123456;font-size:24px}</style><h1>Public synthetic page</h1>"
            "<p>No consent control in this fixture.</p>")
    def factory(browser, viewport, expected, network_gate=None):
        ctx = context_for(browser, viewport, expected, network_gate)
        ctx.route("**/*", lambda r: r.fulfill(status=200, content_type="text/html; charset=utf-8", body=html)
                  if r.request.url == URL and not network_gate["scroll_read_only"] else r.fallback())
        return ctx
    row = capture_lifecycle(browser, factory, VIEW, origin(URL), tmp_path, URL,
                            automatic_options(), "reject", lambda: False, capture_unrecognized=True)
    assert row["status"] == "partial", row
    assert row["code"] == "missing_banner", row
    assert len(row["steps"]) == 1, row
    step = row["steps"][0]
    assert step["phase"] == "fresh" and step["status"] == "failed", row
    assert step["image"]["status"] == "captured", row
    assert step["component"]["status"] == "unavailable", row
    assert not row.get("preflight")
