"""Conservative social-link classification; no network or URL retention.

Classification is evidence about the URL shape, not verification that a
destination exists or is authorized. Unknown paths stay unknown.
"""
from dataclasses import dataclass
from urllib.parse import urlsplit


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
