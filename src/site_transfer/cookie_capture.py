"""Dedicated, bounded cookie evidence capture; no full-site capture stages."""
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

from .browser import chromium, context_for, public_url
from .capture import DEFAULT_VIEWPORTS, write_json
from .config import validate_config
from .cookie_lifecycle import BRANCHES, capture_lifecycle, selected_lifecycle_files
from .discovery import seed_routes
from .manifest import check_kit_size, evidence_file
from .pipeline import CaptureCancelled

MODE = "cookie_only"


def cookie_options(config):
    """Use the first seed and two standard profiles, without mutating project config."""
    validate_config(config)
    configured = {v["name"]: v for v in config.get("viewports", [])}
    views = [dict(configured.get(v["name"], v)) for v in DEFAULT_VIEWPORTS]
    if any(v["width"] > 2560 or v["height"] > 2160 for v in views):
        raise ValueError("Cookie capture supports profiles at most 2560 x 2160")
    old = config.get("browser", {}).get("cookie_consent", {})
    existing = old.get("lifecycle", {})
    # This mode is started only after explicit authorization of all three branches.
    lifecycle = {"enabled": True, "mode": "automatic", "allow_accept_all": True,
                 "viewports": [v["name"] for v in views],
                 "observe_ms": existing.get("observe_ms", 800)}
    for key in ("optional_scripts", "necessary_scripts", "cookie_names"):
        if key in existing:
            lifecycle[key] = existing[key]
    consent = {"enabled": True, "capture_evidence": True, "strategy": "reject_optional",
               "detect_automatically": True, "timeout_ms": old.get("timeout_ms", 20000),
               "lifecycle": lifecycle}
    if old.get("banner_selector"):
        consent["banner_selector"] = old["banner_selector"]
        consent["detect_automatically"] = False
    routes, _ = seed_routes(config)
    if not routes:
        raise ValueError("No valid cookie capture route")
    return routes[0], views, consent


def capture_cookie_only(config, root: Path, progress=lambda data: None, cancelled=lambda: False, *,
                        allow_accept_all=False):
    if allow_accept_all is not True:
        raise ValueError("Explicit authorization for all consent branches is required")
    url, views, consent = cookie_options(config)
    expected = public_url(config["source"]["url"])
    root.mkdir(parents=True, exist_ok=False)
    manifest = {"capture_mode": MODE, "routes": [url], "artifacts": [],
                "cookie_lifecycle": [], "errors": [], "completed": 0,
                "total": len(views) * len(BRANCHES)}
    write_json(root / "routes.json", [url])

    def record():
        # Give callers a detached snapshot of the checkpoint.
        snapshot = json.loads(json.dumps(manifest))
        write_json(root / "capture-manifest.json", snapshot)
        progress(snapshot)
        return snapshot

    record()
    with chromium() as browser:
        for viewport in views:
            for branch in BRANCHES:
                if cancelled():
                    raise CaptureCancelled("Cookie capture cancelled at branch boundary")
                result = capture_lifecycle(browser, context_for, viewport, expected, root, url,
                                           consent, branch, cancelled, capture_unrecognized=True)
                manifest["cookie_lifecycle"].append(result)
                if result["status"] != "observed":
                    manifest["errors"].append({"url": url, "viewport": viewport["name"],
                        "stage": "cookie_lifecycle", "branch": branch, "code": result["code"],
                        "error": "Cookie UI lifecycle: " + result["code"]})
                if result["network_status"] != "no_declared_optional_request_observed":
                    manifest["errors"].append({"url": url, "viewport": viewport["name"],
                        "stage": "cookie_network", "branch": branch, "code": result["network_status"],
                        "error": "Cookie network evidence: " + result["network_status"]})
                manifest["completed"] += 1
                record()
    return record()


def cookie_images(manifest):
    if manifest.get("capture_mode") != MODE:
        raise ValueError("Not a cookie-only capture")
    return selected_lifecycle_files(manifest)


def build_cookie_archive(job, root: Path, output: Path):
    """Export only selected terminal cookie evidence, including diagnostic-only runs."""
    if job.get("capture_mode") != MODE or job["status"] not in ("completed", "partial"):
        raise ValueError("Select a terminal cookie-only capture")
    manifest = job["manifest"]
    files = cookie_images(manifest)
    if not manifest.get("cookie_lifecycle"):
        raise ValueError("No cookie lifecycle evidence")
    total = 0
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        raw = evidence_file(root, "capture-manifest.json").read_bytes()
        if json.loads(raw) != manifest:
            raise ValueError("Capture manifest differs from registry")
        total += len(raw)
        check_kit_size(total)
        archive.writestr("capture-manifest.json", raw)
        for name, expected in sorted(files.items()):
            path = evidence_file(root, name)
            checksum = hashlib.sha256()
            with path.open("rb") as source, archive.open(name, "w") as target:
                for chunk in iter(lambda: source.read(1024 * 1024), b""):
                    total += len(chunk)
                    check_kit_size(total)
                    checksum.update(chunk)
                    target.write(chunk)
            if checksum.hexdigest() != expected:
                raise ValueError("Cookie screenshot checksum mismatch")
        archive.writestr("README.md", "# Cookie-only evidence\n\n"
            "Only the first source route and isolated cookie lifecycle branches were attempted. "
            "This is not a full Reference Kit. Partial UI and inconclusive network observations "
            "are gaps, not proof of compliance, script blocking or absence of tracking. "
            "Review all images before sharing.\n")
