"""Bounded original-icon resolution from existing DOM and loaded responses.

No fetch, navigation, browser session or URL persistence. Original bytes
require an explicit per-digest redistribution grant in project configuration.
This is not a general-purpose SVG renderer or license verification service.
"""
from dataclasses import asdict
from base64 import b64decode
from binascii import Error as Base64Error
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from urllib.parse import unquote_to_bytes, urlsplit, urldefrag
from xml.etree import ElementTree as ET
import os
import re
import tempfile

from PIL import Image

from .browser import origin
from .social_models import IconSource, SocialAsset
from .social_registry import get_registry

MAX_BYTES = 256 * 1024
MAX_FILES = 512
MAX_RUN_BYTES = 16 * 1024 * 1024
MAX_RESPONSE_ENTRIES = 256
MAX_RESPONSE_READS = 32
MAX_SAMPLE_ORIGINALS = 24
MAX_PIXELS = 1024 * 1024
NS = "{http://www.w3.org/2000/svg}"
XLINK = "{http://www.w3.org/1999/xlink}href"
ET.register_namespace("", NS[1:-1])
MIMES = {"image/svg+xml", "image/png", "image/jpeg", "image/webp"}
TAGS = {"svg", "g", "path", "circle", "ellipse", "rect", "line", "polygon", "polyline"}
GEOMETRY = {"viewBox", "width", "height", "x", "y", "x1", "x2", "y1", "y2",
            "cx", "cy", "r", "rx", "ry", "d", "points", "transform",
            "stroke-width", "stroke-miterlimit", "stroke-dasharray", "stroke-dashoffset",
            "opacity", "fill-opacity", "stroke-opacity"}
PAINT = {"fill", "stroke", "color"}
ENUMS = {"fill-rule": {"nonzero", "evenodd"}, "clip-rule": {"nonzero", "evenodd"},
         "stroke-linecap": {"butt", "round", "square"}, "stroke-linejoin": {"miter", "round", "bevel"},
         "vector-effect": {"non-scaling-stroke", "none"},
         "preserveAspectRatio": {"none", "xMidYMid", "xMidYMid meet", "xMidYMid slice",
                                 "xMinYMin meet", "xMaxYMax meet"}}
PAINT_RE = re.compile(r"(?:#[0-9a-fA-F]{3,8}|[a-zA-Z]{1,24}|(?:rgb|rgba|hsl|hsla)\([0-9.,%+\-\s]+\))")
GEOM_RE = re.compile(r"[A-Za-z0-9.,%+\-\s()]+")
PRIORITY = {"inline_svg": 0, "svg_sprite": 1, "image": 2, "css_background": 3, "css_mask": 4}


class RejectedIcon(ValueError):
    """Machine-readable, non-sensitive extraction limitation."""


def _parse_svg(raw):
    if not raw or len(raw) > MAX_BYTES:
        raise RejectedIcon("asset_size")
    try:
        # Decode strictly before inspecting markup, blocking UTF-16 declaration bypass.
        text = raw.decode("utf-8-sig")
    except UnicodeError as exc:
        raise RejectedIcon("svg_encoding") from exc
    if re.search(r"<!\s*(?:DOCTYPE|ENTITY)", text, re.I) or re.search(r"<\?(?!xml\s)", text, re.I):
        raise RejectedIcon("svg_declaration")
    try:
        return ET.fromstring(text)
    except ET.ParseError as exc:
        raise RejectedIcon("invalid_svg") from exc


def _clean_tree(root):
    """Allow only self-contained geometric SVG. Reject unsupported dependencies.

    Active nodes and event attributes are removed, not executed. Other unknown
    semantics are rejected instead of silently changing the geometry.
    """
    changes = []
    stack = [(root, 0)]
    count = 0
    while stack:
        node, depth = stack.pop()
        count += 1
        if count > 512 or depth > 24:
            raise RejectedIcon("svg_complexity")
        if node.tag not in {NS + name for name in TAGS}:
            raise RejectedIcon("svg_unsupported_element")
        if (node.text or "").strip() or (node.tail or "").strip():
            raise RejectedIcon("svg_text_dependency")
        for key, value in list(node.attrib.items()):
            if key.lower().startswith("on"):
                del node.attrib[key]
                changes.append("event_removed")
                continue
            if key in {"id", "class", "role", "focusable", "aria-hidden", "aria-label", "data-icon"}:
                del node.attrib[key]
                changes.append("context_attribute_removed")
                continue
            if len(value) > 32768:
                raise RejectedIcon("svg_attribute_size")
            if key in PAINT:
                if not PAINT_RE.fullmatch(value):
                    raise RejectedIcon("svg_external_or_complex_paint")
            elif key in GEOMETRY:
                if not GEOM_RE.fullmatch(value):
                    raise RejectedIcon("svg_geometry")
            elif key in ENUMS:
                if value not in ENUMS[key]:
                    raise RejectedIcon("svg_attribute_value")
            else:
                raise RejectedIcon("svg_unsupported_attribute")
        for child in list(node):
            if child.tag in {NS + "script", NS + "foreignObject", NS + "title", NS + "desc", NS + "metadata"}:
                node.remove(child)
                changes.append("unsafe_or_metadata_node_removed")
            else:
                stack.append((child, depth+1))
    if root.tag != NS + "svg" or not any(n.tag in {NS + t for t in TAGS - {"svg", "g"}} for n in root.iter()):
        raise RejectedIcon("svg_empty")
    return ET.tostring(root, encoding="utf-8"), sorted(set(changes + ["xml_reserialized"]))


def sanitize_svg(raw):
    return _clean_tree(_parse_svg(raw))


def sprite_svg(wrapper, source, fragment, *, local):
    """Extract a simple single-symbol sprite; reject ambiguous use geometry."""
    root = _parse_svg(wrapper)
    if root.tag != NS+"svg" or len(root) != 1 or root[0].tag != NS+"use":
        raise RejectedIcon("sprite_complex_wrapper")
    use = root[0]
    if set(use.attrib) - {"href", XLINK} or len(use):
        raise RejectedIcon("sprite_use_geometry")
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.:-]{0,127}", fragment or ""):
        raise RejectedIcon("sprite_fragment")
    doc = _parse_svg(source)
    symbols = [n for n in doc.iter(NS+"symbol") if n.get("id") == fragment]
    if len(symbols) != 1:
        raise RejectedIcon("sprite_symbol_missing")
    symbol = symbols[0]
    if set(symbol.attrib) - {"id", "viewBox", "preserveAspectRatio"}:
        raise RejectedIcon("sprite_symbol_attributes")
    if not symbol.get("viewBox") or (root.get("viewBox") and root.get("viewBox") != symbol.get("viewBox")):
        raise RejectedIcon("sprite_viewbox_mismatch")
    root.remove(use)
    root.set("viewBox", symbol.get("viewBox"))
    if symbol.get("preserveAspectRatio"):
        if root.get("preserveAspectRatio") not in (None, symbol.get("preserveAspectRatio")):
            raise RejectedIcon("sprite_aspect_ratio")
        root.set("preserveAspectRatio", symbol.get("preserveAspectRatio"))
    for child in symbol:
        root.append(child)
    output, changes = _clean_tree(root)
    return output, sorted(set(changes + ["local_sprite_expanded" if local else "external_sprite_expanded"]))


def _decode_data(value):
    if not isinstance(value, str) or len(value) > MAX_BYTES * 4:
        raise RejectedIcon("asset_size")
    header, sep, data = value.partition(",")
    if not sep or not header.startswith("data:"):
        raise RejectedIcon("data_uri")
    parts = header[5:].lower().split(";")
    mime = parts[0]
    if mime not in MIMES or any(p not in {"base64", "charset=utf-8"} for p in parts[1:]):
        raise RejectedIcon("unsupported_mime")
    try:
        raw = b64decode(unquote_to_bytes(data), validate=True) if "base64" in parts else unquote_to_bytes(data)
    except (ValueError, Base64Error) as exc:
        raise RejectedIcon("data_uri") from exc
    if not raw or len(raw) > MAX_BYTES:
        raise RejectedIcon("asset_size")
    return mime, raw


class LoadedImages:
    """Remember references to bounded, already-completed browser responses.

    Only identity-encoded responses with a declared small Content-Length are
    read. No request is issued and the existing browser guard remains intact.
    """
    def __init__(self, page):
        self.responses = {}
        self.cache = {}
        self.reads = 0
        page.on("requestfinished", self._finished)

    def _finished(self, request):
        try:
            if len(self.responses) >= MAX_RESPONSE_ENTRIES or request.method != "GET":
                return
            if request.resource_type not in {"image", "other"}:
                return
            response = request.response()
            if response is None or response.status != 200:
                return
            origin(response.url)
            headers = response.headers
            mime = headers.get("content-type", "").split(";")[0].strip().lower()
            length = int(headers.get("content-length", "0"))
            if mime in MIMES and 0 < length <= MAX_BYTES and headers.get("content-encoding", "identity").lower() == "identity":
                self.responses[urldefrag(response.url)[0]] = (response, mime, length)
        except Exception:
            pass

    def read(self, url):
        if url.startswith("data:"):
            return _decode_data(url)
        try:
            origin(url)
        except ValueError as exc:
            raise RejectedIcon("unsupported_asset_url") from exc
        key = urldefrag(url)[0]
        if key in self.cache:
            return self.cache[key]
        if self.reads >= MAX_RESPONSE_READS:
            raise RejectedIcon("response_read_budget")
        if key not in self.responses:
            raise RejectedIcon("loaded_bytes_unavailable")
        response, mime, length = self.responses[key]
        self.reads += 1
        try:
            raw = response.body()
        except Exception as exc:
            raise RejectedIcon("loaded_bytes_unavailable") from exc
        if len(raw) != length or len(raw) > MAX_BYTES:
            raise RejectedIcon("asset_size")
        self.cache[key] = (mime, raw)
        return mime, raw


def _raster(mime, raw):
    expected = {"image/png": "PNG", "image/jpeg": "JPEG", "image/webp": "WEBP"}[mime]
    try:
        with Image.open(BytesIO(raw)) as image:
            if image.format != expected or image.width*image.height > MAX_PIXELS or getattr(image, "n_frames", 1) != 1:
                raise RejectedIcon("raster_format_or_size")
            # Strip metadata, embedded profiles and trailing payloads.
            # Color profile/orientation can affect appearance: reject rather than silently alter.
            if image.info.get("icc_profile") or image.info.get("exif"):
                raise RejectedIcon("raster_color_or_orientation_dependency")
            image.verify()
        with Image.open(BytesIO(raw)) as image:
            converted = image.convert("RGBA")
            clean = Image.new("RGBA", converted.size)
            clean.paste(converted)
            output = BytesIO()
            clean.save(output, format="PNG")
            data = output.getvalue()
    except RejectedIcon:
        raise
    except Exception as exc:
        raise RejectedIcon("invalid_raster") from exc
    if len(data) > MAX_BYTES:
        raise RejectedIcon("asset_size")
    return data, ["raster_reencoded_metadata_removed"]


class SocialAssetStore:
    """Run-local content-addressed asset store; only approved originals or registry bytes."""
    def __init__(self, root, approvals=()):
        self.root = Path(root)
        self.approvals = {entry["sha256"]: dict(entry) for entry in approvals}
        self.saved = {}
        self.total = 0

    def save(self, data, extension, source):
        digest = sha256(data).hexdigest()
        filename = digest + "." + extension
        if extension not in {"svg", "png"} or not data or len(data) > MAX_BYTES:
            raise RejectedIcon("asset_size_or_type")
        relative = "assets/social/" + filename
        directory = self.root / "assets" / "social"
        if filename not in self.saved:
            if len(self.saved) >= MAX_FILES or self.total + len(data) > MAX_RUN_BYTES:
                raise RejectedIcon("run_asset_budget")
            if (self.root/"assets").is_symlink() or directory.is_symlink():
                raise RejectedIcon("asset_path")
            directory.mkdir(parents=True, exist_ok=True)
            target = directory / filename
            if target.is_symlink():
                raise RejectedIcon("asset_path")
            if target.exists():
                if target.stat().st_size != len(data) or target.read_bytes() != data:
                    raise RejectedIcon("asset_integrity")
            else:
                with tempfile.NamedTemporaryFile(dir=directory, delete=False) as temp:
                    temp.write(data)
                    tmp = Path(temp.name)
                try:
                    os.replace(tmp, target)
                finally:
                    tmp.unlink(missing_ok=True)
            self.saved[filename] = len(data)
            self.total += len(data)
        return asdict(SocialAsset(source, "design/reference/" + relative, digest))

    def _original(self, item, loaded):
        kind = item["kind"]
        payload = item.get("_payload")
        if not payload:
            raise RejectedIcon("original_payload_unavailable")
        if kind == "inline_svg":
            mime, raw = "image/svg+xml", payload["markup"].encode()
            transform = lambda: (*sanitize_svg(raw), "svg")
        elif kind == "svg_sprite":
            wrapper = payload["markup"].encode()
            fragment = payload.get("fragment")
            if payload.get("symbol"):
                raw = payload["symbol"].encode()
                # Both wrapper and symbol define the actual geometry.
                grant_bytes = wrapper + b"\0" + raw
                mime = "image/svg+xml"
                transform = lambda: (*sprite_svg(wrapper, raw, fragment, local=True), "svg")
            else:
                if not loaded or not payload.get("url"):
                    raise RejectedIcon("loaded_bytes_unavailable")
                mime, raw = loaded.read(payload["url"])
                if mime != "image/svg+xml":
                    raise RejectedIcon("unsupported_mime")
                grant_bytes = wrapper + b"\0" + raw
                transform = lambda: (*sprite_svg(wrapper, raw, fragment, local=False), "svg")
        else:
            url = payload.get("url")
            if not url:
                raise RejectedIcon("original_payload_unavailable")
            mime, raw = loaded.read(url) if loaded else _decode_data(url)
            transform = (lambda: (*sanitize_svg(raw), "svg")) if mime == "image/svg+xml" else (lambda: (*_raster(mime, raw), "png"))
        if len(raw) > MAX_BYTES:
            raise RejectedIcon("asset_size")
        digest = sha256(grant_bytes if kind == "svg_sprite" else raw).hexdigest()
        approval = self.approvals.get(digest)
        if not approval:
            return None, {"kind":kind,"original_sha256":digest,"code":"redistribution_not_authorized"}
        data, changes, extension = transform()
        asset = self.save(data, extension, IconSource.ORIGINAL)
        return (asset, {"kind":kind,"original_sha256":digest,"license":approval["license"],
                         "attribution":approval["attribution"],"authorization":"user_declared_digest",
                         "transformations":changes,"visual_parity":"unverified"}), None

    def resolve(self, platform, candidates, loaded, *, conflict=False):
        attempts = []
        if conflict:
            return asdict(SocialAsset()), None, [{'kind':'original','code':'platform_conflict'}]
        for candidate in sorted(candidates, key=lambda c: PRIORITY.get(c["kind"], 99)):
            if candidate["kind"] not in PRIORITY:
                if candidate["kind"] == "icon_font":
                    attempts.append({"kind":"icon_font","code":"font_extraction_unsupported"})
                continue
            try:
                resolved, issue = self._original(candidate, loaded)
                if resolved:
                    asset, provenance = resolved
                    return asset, provenance, attempts
                attempts.append(issue)
            except RejectedIcon as exc:
                attempts.append({"kind":candidate["kind"],"code":str(exc)})
            except Exception:
                attempts.append({"kind":candidate["kind"],"code":"original_extraction_failed"})
        if candidates and not conflict:
            try:
                registry = get_registry()
                icon = registry.lookup(platform)
                if icon:
                    asset = self.save(icon.svg, "svg", IconSource.REGISTRY_APPROXIMATION)
                    return asset, {"kind":"registry","registry_id":icon.id,"license":icon.license,
                                   "attribution":registry.attribution,"license_sha256":registry.license_sha256,
                                   "visual_parity":"unverified","variant":icon.variant}, attempts
            except Exception:
                attempts.append({"kind":"registry","code":"registry_unavailable"})
        return asdict(SocialAsset()), None, attempts
