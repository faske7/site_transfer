"""Bounded consent screenshots within the existing baseline capture context.

No browser storage, cookie values, network payloads, or consent injection.
"""
import hashlib
import re
from pathlib import Path

from .pipeline import CaptureCancelled
from .screenshot_quality import inspect_png

GAPS = (
    "category_selection", "reopen_preferences", "withdrawal",
    "repeat_visit_persistence", "storage_expiration", "optional_script_execution",
    "other_consent_choices", "immediate_post_action_viewport",
)


def before_path(url, viewport):
    if not re.fullmatch(r"[A-Za-z0-9_-]+", viewport):
        raise ValueError("Invalid consent viewport")
    return "screenshots/cookie-consent/" + viewport + "/" + hashlib.sha256(url.encode()).hexdigest() + ".png"


def capture_before(page, root, url, viewport, timeout_ms, cancelled):
    """Capture only the current viewport, without scrolling or another visit."""
    return capture_viewport(page, root, before_path(url, viewport), timeout_ms, cancelled)


def capture_viewport(page, root, path, timeout_ms, cancelled):
    if timeout_ms <= 0:
        return {"status": "unavailable", "code": "consent_budget_exhausted"}
    if cancelled():
        raise CaptureCancelled("Consent evidence cancelled")
    target = Path(root) / path
    pending = target.with_suffix(".pending")
    original_url = page.url
    try:
        data = page.screenshot(full_page=False, scale="css", timeout=timeout_ms)
        if cancelled():
            raise CaptureCancelled("Consent evidence cancelled")
        if page.url != original_url:
            return {"status": "unavailable", "code": "navigation_changed"}
        quality = inspect_png(data, 8_000_000)
        if quality["status"] == "invalid":
            return {"status": "unavailable", "code": quality["code"]}
        target.parent.mkdir(parents=True, exist_ok=True)
        pending.write_bytes(data)
        if cancelled():
            raise CaptureCancelled("Consent evidence cancelled")
        pending.replace(target)
        return {"status": "captured", "path": path,
                "sha256": hashlib.sha256(data).hexdigest(), "quality": quality}
    except CaptureCancelled:
        raise
    except Exception:
        return {"status": "unavailable", "code": "before_screenshot_failed"}
    finally:
        pending.unlink(missing_ok=True)


def selected_cookie_files(manifest):
    """Allowlist exact registered consent PNGs and validate baseline references."""
    if "cookie_evidence" not in manifest:
        return {}
    rows = manifest["cookie_evidence"]
    if not isinstance(rows, list) or len(rows) > 4:
        raise ValueError("Invalid consent evidence count")
    files = {}
    seen = set()
    artifacts = manifest.get("artifacts", [])
    routes = manifest.get("routes", [])
    for row in rows:
        url, viewport = row["url"], row["viewport"]
        if not routes or url != routes[0] or (url, viewport) in seen:
            raise ValueError("Invalid consent evidence scope")
        seen.add((url, viewport))
        expected_path = before_path(url, viewport)
        before = row["before"]
        if before["status"] == "captured":
            checksum = before.get("sha256", "")
            if (before.get("path") != expected_path or
                    not re.fullmatch(r"[a-f0-9]{64}", checksum) or
                    before.get("quality", {}).get("status") not in ("valid", "warning")):
                raise ValueError("Invalid consent screenshot record")
            files[expected_path] = checksum
        elif before["status"] != "unavailable" or "path" in before or "sha256" in before:
            raise ValueError("Invalid missing consent screenshot record")
        index = row["after_baseline_index"]
        if index is not None:
            if type(index) is not int or not 0 <= index < len(artifacts):
                raise ValueError("Invalid consent baseline reference")
            artifact = artifacts[index]
            if (artifact.get("url") != url or artifact.get("viewport") != viewport or
                    artifact.get("cookie_consent", {}).get("status") != row["outcome"] or
                    artifact.get("cookie_consent", {}).get("strategy") != row["strategy"]):
                raise ValueError("Consent baseline differs from registry")
    return files


def inspect_banner(root, config, budget_ms, cancelled):
    """Bounded component sample; recognized choices are not action grants."""
    from .cookie_consent import _controls
    from .measurements import measure_scope
    from .cookie_discovery import recognized_controls, DiscoveryUnavailable, main_document
    from time import monotonic

    if cancelled():
        raise CaptureCancelled("Consent analysis cancelled")
    if budget_ms < 250:
        return {"status":"unavailable","code":"consent_analysis_budget_exhausted"}
    deadline = monotonic() + min(budget_ms, 1000) / 1000
    try:
        sample = measure_scope(root)
        if cancelled():
            raise CaptureCancelled("Consent analysis cancelled")
        if not sample["elements"] or monotonic() >= deadline:
            return {"status":"unavailable","code":"consent_analysis_incomplete"}
        choices = {}
        for strategy in ("reject_optional", "necessary_only", "accept_all"):
            if cancelled():
                raise CaptureCancelled("Consent analysis cancelled")
            if monotonic() >= deadline:
                choices[strategy] = "not_attempted"
                continue
            controls, ambiguous = _controls(root, config, strategy)
            choices[strategy] = ("ambiguous" if ambiguous else
                                 "recognized_unique" if len(controls)==1 else "not_detected")
        controls = []
        controls_status = "not_attempted"
        if monotonic() < deadline:
            try:
                if main_document(root):
                    controls = recognized_controls(root)
                    controls_status = "observed"
                else:
                    controls_status = "unsupported_scope"
            except DiscoveryUnavailable:
                controls_status = "inconclusive"
        return {"schema_version":1,"status":"observed","kind":"pre_consent_component",
                "measurements":sample,"choices":choices,"controls":controls,
                "controls_status":controls_status,
                "not_verified":["preference_controls","category_semantics","reopen_control",
                                "withdraw_control","script_classification","storage_metadata",
                                "complete_dom_coverage"]}
    except CaptureCancelled:
        raise
    except Exception:
        return {"status":"unavailable","code":"consent_analysis_failed"}
