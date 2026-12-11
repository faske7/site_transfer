"""Preserve reviewed original bytes from existing completed browser responses.

No fetching, replay, URL guessing, session export or execution of saved files.
User grants attest that exact URL/digest bytes were reviewed for public reuse.
"""
import hashlib
import re
import tempfile
from pathlib import Path
from urllib.parse import urlsplit, urljoin
from io import BytesIO

from PIL import Image

from .browser import origin
from .social_extraction import sanitize_svg

MAX_FILES = 256
MAX_FILE_BYTES = 16 * 1024 * 1024
MAX_RUN_BYTES = 128 * 1024 * 1024
MAX_READS = 512
MAX_READ_BYTES = 256 * 1024 * 1024
MAX_OBSERVATIONS = 16
MAX_REPORT_BYTES = 32 * 1024 * 1024
MIMES = {
    "image/png": "png", "image/jpeg": "jpg", "image/webp": "webp",
    "image/gif": "gif", "image/avif": "avif", "image/svg+xml": "svg",
    "font/woff": "woff", "font/woff2": "woff2", "font/ttf": "ttf", "font/otf": "otf",
    "text/css": "css", "text/javascript": "js", "application/javascript": "js",
    "video/mp4": "mp4", "video/webm": "webm", "audio/mpeg": "mp3",
    "audio/ogg": "ogg", "application/pdf": "pdf",
}
RASTER = {"image/png":"PNG", "image/jpeg":"JPEG", "image/webp":"WEBP",
          "image/gif":"GIF", "image/avif":"AVIF"}
KINDS = {"image", "stylesheet", "script", "font", "media", "other"}
LIMITATIONS = [
    "Exact user-reviewed public byte grants only; accessibility is not a license.",
    "Already completed main-frame GET resources only; no additional fetch or download.",
    "Query URLs, redirects, authenticated/cookie-bearing requests, private/no-store responses and partial/compressed or unknown-length responses are omitted.",
    "Dependencies are user-declared plus bounded literal CSS URL hints; dynamic imports, inline, runtime and transitive completeness are not verified.",
    "Observed on route/viewport/capture scope, not proof that a resource is used by a specific element or exact step.",
    "Original bytes are untrusted evidence, not executable code; digest review is required and format checks do not guarantee absence of secrets or malicious content.",
    "Inline SVG, data/blob URLs, unsupported types and unobserved resources are not copied.",
]


def source_url(value):
    """Only canonical, query-free, reviewed public-resource URL spelling."""
    origin(value)
    parsed = urlsplit(value)
    if (parsed.query or parsed.fragment or "?" in value or "#" in value or
            not re.fullmatch(r"/[A-Za-z0-9._~!$&'()+,;=:@/-]+", parsed.path or "") or
            any(part in (".", "..") for part in parsed.path.split("/")) or
            parsed.netloc != parsed.netloc.lower() or len(value) > 500 or
            re.search(r"(?:^|/)(?:private|account|auth|session|secret|token|uploads/private)(?:/|$)", parsed.path, re.I)):
        raise ValueError("Unsupported original source URL")
    return value


def asset_path(digest, mime):
    if not re.fullmatch(r"[a-f0-9]{64}", digest) or mime not in MIMES:
        raise ValueError("Invalid original asset identity")
    return "assets/original/" + digest + "." + MIMES[mime]


def validate_grants(config):
    assets = config.get("assets", {})
    options = assets.get("original_files", {})
    if not options.get("enabled"):
        return {}
    if not assets.get("enabled", True):
        raise ValueError("Original files require enabled asset inventory")
    from .discovery import seed_routes
    seeds, _ = seed_routes(config)
    paths = {urlsplit(url).path or "/" for url in seeds}
    result = {}
    for grant in options.get("approvals", []):
        source = source_url(grant["source"])
        asset_path(grant["sha256"], grant["mime"])
        if source in result or not grant["routes"] or not set(grant["routes"]).issubset(paths):
            raise ValueError("Original grant source must be unique and routes must be explicit seeds")
        if grant.get("reviewed_public_bytes") is not True:
            raise ValueError("Original bytes require explicit review")
        if not grant["attribution"].strip() or any(ord(c)<32 or ord(c)==127 for c in grant["attribution"]):
            raise ValueError("Invalid original attribution")
        for dependency in grant.get("dependencies", []):
            source_url(dependency)
        result[source] = grant
    # Same digest must use the same MIME (one file per hash).
    types = {}
    for grant in result.values():
        if types.setdefault(grant["sha256"], grant["mime"]) != grant["mime"]:
            raise ValueError("Conflicting MIME for original digest")
    return result


def validate_bytes(raw, mime):
    """Conservative format screening; exact reviewed digest is still mandatory."""
    if not 0 < len(raw) <= MAX_FILE_BYTES or mime not in MIMES:
        raise ValueError("asset_size_or_type")
    if mime in RASTER:
        try:
            with Image.open(BytesIO(raw)) as image:
                if (image.format != RASTER[mime] or image.width*image.height > 24_000_000
                        or getattr(image, "n_frames", 1) > 120 or
                        any(key in image.info for key in ("exif","xmp","XML:com.adobe.xmp","comment")) or
                        getattr(image, "text", {})):
                    raise ValueError("raster_metadata_or_budget")
                image.verify()
        except Exception as exc:
            raise ValueError("raster_rejected") from exc
    elif mime == "image/svg+xml":
        # Never export a sanitized substitute. Accept original bytes only if
        # the existing geometric SVG policy would remove nothing.
        _, changes = sanitize_svg(raw)
        if set(changes) != {"xml_reserialized"}:
            raise ValueError("svg_requires_transformation")
    elif mime in ("text/css","text/javascript","application/javascript"):
        text = raw.decode("utf-8-sig")
        if "\x00" in text or re.search(r"(?i)(?:-----BEGIN [A-Z ]*PRIVATE KEY-----|(?:api[_-]?key|client[_-]?secret|access[_-]?token|password)\s*[:=]\s*['\"][^'\"]{8,})",text):
            raise ValueError("text_secret_marker_or_encoding")
        if re.match(r"\s*<(?:!doctype|html|script|\?xml)\b", text, re.I):
            raise ValueError("unexpected_markup")
    else:
        signatures = {
            "font/woff": raw.startswith(b"wOFF"),
            "font/woff2": raw.startswith(b"wOF2"),
            "font/ttf": raw.startswith(b"\x00\x01\x00\x00"),
            "font/otf": raw.startswith(b"OTTO"),
            "video/mp4": raw[4:8] == b"ftyp",
            "video/webm": raw.startswith(b"\x1a\x45\xdf\xa3"),
            "audio/mpeg": raw.startswith(b"ID3") or (len(raw)>1 and raw[0]==255 and raw[1]&224==224),
            "audio/ogg": raw.startswith(b"OggS"),
            "application/pdf": raw.startswith(b"%PDF-") and b"%%EOF" in raw[-2048:] and
                not re.search(rb"/(?:JavaScript|JS|Launch|EmbeddedFile|OpenAction|AA|RichMedia)\b", raw),
        }
        if not signatures.get(mime):
            raise ValueError("format_signature_or_active_document")


def css_hints(raw, source, approved):
    text = raw.decode("utf-8-sig")
    # Literal hints only. Escaped/dynamic syntax is intentionally not resolved.
    candidates = re.findall(r"""url\(\s*['"]?([^'")\s]+)['"]?\s*\)|@import\s+['"]([^'"]+)['"]""", text, re.I)
    resolved, missing = set(), 0
    for a,b in candidates[:256]:
        value = a or b
        try:
            if "\\" in value or value.startswith(("#","data:","blob:")):
                raise ValueError("unsupported")
            target = source_url(urljoin(source,value))
            if target not in approved:
                raise ValueError("unapproved")
            resolved.add(target)
        except ValueError:
            missing += 1
    return sorted(resolved), missing, len(candidates)>256


class OriginalStore:
    def __init__(self, root, config, cancelled=lambda:False):
        self.root = Path(root)
        self.grants = validate_grants(config)
        self.cancelled = cancelled
        self.rows = {source: {"source": source, "mime": grant["mime"],
                             "expected_sha256": grant["sha256"], "authorization": "user_reviewed_exact_bytes",
                             "license": grant["license"], "attribution": grant["attribution"],
                             "approved_routes": list(grant["routes"]),
                             "declared_dependencies": list(grant.get("dependencies", [])),
                             "observed_on": [], "issues": [], "status": "not_observed"}
                     for source, grant in self.grants.items()}
        self.saved = {}
        self.total = self.reads = self.read_bytes = 0
        self.unapproved = 0
        self.unapproved_by_type = {}

    def attach(self, page, url, viewport, scope):
        route = urlsplit(url).path or "/"
        if not any(route in grant["routes"] for grant in self.grants.values()):
            return
        def finished(request):
            if self.cancelled():
                return
            try:
                if request.resource_type not in KINDS:
                    return
                source = request.url
                if source not in self.grants:
                    self.unapproved = min(self.unapproved+1, 1_000_000)
                    kind = request.resource_type
                    self.unapproved_by_type[kind] = min(self.unapproved_by_type.get(kind,0)+1,1_000_000)
                    return
                if route not in self.grants[source]["routes"]:
                    return
                row = self.rows[source]
                if request.frame != page.main_frame or page.url != url:
                    self.issue(row,"outside_main_page_scope")
                    return
                observation = {"url":url,"viewport":viewport,"scope":scope}
                if observation not in row["observed_on"]:
                    if len(row["observed_on"]) < MAX_OBSERVATIONS:
                        row["observed_on"].append(observation)
                    else:
                        self.issue(row,"observation_budget")
                        return
                if self.collect(request,source,row):
                    verified = row.setdefault("verified_on", [])
                    if observation not in verified and len(verified) < MAX_OBSERVATIONS:
                        verified.append(observation)
            except Exception:
                # Never surface browser exception strings or request metadata.
                if request.url in self.rows:
                    self.issue(self.rows[request.url],"response_observation_failed")
        page.on("requestfinished", finished)

    def issue(self,row,code):
        if code not in row["issues"]:
            row["issues"].append(code)
        if row["status"] != "captured":
            row["status"] = "omitted"

    def collect(self, request, source, row):
        grant = self.grants[source]
        if request.method != "GET" or request.redirected_from is not None:
            self.issue(row,"method_or_redirect")
            return
        req = {k.lower():v for k,v in request.all_headers().items()}
        if any(key in req for key in ("authorization","proxy-authorization","cookie","range","x-api-key")):
            self.issue(row,"credential_or_range_request")
            return
        response = request.response()
        if response is None or response.status != 200 or response.url != source:
            self.issue(row,"response_unavailable_or_partial")
            return
        headers = {k.lower():v for k,v in response.all_headers().items()}
        mime = headers.get("content-type","").split(";")[0].strip().lower()
        if mime != grant["mime"]:
            self.issue(row,"mime_mismatch")
            return
        if ("set-cookie" in headers or "content-range" in headers or
                re.search(r"\b(?:private|no-store)\b",headers.get("cache-control",""),re.I) or
                re.search(r"(?:cookie|authorization|\*)",headers.get("vary",""),re.I)):
            self.issue(row,"private_response")
            return
        length = int(headers.get("content-length","0"))
        if not 0 < length <= MAX_FILE_BYTES or headers.get("content-encoding","identity").lower() != "identity":
            self.issue(row,"unbounded_or_encoded_response")
            return
        if row["status"] == "captured":
            # Revalidate every accepted observation: an identical URL may
            # serve different bytes in another state. Do not claim parity.
            if length != row["bytes"]:
                self.issue(row,"length_or_digest_mismatch")
                return
        if self.reads >= MAX_READS or self.read_bytes+length > MAX_READ_BYTES:
            self.issue(row,"read_budget")
            return
        self.reads += 1
        self.read_bytes += length
        raw = response.body()
        if len(raw) != length or hashlib.sha256(raw).hexdigest() != grant["sha256"]:
            self.issue(row,"length_or_digest_mismatch")
            return
        try:
            validate_bytes(raw,mime)
        except Exception:
            self.issue(row,"content_policy_rejected")
            return
        relative = asset_path(grant["sha256"],mime)
        if relative not in self.saved:
            if len(self.saved) >= MAX_FILES or self.total+len(raw)>MAX_RUN_BYTES:
                self.issue(row,"run_asset_budget")
                return
            directory = self.root/"assets"/"original"
            if directory.is_symlink() or directory.parent.is_symlink():
                self.issue(row,"unsafe_asset_path")
                return
            directory.mkdir(parents=True,exist_ok=True)
            target = self.root/relative
            if target.is_symlink() or target.exists():
                self.issue(row,"asset_path_collision")
                return
            with tempfile.NamedTemporaryFile(dir=directory,delete=False) as temp:
                temp.write(raw)
                pending = Path(temp.name)
            try:
                pending.replace(target)
            finally:
                pending.unlink(missing_ok=True)
            self.saved[relative]=len(raw)
            self.total += len(raw)
        row.update(status="captured",path=relative,sha256=grant["sha256"],bytes=len(raw),
                   css_dependencies=[],css_unresolved=0,css_truncated=False)
        if mime=="text/css":
            row["css_dependencies"],row["css_unresolved"],row["css_truncated"]=css_hints(raw,source,self.grants)
        return True

    def report(self):
        items=[]
        for source,row in sorted(self.rows.items()):
            item=dict(row,observed_on=list(row["observed_on"]),issues=list(row["issues"]))
            if "verified_on" in row:
                item["verified_on"] = list(row["verified_on"])
            if item["status"]=="not_observed":
                item["issues"].append("approved_response_not_observed")
            deps=set(item["declared_dependencies"])|set(item.get("css_dependencies",[]))
            item["dependencies"]=[{"source":dep,"status":"captured" if self.rows.get(dep,{}).get("status")=="captured" else "missing",
                                   "path":self.rows.get(dep,{}).get("path")} for dep in sorted(deps)]
            item["dependency_completeness"]="unverified"
            items.append(item)
        return {"schema_version":1,"items":items,"unique_files":len(self.saved),
                "bytes":self.total,"unapproved_request_observations":self.unapproved,
                "unapproved_by_type":dict(sorted(self.unapproved_by_type.items())),
                "unapproved_reason":"exact_byte_grant_missing",
                "limitations":list(LIMITATIONS)}


def report_reference(manifest):
    if not any(k in manifest for k in ("original_asset_manifest","original_asset_sha256")):
        return {}
    checksum=manifest.get("original_asset_sha256","")
    if manifest.get("original_asset_manifest")!="original-assets.json" or not re.fullmatch(r"[a-f0-9]{64}",checksum):
        raise ValueError("Invalid original asset report reference")
    return {"original-assets.json":checksum}


def selected_original_files(report,manifest):
    if report.get("schema_version")!=1 or not isinstance(report.get("items"),list) or len(report["items"])>MAX_FILES:
        raise ValueError("Invalid original asset report")
    result,seen,types={},set(),{}
    for row in report["items"]:
        source=source_url(row["source"])
        if source in seen:
            raise ValueError("Duplicate original asset source")
        seen.add(source)
        if row["status"] not in ("captured","omitted","not_observed"):
            raise ValueError("Invalid original asset status")
        if row["status"]!="captured":
            if any(k in row for k in ("path","sha256","bytes")):
                raise ValueError("Omitted asset references bytes")
            continue
        sha=row["sha256"]
        mime=row["mime"]
        path=asset_path(sha,mime)
        size=row["bytes"]
        if (row["path"]!=path or sha!=row["expected_sha256"] or
                type(size) is not int or not 0<size<=MAX_FILE_BYTES or
                row["authorization"]!="user_reviewed_exact_bytes" or not row["observed_on"] or not row.get("verified_on") or
                len(row["observed_on"])>MAX_OBSERVATIONS or len(row["verified_on"])>MAX_OBSERVATIONS or
                any(obs not in row["observed_on"] for obs in row["verified_on"])):
            raise ValueError("Invalid original asset entry")
        if any(obs["url"] not in manifest.get("routes",[]) or
               (urlsplit(obs["url"]).path or "/") not in row["approved_routes"] for obs in row["observed_on"]):
            raise ValueError("Original asset observation outside recorded scope")
        if types.setdefault(sha,mime)!=mime or result.setdefault(path,(sha,size,mime))!=(sha,size,mime):
            raise ValueError("Conflicting original asset metadata")
    if (len(result)!=report.get("unique_files") or sum(v[1] for v in result.values())!=report.get("bytes")
            or sum(v[1] for v in result.values())>MAX_RUN_BYTES):
        raise ValueError("Original asset budget or totals mismatch")
    return result


def require_grants(report,config):
    grants=validate_grants(config)
    for row in report["items"]:
        if row["status"]!="captured":
            continue
        grant=grants.get(row["source"])
        if (not grant or grant["sha256"]!=row["sha256"] or grant["mime"]!=row["mime"] or
                grant["license"]!=row["license"] or grant["attribution"]!=row["attribution"] or
                grant["routes"]!=row["approved_routes"] or grant.get("dependencies",[])!=row["declared_dependencies"]):
            raise ValueError("Original asset grant missing or changed")


def require_current_grants(job,root,config):
    from .manifest import evidence_file, read_verified_json
    manifest=job["manifest"]
    refs=report_reference(manifest)
    if refs:
        path=evidence_file(Path(root),"original-assets.json")
        if path.stat().st_size>MAX_REPORT_BYTES:
            raise ValueError("Original asset report exceeds limit")
        report=read_verified_json(path,refs["original-assets.json"])
        selected_original_files(report,manifest)
        require_grants(report,config)
