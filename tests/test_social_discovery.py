"""Social discovery fixtures: no external network, no social actions."""
import json
from hashlib import sha256
from contextlib import nullcontext

import pytest

from site_transfer.social_discovery import discover_social, sample_social, combine_social
from site_transfer.pipeline import CaptureCancelled


class StubPage:
    def __init__(self, items=(), truncated=False):
        self.items = list(items)
        self.truncated = truncated

    def evaluate(self, script, options):
        return {"items": self.items, "scanned": 3, "truncated": self.truncated}


def raw(**changes):
    return dict(locator="1/2/1", group="1/2", component="footer",
                href="https://instagram.com/example?token=SECRET", href_attribute="href",
                hints=["instagram"], target="_blank", rel=["noopener", "PRIVATE"],
                has_inline_handler=False, visible=True, icons=[], dom_index=3) | changes


def test_serialization_privacy_and_stable_identity():
    page = StubPage([raw(), raw(locator="1/2/2", href="mailto:private@example.org")])
    first = discover_social(page, "https://example.org/?secret=PRIVATE", "desktop",
                            screenshot="screenshots/desktop/a.png", screenshot_sha256="a"*64)
    assert first == discover_social(page, "https://example.org/", "desktop",
                                    screenshot="screenshots/desktop/a.png", screenshot_sha256="a"*64)
    assert [r["order"] for r in first["items"]] == [0, 1]
    assert first["items"][1]["platform"] == "email"
    assert first["items"][1]["hint_conflict"]
    assert first["items"][0]["rel"] == ["noopener"]
    assert all(r["href"] is None and r["target_href"] is None for r in first["items"])
    assert not any(s in json.dumps(first) for s in ["SECRET", "PRIVATE", "private@example.org"])
    mobile = discover_social(page, "https://example.org/", "mobile")
    assert mobile["items"][0]["id"] != first["items"][0]["id"]


def test_hints_and_truncation():
    page = StubPage([raw(href=None, hints=["line"]), raw(href=None, hints=["x", "twitter"])], True)
    report = discover_social(page, "https://example.org/", "desktop")
    assert report["status"] == "partial"
    assert len(report["items"]) == 1
    assert report["items"][0]["detection_basis"] == "dom_hint"
    assert report["items"][0]["purpose"] == "unknown"


def test_failure_and_cancellation():
    class Broken:
        def evaluate(self, *args):
            raise RuntimeError("SECRET")
    report = sample_social(Broken(), "https://example.org/", "desktop")
    assert report["status"] == "unavailable" and "SECRET" not in str(report)
    assert report["sample_kind"] == "baseline" and report["state_id"] is None
    assert report["screenshot"] is None and report["screenshot_sha256"] is None
    with pytest.raises(CaptureCancelled):
        sample_social(Broken(), "https://example.org/", "desktop", cancelled=lambda: True)
    assert combine_social([report])["count"] == 0


@pytest.fixture
def browser():
    pw = pytest.importorskip("playwright.sync_api")
    with pw.sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch(headless=True)
        except pw.Error as exc:
            if "Executable doesn't exist" in str(exc):
                pytest.skip("Chromium not installed")
            raise
        try:
            yield browser
        finally:
            browser.close()


HTML = """<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1">
<style>
body{background:#ace;color:#123;font:18px sans-serif;margin:20px}
a,button{display:inline-block;width:50px;height:40px}
svg,img,i{width:24px;height:24px;display:inline-block}
.mask{mask-image:url("data:image/svg+xml,%3Csvg%20xmlns='http://www.w3.org/2000/svg'/%3E")}
.bg{background-image:url("data:image/svg+xml,%3Csvg%20xmlns='http://www.w3.org/2000/svg'/%3E")}
.fa::before{font-family:'Font Awesome';content:'x'}
@media(max-width:600px){.desktop-only{display:none}}
</style>
<h1>Fixture for social discovery</h1>
<svg style="display:none"><symbol id="facebook-f" viewBox="0 0 24 24"><path d="M1 1H8V8Z"/></symbol></svg>
<footer><div class="social-links">
<a href="https://facebook.com/pages/example" target="_blank" rel="noopener"><svg viewBox="0 0 24 24"><use href="#facebook-f"/></svg></a>
<a href="https://instagram.com/example" class="desktop-only"><svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="8"/></svg></a>
<a href="https://wa.me/123"><i class="mask"></i></a>
<a href="https://youtube.com/@example"><i class="bg"></i></a>
<a href="https://t.me/example"><i class="fa"></i></a>
</div></footer>
<button id="menu" onclick="document.getElementById('panel').hidden=false">Menu</button>
<nav class="mobile-menu" id="panel" hidden><a href="https://linkedin.com/company/example">LI</a></nav>
<button aria-label="Share on Pinterest" onclick="window.sent=true">P</button>
<a href="https://facebook.com.evil.invalid">not social</a>
"""


def test_real_dom_mechanisms_and_responsive(browser):
    page = browser.new_page(viewport={"width": 1000, "height": 700})
    try:
        page.set_content(HTML)
        desktop = discover_social(page, "https://example.org/", "desktop")
        by_platform = {r["platform"]: r for r in desktop["items"]}
        footer = [r for r in desktop["items"] if r["component"] == "footer"]
        assert [r["platform"] for r in footer] == ["facebook", "instagram", "whatsapp", "youtube", "telegram"]
        assert [r["order"] for r in footer] == list(range(5))
        def kinds(p):
            return {c["kind"] for c in by_platform[p]["icon_candidates"]}
        assert {"svg_sprite", "svg_use_local"} <= kinds("facebook")
        assert "inline_svg" in kinds("instagram")
        assert "css_mask" in kinds("whatsapp")
        assert "css_background" in kinds("youtube")
        assert {"icon_font", "pseudo_content"} <= kinds("telegram")
        assert by_platform["pinterest"]["detection_basis"] == "dom_hint"
        assert by_platform["pinterest"]["has_inline_handler"]
        assert not page.evaluate("Boolean(window.sent)")
        page.set_viewport_size({"width":390, "height":844})
        mobile = discover_social(page, "https://example.org/", "mobile")
        assert not next(r for r in mobile["items"] if r["platform"] == "instagram")["visible"]
        assert not next(r for r in mobile["items"] if r["platform"] == "linkedin")["visible"]
        page.locator("#menu").click()
        state = discover_social(page, "https://example.org/", "mobile", sample_kind="interaction", state_id="menu")
        assert next(r for r in state["items"] if r["platform"] == "linkedin")["visible"]
    finally:
        page.close()


def test_capture_pipeline_social_manifest(browser, tmp_path, monkeypatch):
    from site_transfer import capture, interaction_capture
    from site_transfer.browser import context_for, origin
    def fixture_context(browser, viewport, expected, network_gate=None, device_options=None):
        ctx = context_for(browser, viewport, expected, network_gate, device_options)
        def route(r):
            if r.request.url == "https://example.com/" and not (network_gate and network_gate.get("closed")):
                r.fulfill(status=200, content_type="text/html", body=HTML)
            else:
                r.abort()
        ctx.route("**/*", route)
        return ctx
    monkeypatch.setattr(capture, "chromium", lambda: nullcontext(browser))
    monkeypatch.setattr(capture, "public_url", origin)
    monkeypatch.setattr(capture, "context_for", fixture_context)
    monkeypatch.setattr(interaction_capture, "context_for", fixture_context)
    cfg = {"source":{"url":"https://example.com","pages":["/"]}, "target":{"project_name":"fixture"},
           "discovery":{"enabled":False,"max_pages":1},
           "measurements":{"enabled":False},
           "interactions":{"enabled":True,"scenarios":[{"id":"menu","route":"/","action":"click","selector":"#menu","expect_visible":"#panel","viewports":["mobile"]}]}}
    root = tmp_path / "run"
    manifest = capture.capture_site(cfg, root)
    path = root / manifest["social_discovery_manifest"]
    assert sha256(path.read_bytes()).hexdigest() == manifest["social_discovery_sha256"]
    report = json.loads(path.read_text())
    assert {r["sample_kind"] for r in report["samples"]} == {"baseline","interaction"}
    assert all(r["screenshot_sha256"] == sha256((root/r["screenshot"]).read_bytes()).hexdigest() for r in report["samples"])
    assert manifest["social_discovery_count"] == report["count"]
    assert all("social_discovery" not in s for s in manifest["interaction_states"])
