"""Synthetic fixtures for social extraction; no external network required."""
from base64 import b64encode
from hashlib import sha256
from io import BytesIO
import json

import pytest
from PIL import Image

from site_transfer.social_extraction import (
    SocialAssetStore, LoadedImages, RejectedIcon, sanitize_svg, sprite_svg,
    _decode_data, _raster,
)
from site_transfer.config import validate_config, ConfigError

SVG = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path d="M0 0L12 12Z" fill="currentColor"/></svg>'


def approval(data):
    return {"sha256": sha256(data).hexdigest(), "license": "CC0-1.0", "attribution": "Synthetic fixture"}


def candidate(kind="inline_svg", **payload):
    return {"kind": kind, "_payload": payload or {"markup": SVG.decode()}}


def data_uri(mime, data):
    return "data:" + mime + ";base64," + b64encode(data).decode()


def png_bytes():
    buf = BytesIO()
    Image.new("RGBA", (12, 12), (10, 20, 30, 128)).save(buf, format="PNG")
    return buf.getvalue()


def test_original_priority_and_dedup(tmp_path):
    store = SocialAssetStore(tmp_path, [approval(SVG)])
    asset, provenance, issues = store.resolve("instagram", [candidate()], None)
    assert asset["source"] == "original"
    assert provenance["original_sha256"] == sha256(SVG).hexdigest()
    assert provenance["visual_parity"] == "unverified"
    assert not issues
    path = tmp_path / asset["path"].removeprefix("design/reference/")
    assert sha256(path.read_bytes()).hexdigest() == asset["sha256"]
    assert store.resolve("instagram", [candidate()], None)[0] == asset
    assert len(list((tmp_path/"assets/social").iterdir())) == 1


def test_unauthorized_original_uses_registry(tmp_path):
    store = SocialAssetStore(tmp_path)
    asset, provenance, issues = store.resolve("instagram", [candidate()], None)
    assert asset["source"] == "registry_approximation"
    assert provenance["license"] == "CC-BY-4.0"
    assert issues[0]["code"] == "redistribution_not_authorized"
    assert issues[0]["original_sha256"] == sha256(SVG).hexdigest()
    assert not any("markup" in row for row in issues)


def test_conflict_and_no_candidate_stay_unresolved(tmp_path):
    store = SocialAssetStore(tmp_path, [approval(SVG)])
    assert store.resolve("instagram", [candidate()], None, conflict=True)[0]["source"] == "unresolved"
    assert store.resolve("instagram", [], None)[0]["source"] == "unresolved"
    assert not (tmp_path/"assets").exists()


def test_svg_removes_active_content():
    raw = b'<svg xmlns="http://www.w3.org/2000/svg" onclick="alert(1)"><script>alert(1)</script><path d="M0 0L1 1"/></svg>'
    clean, changes = sanitize_svg(raw)
    assert b"script" not in clean and b"onclick" not in clean
    assert "event_removed" in changes
    assert "unsafe_or_metadata_node_removed" in changes


@pytest.mark.parametrize("raw", [
    b'<!DOCTYPE svg [<!ENTITY e SYSTEM "file:///etc/passwd">]><svg xmlns="http://www.w3.org/2000/svg">&e;</svg>',
    b'<svg xmlns="http://www.w3.org/2000/svg"><image href="https://example.invalid/a.png"/></svg>',
    b'<svg xmlns="http://www.w3.org/2000/svg"><path d="M0 0" fill="url(https://example.invalid/a)"/></svg>',
    b'<svg xmlns="http://www.w3.org/2000/svg"><path d="M0 0" style="fill:red"/></svg>',
    b'<svg xmlns="http://www.w3.org/2000/svg"><use href="#a"/></svg>',
    b'<svg xmlns="http://www.w3.org/2000/svg"><text>private</text></svg>',
    b'<svg xmlns="http://www.w3.org/2000/svg"><path d="M0 0"/></svg>'.decode().encode("utf-16"),
])
def test_svg_rejects_unsupported_dependencies(raw):
    with pytest.raises(RejectedIcon):
        sanitize_svg(raw)


def test_local_sprite_and_approval(tmp_path):
    wrapper = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><use href="#icon"/></svg>'
    source = b'<svg xmlns="http://www.w3.org/2000/svg"><symbol id="icon" viewBox="0 0 24 24"><path d="M0 0L1 1"/></symbol></svg>'
    output, changes = sprite_svg(wrapper, source, "icon", local=True)
    assert b"<path" in output and b"<use" not in output
    assert "local_sprite_expanded" in changes
    store = SocialAssetStore(tmp_path, [approval(wrapper + b"\0" + source)])
    asset, provenance, _ = store.resolve("facebook", [candidate("svg_sprite", markup=wrapper.decode(), symbol=source.decode(), fragment="icon")], None)
    assert asset["source"] == "original"
    assert provenance["kind"] == "svg_sprite"


def test_sprite_rejects_geometry():
    wrapper = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 20 20"><use href="#icon" x="4"/></svg>'
    with pytest.raises(RejectedIcon):
        sprite_svg(wrapper, SVG, "icon", local=True)


@pytest.mark.parametrize("kind", ["image", "css_background", "css_mask"])
def test_data_image_and_css(kind, tmp_path):
    raw = png_bytes()
    store = SocialAssetStore(tmp_path, [approval(raw)])
    asset, provenance, _ = store.resolve("instagram", [candidate(kind, url=data_uri("image/png", raw))], None)
    assert asset["source"] == "original"
    assert provenance["kind"] == kind
    assert asset["path"].endswith(".png")


def test_raster_mime_mismatch():
    with pytest.raises(RejectedIcon):
        _raster("image/jpeg", png_bytes())
    with pytest.raises(RejectedIcon):
        _decode_data("data:text/html;base64,AAAA")


def test_loaded_response_only_no_refetch(tmp_path):
    class Page:
        def on(self, event, fn):
            self.callback = fn
    class Response:
        url = "https://example.org/icon.svg?private=secret"
        status = 200
        headers = {"content-type":"image/svg+xml", "content-length":str(len(SVG))}
        reads = 0
        def body(self):
            self.reads += 1
            return SVG
    response = Response()
    class Request:
        method = "GET"
        resource_type = "image"
        def response(self):
            return response
    page = Page()
    loaded = LoadedImages(page)
    page.callback(Request())
    store = SocialAssetStore(tmp_path, [approval(SVG)])
    row = candidate("image", url=response.url)
    result = store.resolve("instagram", [row], loaded)
    assert result[0]["source"] == "original"
    assert "secret" not in json.dumps(result)
    assert store.resolve("instagram", [row], loaded)[0] == result[0]
    assert response.reads == 1
    with pytest.raises(RejectedIcon, match="loaded_bytes_unavailable"):
        loaded.read("https://example.org/not-loaded.svg")


def test_font_gap_and_unsupported_platform(tmp_path):
    store = SocialAssetStore(tmp_path)
    asset, _, issues = store.resolve("not_supported", [{"kind":"icon_font"}], None)
    assert asset["source"] == "unresolved"
    assert issues == [{"kind":"icon_font","code":"font_extraction_unsupported"}]


def test_approval_validation():
    config = {"source":{"url":"https://example.org"}, "target":{"project_name":"fixture"},
              "assets":{"social_original_approvals":[approval(SVG)]}}
    validate_config(config)
    config["assets"]["social_original_approvals"].append(approval(SVG))
    with pytest.raises(ConfigError):
        validate_config(config)
