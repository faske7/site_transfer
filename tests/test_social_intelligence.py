import json
from dataclasses import FrozenInstanceError, replace

import pytest

from site_transfer.social_links import SocialLink, classify_social_url
from site_transfer.social_models import IconSource, SocialAsset, SocialDimensions, SocialOccurrence, SocialStatus


@pytest.mark.parametrize("url,platform,purpose", [
    ("https://www.facebook.com/sharer/sharer.php?u=https%3A%2F%2Fexample.org", "facebook", "share"),
    ("https://facebook.com/groups/example", "facebook", "channel"),
    ("https://facebook.com/profile.php?id=123", "facebook", "profile"),
    ("https://www.instagram.com/example/", "instagram", "unknown"),
    ("https://t.me/share/url?url=https://example.org", "telegram", "share"),
    ("https://t.me/example", "telegram", "unknown"),
    ("https://wa.me/123456789", "whatsapp", "messenger"),
    ("https://api.whatsapp.com/send?phone=123", "whatsapp", "messenger"),
    ("https://m.me/example", "messenger", "messenger"),
    ("https://youtube.com/@example", "youtube", "channel"),
    ("https://www.tiktok.com/@example", "tiktok", "profile"),
    ("https://linkedin.com/company/example", "linkedin", "profile"),
    ("https://linkedin.com/sharing/share-offsite?url=x", "linkedin", "share"),
    ("https://x.com/intent/tweet?text=x", "x", "share"),
    ("https://twitter.com/intent/tweet", "twitter", "share"),
    ("https://threads.com/@example", "threads", "profile"),
    ("https://pinterest.com/pin/create/button/", "pinterest", "share"),
    ("https://social-plugins.line.me/lineit/share", "line", "share"),
    ("https://viber.com/", "viber", "unknown"),
    ("https://snapchat.com/", "snapchat", "unknown"),
    ("https://reddit.com/r/example", "reddit", "channel"),
    ("https://discord.gg/example", "discord", "channel"),
    ("https://wechat.com/", "wechat", "unknown"),
    ("https://vk.com/share.php?url=x", "vk", "share"),
    ("https://ok.ru/", "ok", "unknown"),
    ("tg://msg_url?url=x", "telegram", "share"),
    ("whatsapp://send?text=x", "whatsapp", "messenger"),
    ("viber://chat?number=123", "viber", "messenger"),
    ("fb-messenger://user-thread/", "messenger", "messenger"),
    ("mailto:example@example.org?subject=private", "email", "contact"),
    ("tel:+123456789", "phone", "contact"),
])
def test_classify_social_url(url, platform, purpose):
    result = classify_social_url(url)
    assert result == SocialLink(platform, purpose)
    assert not hasattr(result, "url")
    assert not hasattr(result, "href")


@pytest.mark.parametrize("url", [None, "", "https://facebook.com.evil.example/", "https://evil.example/facebook.com", "https://facebook.com@evil.example/", "https://user:secret@facebook.com/", "https://facebook.com:8080/", "https://facebook.com:bad/", "javascript:alert(1)", "data:text/html,facebook.com", "//facebook.com/example", "https://facebook.com\\@evil.example/", "https://face\nbook.com/", "https://[invalid", "mailto:", "tel:", "x" * 8193])
def test_reject_unsupported_or_unsafe_url(url):
    assert classify_social_url(url) is None


def observation(**changes):
    return replace(SocialOccurrence("footer-1", SocialLink("instagram", "unknown"), "/", "footer", 0, "desktop"), **changes)


def test_partial_defaults_are_explicit_and_json_ready():
    record = observation()
    data = json.loads(json.dumps(record.to_dict()))
    assert data["asset"] == {"source": "unresolved", "path": None, "sha256": None}
    assert data["dimensions"] == {"width": None, "height": None}
    assert data["href"] is None and data["target_href"] is None
    assert data["status"] == "partial" and data["evidence"] == []
    assert json.dumps(record.to_dict()) == json.dumps(record.to_dict())
    with pytest.raises(FrozenInstanceError):
        record.order = 1


@pytest.mark.parametrize("path", ["/tmp/icon.svg", "../icon.svg", "design/reference/assets/social/../icon.svg", "design/reference/assets/social/a//icon.svg", "design/reference/assets/social/a\\icon.svg", "design/reference/assets/social/icon.js", "design/reference/assets/social/%2e%2e/icon.svg"])
def test_invalid_asset_paths(path):
    with pytest.raises(ValueError):
        SocialAsset(IconSource.ORIGINAL, path, "a" * 64)


@pytest.mark.parametrize("digest", [None, "short", "z" * 64, "A" * 64])
def test_invalid_hash(digest):
    with pytest.raises(ValueError):
        SocialAsset(IconSource.ORIGINAL, "design/reference/assets/social/icon.svg", digest)


@pytest.mark.parametrize("value", [-1, float("inf"), float("nan"), True, "24"])
def test_invalid_dimensions(value):
    with pytest.raises(ValueError):
        SocialDimensions(value, 24)


def test_verified_requires_exact_evidence_and_dimensions():
    path = "design/reference/assets/social/icon.svg"
    exact = SocialAsset(IconSource.ORIGINAL, path, "a" * 64)
    approximate = SocialAsset(IconSource.REGISTRY_APPROXIMATION, path, "b" * 64)
    with pytest.raises(ValueError):
        observation(status=SocialStatus.VERIFIED)
    with pytest.raises(ValueError):
        observation(asset=exact, status=SocialStatus.VERIFIED)
    with pytest.raises(ValueError):
        observation(asset=approximate, dimensions=SocialDimensions(24, 24), evidence=("e1",), status=SocialStatus.VERIFIED)
    record = observation(asset=exact, dimensions=SocialDimensions(24, 24), evidence=("e1",), status=SocialStatus.VERIFIED)
    assert json.loads(json.dumps(record.to_dict()))["asset"]["source"] == "original"
    assert record.to_dict()["status"] == "verified"


@pytest.mark.parametrize("changes", [{"order": -1}, {"order": True}, {"route": "//evil.example"}, {"route": "/?token=x"}, {"evidence": ("a", "a")}, {"rel": ["noopener"]}, {"link": SocialLink("instagram", "invented")}])
def test_invalid_observations(changes):
    with pytest.raises(ValueError):
        observation(**changes)


def test_unresolved_asset_cannot_claim_file():
    with pytest.raises(ValueError):
        SocialAsset(path="design/reference/assets/social/icon.svg")
