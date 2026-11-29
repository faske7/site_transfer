"""Offline social handoff contracts. No extraction, networking or URL export."""
from dataclasses import asdict, dataclass, field
from enum import StrEnum
from math import isfinite
from pathlib import PurePosixPath
import re

from .social_links import SocialLink


class SocialPurpose(StrEnum):
    PROFILE = "profile"
    MESSENGER = "messenger"
    SHARE = "share"
    CONTACT = "contact"
    CHANNEL = "channel"
    UNKNOWN = "unknown"


class IconSource(StrEnum):
    ORIGINAL = "original"
    REGISTRY_EXACT = "registry_exact"
    REGISTRY_APPROXIMATION = "registry_approximation"
    UNRESOLVED = "unresolved"


class SocialStatus(StrEnum):
    VERIFIED = "verified"
    PARTIAL = "partial"
    UNRESOLVED = "unresolved"


@dataclass(frozen=True, slots=True)
class SocialAsset:
    source: IconSource = IconSource.UNRESOLVED
    path: str | None = None
    sha256: str | None = None

    def __post_init__(self):
        if not isinstance(self.source, IconSource):
            raise ValueError("invalid asset source")
        if self.source == IconSource.UNRESOLVED:
            if self.path is not None or self.sha256 is not None:
                raise ValueError("unresolved asset cannot claim a file or hash")
            return
        if not isinstance(self.path, str) or not re.fullmatch(
            r"design/reference/assets/social/[A-Za-z0-9_./-]+", self.path
        ):
            raise ValueError("expected a kit-relative social asset path")
        parts = self.path.split("/")
        if any(part in {"", ".", ".."} for part in parts):
            raise ValueError("unsafe asset path")
        if PurePosixPath(self.path).suffix.lower() not in {".svg", ".png", ".webp", ".jpg", ".jpeg", ".woff", ".woff2", ".ttf", ".otf"}:
            raise ValueError("unsupported asset extension")
        if not isinstance(self.sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", self.sha256):
            raise ValueError("expected a SHA-256 digest")


@dataclass(frozen=True, slots=True)
class SocialDimensions:
    width: float | None = None
    height: float | None = None

    def __post_init__(self):
        for value in (self.width, self.height):
            if value is not None and (type(value) not in (int, float) or not isfinite(value) or value < 0):
                raise ValueError("dimensions must be finite nonnegative CSS pixels or None")


@dataclass(frozen=True, slots=True)
class SocialOccurrence:
    id: str
    link: SocialLink
    route: str
    component: str
    order: int
    viewport: str
    asset: SocialAsset = field(default_factory=SocialAsset)
    dimensions: SocialDimensions = field(default_factory=SocialDimensions)
    target: str | None = None
    rel: tuple[str, ...] = ()
    evidence: tuple[str, ...] = ()
    status: SocialStatus = SocialStatus.PARTIAL

    def __post_init__(self):
        if not isinstance(self.link, SocialLink) or not re.fullmatch(r"[a-z][a-z0-9_-]*", self.link.platform):
            raise ValueError("invalid platform")
        SocialPurpose(self.link.purpose)
        if not isinstance(self.status, SocialStatus):
            raise ValueError("invalid status")
        if not isinstance(self.asset, SocialAsset) or not isinstance(self.dimensions, SocialDimensions):
            raise ValueError("invalid asset or dimensions")
        if not self.id or not self.component or not self.viewport:
            raise ValueError("id, component and viewport are required")
        if not self.route.startswith("/") or self.route.startswith("//") or any(c in self.route for c in "?#\\") or any(c.isspace() for c in self.route):
            raise ValueError("route must be a local path without query or fragment")
        if type(self.order) is not int or self.order < 0:
            raise ValueError("order must be a nonnegative integer")
        for values in (self.rel, self.evidence):
            if not isinstance(values, tuple) or any(not isinstance(v, str) or not v for v in values):
                raise ValueError("rel and evidence must be tuples of nonempty strings")
        if len(set(self.evidence)) != len(self.evidence):
            raise ValueError("duplicate evidence references")
        if self.status == SocialStatus.VERIFIED and (
            self.asset.source not in {IconSource.ORIGINAL, IconSource.REGISTRY_EXACT}
            or not self.evidence or self.dimensions.width is None or self.dimensions.height is None
        ):
            raise ValueError("verified requires exact asset, dimensions and evidence")

    def to_dict(self):
        """JSON-ready observation; URL export is deliberately deferred to PR-19.6."""
        return {
            "id": self.id, "platform": self.link.platform, "purpose": self.link.purpose,
            "route": self.route, "component": self.component, "order": self.order,
            "viewport": self.viewport, "href": None, "target_href": None,
            "target": self.target, "rel": list(self.rel),
            "asset": asdict(self.asset), "dimensions": asdict(self.dimensions),
            "evidence": list(self.evidence), "status": self.status.value,
        }
