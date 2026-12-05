import copy
import hashlib
import io

import pytest
from PIL import Image, ImageDraw

from site_transfer.cookie_evidence import capture_before, before_path, selected_cookie_files, GAPS
from site_transfer.config import validate_config, ConfigError
from site_transfer.manifest import selected_files
from site_transfer.pipeline import CaptureCancelled


URL = "https://example.com/"
VIEW = "desktop"


class FakePage:
    url = URL

    def __init__(self, data):
        self.data = data

    def screenshot(self, **kwargs):
        assert kwargs["full_page"] is False
        assert kwargs["timeout"] <= 1500
        return self.data


def png():
    image = Image.new("RGB", (64, 64), "white")
    ImageDraw.Draw(image).rectangle((0, 0, 20, 20), fill="blue")
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def manifest(before):
    return {"routes": [URL], "artifacts": [], "cookie_evidence": [
        {"url": URL, "viewport": VIEW, "strategy": "reject_optional",
         "outcome": "dismissed", "before": before, "after_baseline_index": None,
         "not_verified": list(GAPS)}
    ]}


def test_before_capture_and_allowlist(tmp_path):
    data = png()
    before = capture_before(FakePage(data), tmp_path, URL, VIEW, 1000, lambda: False)
    path = before_path(URL, VIEW)
    assert before["status"] == "captured"
    assert (tmp_path / path).read_bytes() == data
    assert before["sha256"] == hashlib.sha256(data).hexdigest()
    assert selected_cookie_files(manifest(before)) == {path: before["sha256"]}
    assert selected_files(manifest(before))[path] == before["sha256"]


def test_invalid_png_not_published(tmp_path):
    result = capture_before(FakePage(b"invalid"), tmp_path, URL, VIEW, 1000, lambda: False)
    assert result["status"] == "unavailable"
    assert not list(tmp_path.rglob("*.png"))


def test_cancel_before_screenshot(tmp_path):
    with pytest.raises(CaptureCancelled):
        capture_before(FakePage(png()), tmp_path, URL, VIEW, 1000, lambda: True)


def test_missing_budget_not_published(tmp_path):
    result = capture_before(FakePage(png()), tmp_path, URL, VIEW, 0, lambda: False)
    assert result["code"] == "consent_budget_exhausted"


@pytest.mark.parametrize("change", ["path", "digest", "duplicate", "route", "index", "viewport"])
def test_invalid_records_rejected(tmp_path, change):
    before = capture_before(FakePage(png()), tmp_path, URL, VIEW, 1000, lambda: False)
    data = manifest(before)
    row = data["cookie_evidence"][0]
    if change == "path":
        before["path"] = "../private.png"
    elif change == "digest":
        before["sha256"] = "bad"
    elif change == "duplicate":
        data["cookie_evidence"].append(copy.deepcopy(row))
    elif change == "route":
        row["url"] = URL + "other"
    elif change == "index":
        row["after_baseline_index"] = 0
    elif change == "viewport":
        row["viewport"] = "../private"
    with pytest.raises(ValueError):
        selected_cookie_files(data)


def test_legacy_unchanged():
    assert selected_cookie_files({}) == {}
    assert selected_files({}) == {"routes.json": None, "capture-manifest.json": None}


def test_opt_in_requires_enabled_preflight():
    config = {"source": {"url": URL}, "target": {"project_name": "demo"},
              "browser": {"cookie_consent": {"capture_evidence": True}}}
    with pytest.raises(ConfigError):
        validate_config(config)
    config["browser"]["cookie_consent"]["enabled"] = True
    validate_config(config)
