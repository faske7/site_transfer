"""Conservative social-link classification; no network or URL retention.

Classification is evidence about the URL shape, not verification that a
destination exists or is authorized. Unknown paths stay unknown.
"""
from dataclasses import dataclass
from urllib.parse import urlsplit
import re


@dataclass(frozen=True, slots=True)
class SocialLink:
    platform: str
    purpose: str


_HOSTS = {
    "facebook.com": "facebook", "fb.com": "facebook",
    "instagram.com": "instagram", "telegram.me": "telegram", "t.me": "telegram",
    "whatsapp.com": "whatsapp", "wa.me": "whatsapp",
    "messenger.com": "messenger", "m.me": "messenger",
    "youtube.com": "youtube", "youtu.be": "youtube",
    "tiktok.com": "tiktok", "linkedin.com": "linkedin",
    "x.com": "x", "twitter.com": "twitter",
    "threads.net": "threads", "threads.com": "threads",
    "pinterest.com": "pinterest", "pin.it": "pinterest",
    "line.me": "line", "lin.ee": "line", "viber.com": "viber",
    "snapchat.com": "snapchat", "reddit.com": "reddit",
    "discord.com": "discord", "discord.gg": "discord",
    "wechat.com": "wechat", "weixin.qq.com": "wechat",
    "vk.com": "vk", "ok.ru": "ok",
}
_SUBDOMAINS = {
    "m.facebook.com": "facebook", "web.facebook.com": "facebook",
    "api.whatsapp.com": "whatsapp", "web.whatsapp.com": "whatsapp",
    "mobile.twitter.com": "twitter", "lnkd.in": "linkedin",
    "liff.line.me": "line", "social-plugins.line.me": "line",
}
_DEEP = {
    "tg": "telegram", "whatsapp": "whatsapp", "viber": "viber",
    "line": "line", "fb-messenger": "messenger", "weixin": "wechat",
    "skype": "skype",
}


def _purpose(platform, host, path):
    # Case-fold only for matching reserved route words; never persist the URL.
    p = path.lower().rstrip("/")
    parts = [part for part in p.split("/") if part]
    first = parts[0] if parts else ""
    if platform == "facebook":
        if p in {"/sharer", "/sharer/sharer.php", "/share.php", "/dialog/share"}:
            return "share"
        if first == "groups" and len(parts) > 1:
            return "channel"
        if first in {"people", "pages"} and len(parts) > 1 or p == "/profile.php":
            return "profile"
    if platform == "telegram":
        if p in {"/share/url", "/share"}:
            return "share"
        # Public usernames may denote people, bots, groups or channels.
        return "unknown"
    if platform == "whatsapp":
        if p == "/send" or (host == "wa.me" and first.isascii() and first.isdigit()):
            return "messenger"
        if first == "channel" and len(parts) > 1:
            return "channel"
    if platform == "messenger" and (host == "m.me" and bool(first) or first == "t"):
        return "messenger"
    if platform in {"x", "twitter"}:
        if p in {"/intent/tweet", "/share", "/intent/post"}:
            return "share"
        if p == "/messages/compose":
            return "messenger"
    if platform == "linkedin":
        if p in {"/sharing/share-offsite", "/sharearticle"}:
            return "share"
        if first in {"in", "company", "school"} and len(parts) > 1:
            return "profile"
    if platform == "youtube":
        if first in {"channel", "c", "user"} and len(parts) > 1 or first.startswith("@") and len(first) > 1:
            return "channel"
    if platform in {"threads", "tiktok"} and len(parts) == 1 and first.startswith("@") and len(first) > 1:
        return "profile"
    if platform == "pinterest" and p == "/pin/create/button":
        return "share"
    if platform == "reddit":
        if p == "/submit":
            return "share"
        if first == "r" and len(parts) > 1:
            return "channel"
        if first in {"u", "user"} and len(parts) > 1:
            return "profile"
    if platform == "discord" and (first == "invite" and len(parts) > 1 or host == "discord.gg" and bool(first)):
        return "channel"
    if platform == "vk" and p == "/share.php":
        return "share"
    if platform == "line" and host == "social-plugins.line.me" and p == "/lineit/share":
        return "share"
    return "unknown"


def classify_social_url(value: str) -> SocialLink | None:
    """Recognize known platforms without exposing credentials or URL parameters."""
    if not isinstance(value, str) or not value or len(value) > 8192:
        return None
    if any(ord(c) < 32 or ord(c) == 127 for c in value) or "\\" in value:
        return None
    try:
        parts = urlsplit(value)
        scheme = parts.scheme.lower()
        if parts.username is not None or parts.password is not None:
            return None
        if scheme in {"mailto", "tel"}:
            if parts.netloc or not parts.path:
                return None
            return SocialLink("email" if scheme == "mailto" else "phone", "contact")
        if scheme in _DEEP:
            # Do not assume unknown app actions are messaging actions.
            action = (parts.hostname or parts.path).strip("/").lower()
            purpose = "unknown"
            if scheme == "tg" and action == "msg_url":
                purpose = "share"
            elif (scheme, action) in {
                ("whatsapp", "send"), ("viber", "chat"),
                ("fb-messenger", "user-thread"), ("line", "msg"),
            }:
                purpose = "messenger"
            return SocialLink(_DEEP[scheme], purpose)
        if scheme not in {"http", "https"} or not parts.hostname:
            return None
        if parts.port not in (None, 80 if scheme == "http" else 443):
            return None
        host = parts.hostname.lower()
        normalized = host.removeprefix("www.")
        platform = _HOSTS.get(normalized) or _SUBDOMAINS.get(host)
        if not platform:
            return None
        return SocialLink(platform, _purpose(platform, host, parts.path))
    except ValueError:
        return None


# Explicit public-looking profile paths only. A recognized host is not
# sufficient: invite, login, redirect and private-contact URLs are withheld.
_PUBLIC_PATTERNS = {
    "facebook": (r"/[A-Za-z0-9][A-Za-z0-9.]{0,79}/?", r"/(?:pages|people)/[A-Za-z0-9._-]{1,80}(?:/[0-9]{1,24})?/?"),
    "instagram": (r"/[A-Za-z0-9._]{1,30}/?",),
    "x": (r"/[A-Za-z0-9_]{1,15}/?",),
    "twitter": (r"/[A-Za-z0-9_]{1,15}/?",),
    "linkedin": (r"/(?:company|in|school)/[A-Za-z0-9._-]{1,100}/?",),
    "youtube": (r"/(?:channel|c|user)/[A-Za-z0-9._-]{1,100}/?", r"/@[A-Za-z0-9._-]{1,100}/?"),
    "tiktok": (r"/@[A-Za-z0-9._-]{1,40}/?",),
    "threads": (r"/@[A-Za-z0-9._-]{1,40}/?",),
    "pinterest": (r"/[A-Za-z0-9_]{1,50}/?",),
    "reddit": (r"/(?:r|u|user)/[A-Za-z0-9_-]{1,50}/?",),
    "vk": (r"/[A-Za-z0-9._-]{1,80}/?",),
    "ok": (r"/(?:group|profile)/[0-9]{1,24}/?",),
}
_RESERVED = frozenset("accounts account login logout signup register settings explore search home share sharer intent messages inbox direct stories reels reel p pin pins watch shorts live redirect oauth authorize auth privacy terms help support about contact admin api embed download invite join joinchat connect i me app apps developer developers business marketplace groups notifications discover challenge checkpoint reset password security sessions token".split())


def public_social_href(value, *, attribute="href"):
    """Return an unchanged observed public-looking HTTPS profile URL, or a gap.

    This does not verify the destination or its owner. Query strings, fragments,
    contact/deep links and ambiguous routes are deliberately not exported.
    Never strip a query and present the result as the original destination.
    """
    link = classify_social_url(value)
    if not link:
        return None, "destination_unavailable"
    if attribute != "href":
        return None, "dynamic_destination_unverified"
    parsed = urlsplit(value)
    if parsed.scheme != "https" or parsed.query or parsed.fragment or "?" in value or "#" in value:
        return None, "destination_requires_review"
    if link.purpose in {"share", "messenger", "contact"}:
        return None, "destination_requires_review"
    patterns = _PUBLIC_PATTERNS.get(link.platform, ())
    if not any(re.fullmatch(pattern, parsed.path) for pattern in patterns):
        return None, "destination_requires_review"
    if any(segment.lower() in _RESERVED for segment in parsed.path.strip("/").split("/")):
        return None, "destination_requires_review"
    return value, "observed_public_candidate"
