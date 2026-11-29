"""Packaged, offline social icon registry. Never fetches network resources.

A registry match is a candidate, not proof of reference visual parity.
Only the later reference-evidence resolver may promote it to registry_exact.
"""
from dataclasses import dataclass, field
from functools import lru_cache
from hashlib import sha256
from importlib.resources import files
from importlib.resources.abc import Traversable
import json
import re
from xml.etree import ElementTree as ET

from .social_models import IconSource

_MAX_SVG_BYTES = 64 * 1024
_MAX_REGISTRY_BYTES = 512 * 1024
_TOKEN = re.compile(r"[a-z][a-z0-9_-]*")
_HASH = re.compile(r"[0-9a-f]{64}")
_SVG_NS = "{http://www.w3.org/2000/svg}"
_VARIANTS = frozenset({"monochrome", "square", "glyph", "outline", "filled", "rounded", "legacy", "original-brand"})


@dataclass(frozen=True, slots=True)
class RegistryIcon:
    id: str
    platform: str
    variant: str
    path: str
    source: str
    source_symbol: str
    source_blob_sha: str
    version: str
    license: str
    license_file: str
    sha256: str
    width: int
    height: int
    brand: bool
    modification: str
    svg: bytes = field(repr=False)

    @property
    def evidence_source(self) -> IconSource:
        return IconSource.REGISTRY_APPROXIMATION


@dataclass(frozen=True, slots=True)
class SocialIconRegistry:
    icons: tuple[RegistryIcon, ...]
    library: str
    version: str
    license: str
    license_text: bytes = field(repr=False)
    license_sha256: str
    attribution: str
    restrictions: str

    def lookup(self, platform: str, variant: str = "monochrome") -> RegistryIcon | None:
        """Exact registry key only; no automatic visual or cross-platform substitution."""
        return next((x for x in self.icons if x.platform == platform and x.variant == variant), None)

    def variants(self, platform: str) -> tuple[str, ...]:
        return tuple(x.variant for x in self.icons if x.platform == platform)


def _read(resource: Traversable, limit: int) -> bytes:
    with resource.open("rb") as stream:
        data = stream.read(limit + 1)
    if not data or len(data) > limit:
        raise ValueError("empty or oversized registry resource")
    return data


def _verify_hash(data: bytes, expected: str):
    if not isinstance(expected, str) or not _HASH.fullmatch(expected) or sha256(data).hexdigest() != expected:
        raise ValueError("registry resource checksum mismatch")


def _verify_svg(data: bytes, width: int, height: int):
    """Strict grammar for these bundled path-only icons, not a general SVG sanitizer."""
    if b"<!" in re.sub(rb"<!--[\s\S]*?-->", b"", data) or b"<?" in data:
        raise ValueError("unexpected SVG declaration")
    try:
        root = ET.fromstring(data)
    except ET.ParseError as exc:
        raise ValueError("invalid registry SVG") from exc
    if root.tag != _SVG_NS + "svg" or root.attrib != {"viewBox": f"0 0 {width} {height}"}:
        raise ValueError("unexpected SVG root or viewBox")
    if (root.text or "").strip() or not len(root):
        raise ValueError("expected path-only SVG")
    for node in root:
        if (node.tag != _SVG_NS + "path" or len(node) or set(node.attrib) != {"d"}
                or not re.fullmatch(r"[A-Za-z0-9.,+\-\s]+", node.attrib["d"])
                or (node.text or "").strip() or (node.tail or "").strip()):
            raise ValueError("unexpected SVG element or attribute")


def _text(value) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("missing registry metadata")
    return value


def load_registry(root: Traversable) -> SocialIconRegistry:
    """Validate all packaged entries, including license and SVG digests."""
    doc = json.loads(_read(root.joinpath("registry.json"), _MAX_REGISTRY_BYTES))
    if not isinstance(doc, dict) or doc.get("schema_version") != 1:
        raise ValueError("unsupported social registry schema")
    library = _text(doc["library"])
    version = _text(doc["version"])
    if doc["license"] != "CC-BY-4.0" or doc["license_file"] != "LICENSE.txt":
        raise ValueError("unsupported registry license")
    license_text = _read(root.joinpath("LICENSE.txt"), _MAX_REGISTRY_BYTES)
    _verify_hash(license_text, doc["license_sha256"])
    if b"CC BY 4.0" not in license_text or b"trademarks" not in license_text:
        raise ValueError("missing license or trademark notice")
    items = doc["icons"]
    if not isinstance(items, list) or not items or len(items) > 1000:
        raise ValueError("invalid icon inventory")
    icons = []
    seen = set()
    for item in items:
        platform, variant = item["platform"], item["variant"]
        if not isinstance(platform, str) or not _TOKEN.fullmatch(platform) or variant not in _VARIANTS:
            raise ValueError("invalid registry key")
        key = (platform, variant)
        if key in seen or item["id"] != f"{platform}-{variant}":
            raise ValueError("duplicate or invalid registry ID")
        seen.add(key)
        if item["path"] != f"{platform}/{variant}.svg":
            raise ValueError("unexpected registry path")
        if item["version"] != version or item["license"] != doc["license"] or item["license_file"] != doc["license_file"]:
            raise ValueError("inconsistent registry metadata")
        width, height = item["width"], item["height"]
        if any(type(v) is not int or not 0 < v <= 8192 for v in (width, height)) or type(item["brand"]) is not bool:
            raise ValueError("invalid icon metadata")
        if not re.fullmatch(r"[0-9a-f]{40}", item["source_blob_sha"]):
            raise ValueError("invalid source blob SHA")
        for name in ("source", "source_symbol", "modification"):
            _text(item[name])
        svg = _read(root.joinpath(platform, variant + ".svg"), _MAX_SVG_BYTES)
        _verify_hash(svg, item["sha256"])
        _verify_svg(svg, width, height)
        icons.append(RegistryIcon(**item, svg=svg))
    return SocialIconRegistry(
        icons=tuple(sorted(icons, key=lambda x: x.id)), library=library, version=version,
        license=doc["license"], license_text=license_text, license_sha256=doc["license_sha256"],
        attribution=_text(doc["attribution"]), restrictions=_text(doc["restrictions"]),
    )


@lru_cache(maxsize=1)
def get_registry() -> SocialIconRegistry:
    """Process-local immutable cache, including for zipped package resources."""
    return load_registry(files("site_transfer").joinpath("resources", "social_icons"))
