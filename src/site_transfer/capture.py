"""Collect screenshots and immutable per-run manifests using Chromium."""
import hashlib
import json
import os
from pathlib import Path

from .browser import chromium, context_for, origin, public_url
from .discovery import normalize, seed_routes
from .measurements import measure
from .design_tokens import summarize, aggregate
from .design_report import build_report
from .device_capture import planned_devices, capture_device, registry_entry, LIMITATIONS as DEVICE_LIMITATIONS
from .responsive_probes import probe_widths, MAX_ROUTES, LIMITATIONS as PROBE_LIMITATIONS
from .interactions import inspect_interactions
from .interaction_capture import planned_states, capture_state, LIMITATIONS
from .config import validate_config
from .assets import inventory, combine
from .original_assets import OriginalStore
from .social_discovery import sample_social, combine_social
from .social_extraction import SocialAssetStore, LoadedImages
from .pipeline import CaptureCancelled
from .reliable_capture import capture_png, QualityFailure
from .cookie_consent import handle_cookie_consent, consent_unresolved, consent_quality
from .cookie_evidence import capture_before, inspect_banner, GAPS as CONSENT_GAPS
from .consent_observation import ConsentObservation
from time import monotonic
from .cookie_lifecycle import capture_lifecycle, BRANCHES
from .scroll_timeline import capture_timeline, LIMITATIONS as TIMELINE_LIMITATIONS
from urllib.parse import urlsplit

DEFAULT_VIEWPORTS = [
    {"name": "desktop", "width": 1440, "height": 900},
    {"name": "mobile", "width": 390, "height": 844},
]


def write_json(path, value):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(temp, path)


def capture_site(config, root: Path, progress=lambda data: None, cancelled=lambda: False):
    validate_config(config)
    expected = public_url(config["source"]["url"])
    routes, limit = seed_routes(config)
    views = config.get("viewports", DEFAULT_VIEWPORTS)
    if len(views) > 4 or any(v["width"] > 2560 or v["height"] > 2160 for v in views):
        raise ValueError("Capture supports up to four viewports of at most 2560 x 2160")
    if config.get("browser", {}).get("headless", True) is False:
        raise ValueError("Docker capture is headless only")
    root.mkdir(parents=True, exist_ok=False)
    artifacts = []
    errors = []
    capture_quality = []
    design_entries = []
    asset_reports = []
    social_reports = []
    social_checkpoint = {"count": -1, "sha256": None}
    assets_enabled = config.get('assets', {}).get('enabled', True)
    social_store = SocialAssetStore(root, config.get('assets', {}).get('social_original_approvals', [])) if assets_enabled else None
    original_store = OriginalStore(root, config, cancelled) if config.get("assets", {}).get("original_files", {}).get("enabled") else None
    measurements = config.get('measurements', {}).get('enabled', True)
    interactions = config.get('interactions', {}).get('enabled', True)
    device_config = config.get("measurements", {}).get("device_emulation", {})
    device_enabled = measurements and device_config.get("enabled", True)
    device_route_limit = device_config.get("max_routes", 3)
    device_entries = []
    scenario_states = planned_states(config, routes, views) if interactions else []
    done = 0
    timeout = min(config.get("browser", {}).get("timeout_ms", 30000), 30000)
    consent_config = config.get("browser", {}).get("cookie_consent", {})
    consent_evidence_enabled = consent_config.get("capture_evidence", False)
    consent_entries = []
    lifecycle_config = consent_config.get("lifecycle", {})
    lifecycle_entries = []

    timeline_options=config.get("scroll_timeline",{})
    timeline_enabled=timeline_options.get("enabled",False)
    timeline_entries=[]
    timeline_profiles={p["viewport"]:p for p in timeline_options.get("profiles",[])} if timeline_enabled else {}
    timeline_routes=set(timeline_options.get("routes",["/"])) if timeline_enabled else set()

    def record():
        data = {"routes": list(routes), "artifacts": list(artifacts), "errors": list(errors),
                "completed": done, "total": len(routes) * len(views),
                "capture_quality_version": 1, "capture_quality": list(capture_quality)}
        if original_store is not None:
            write_json(root / "original-assets.json", original_store.report())
            data["original_asset_manifest"] = "original-assets.json"
            data["original_asset_sha256"] = hashlib.sha256((root / "original-assets.json").read_bytes()).hexdigest()
        if lifecycle_config.get("enabled"):
            data["cookie_lifecycle"] = list(lifecycle_entries)
        if consent_evidence_enabled:
            data["cookie_evidence"] = list(consent_entries)
        if measurements or interactions:
            data["design_reports"] = [{k: v for k, v in entry.items() if k != "summary"} for entry in design_entries]
            data["design_tokens"] = "design-tokens.json"
            write_json(root / "design-tokens.json", aggregate(design_entries))
        if assets_enabled:
            catalog = combine(asset_reports)
            data["asset_manifest"] = "asset-manifest.json"
            data["asset_count"] = catalog["count"]
            write_json(root / "asset-manifest.json", catalog)
            if social_checkpoint["count"] != len(social_reports):
                write_json(root / "social-discovery.json", combine_social(social_reports))
                social_checkpoint.update(count=len(social_reports), sha256=hashlib.sha256((root / "social-discovery.json").read_bytes()).hexdigest())
            data["social_discovery_manifest"] = "social-discovery.json"
            data["social_discovery_sha256"] = social_checkpoint["sha256"]
            data["social_discovery_count"] = sum(len(report["items"]) for report in social_reports)
        if scenario_states:
            has_sequences = any(s["action"] == "sequence" for s in scenario_states)
            interaction_report = {"schema_version": 1, "states": list(scenario_states), "limitations": LIMITATIONS}
            if has_sequences:
                from .behavior_sequence import LIMITATIONS as SEQUENCE_LIMITATIONS
                interaction_report["sequence_version"] = 1
                interaction_report["sequence_limitations"] = SEQUENCE_LIMITATIONS
            write_json(root / "interaction-manifest.json", interaction_report)
            data["interaction_manifest"] = "interaction-manifest.json"
            data["interaction_sha256"] = hashlib.sha256((root / "interaction-manifest.json").read_bytes()).hexdigest()
            data["interaction_states"] = list(scenario_states)
        if device_enabled:
            device_report = {"schema_version":1,"route_limit":device_route_limit,
                             "excluded_routes":list(routes[device_route_limit:]),
                             "devices":list(device_entries),"limitations":DEVICE_LIMITATIONS}
            write_json(root / "device-manifest.json", device_report)
            data["device_manifest"] = "device-manifest.json"
            data["device_sha256"] = hashlib.sha256((root / "device-manifest.json").read_bytes()).hexdigest()
            data["device_captures"] = [registry_entry(entry) for entry in device_entries]
            data["device_route_limit"] = device_route_limit
        if timeline_enabled:
            report={"schema_version":1,"sequences":timeline_entries,"limitations":TIMELINE_LIMITATIONS}
            write_json(root / "scroll-timeline-manifest.json",report)
            data["scroll_timeline_manifest"]="scroll-timeline-manifest.json"
            data["scroll_timeline_sha256"]=hashlib.sha256((root / "scroll-timeline-manifest.json").read_bytes()).hexdigest()
            data["scroll_timeline"]=list(timeline_entries)
        write_json(root / "routes.json", routes)
        write_json(root / "capture-manifest.json", data)
        progress(data)
        return data

    record()
    with chromium() as browser:
        index = 0
        while index < len(routes):
            url = routes[index]
            probes_attempted = False
            for view_index, viewport in enumerate(views):
                if cancelled():
                    raise CaptureCancelled('Capture cancelled at viewport boundary')
                baseline_index = None
                consent = None
                evidence = consent_evidence_enabled and index == 0
                before = {"status":"unavailable","code":"no_verified_preclick_state"}
                analysis = {"status":"unavailable","code":"no_recognized_root"}
                privacy = ConsentObservation(expected) if evidence else None
                observation = {}
                def analyse_before(banner, budget):
                    started = monotonic()
                    analysis.clear()
                    analysis.update(inspect_banner(banner, consent_config, min(1000, budget), cancelled))
                    left = budget - int((monotonic() - started) * 1000)
                    snapshot_before(min(1500, left))
                    observation["before_choice"] = privacy.snapshot(context,page,url)
                    if lifecycle_config.get("enabled") and lifecycle_config.get("mode") == "automatic":
                        return analysis["status"] == "observed" and before["status"] == "captured"
                    return None
                def before_choice(budget):
                    snapshot_before(budget)
                    observation["before_choice"] = privacy.snapshot(context,page,url)
                    privacy.reset()
                def snapshot_before(budget):
                    if before["status"] == "captured":
                        return
                    before.update(capture_before(page, root, url, viewport["name"], budget, cancelled))
                    if before["status"] == "captured":
                        before.pop("code", None)
                context = context_for(browser, viewport, expected)
                try:
                    if privacy is not None:
                        context.on("request",privacy.request)
                    page = context.new_page()
                    if original_store is not None:
                        original_store.attach(page, url, viewport["name"], "baseline")
                    social_loaded = LoadedImages(page) if social_store is not None and social_store.approvals else None
                    response = page.goto(url, wait_until="domcontentloaded", timeout=timeout)
                    if response is None or response.status >= 400 or origin(page.url) != expected:
                        raise ValueError("Page failed or redirected outside source origin")
                    if evidence:
                        consent = handle_cookie_consent(page, expected, consent_config, cancelled, before_click=before_choice, inspect_root=analyse_before)
                    else:
                        consent = handle_cookie_consent(page, expected, consent_config, cancelled)
                    if privacy is not None and consent["code"]!="navigation_changed":
                        observation["after_handler"] = privacy.snapshot(context,page,url)
                        observation["clicked"] = consent.get("clicked",False)
                        observation["click_completed"] = consent.get("click_completed",False)
                    if consent_unresolved(consent):
                        errors.append({"url":url,"viewport":viewport["name"],"stage":"cookie_consent",
                                       "code":consent["code"],"error":"Cookie consent: "+consent["code"]})
                    if consent["code"]=="navigation_changed":
                        raise ValueError("Cookie consent navigation rejected")
                    name = f"{index + 1:03d}-{hashlib.sha256(url.encode()).hexdigest()[:12]}.png"
                    relative = Path("screenshots") / viewport["name"] / name
                    target = root / relative
                    target.parent.mkdir(parents=True, exist_ok=True)
                    quality = consent_quality(capture_png(page, target, expected, cancelled, timeout), consent)
                    capture_quality.append({"url":url,"viewport":viewport["name"],"quality":quality,"cookie_consent":consent})
                    artifacts.append({"path": relative.as_posix(), "url": url, "viewport": viewport["name"],
                                      "width": viewport["width"], "height": viewport["height"],
                                      "sha256": hashlib.sha256(target.read_bytes()).hexdigest(), "quality": quality, "cookie_consent": consent})
                    baseline_index = len(artifacts) - 1
                    if view_index == 0 and config.get("discovery", {}).get("enabled", True):
                        links = page.locator("a[href]").evaluate_all("(nodes) => nodes.slice(0, 2000).map(a => a.href)")
                        for link in links:
                            candidate = normalize(page.url, link, expected)
                            if candidate and candidate not in routes and len(routes) < limit:
                                routes.append(candidate)
                    if assets_enabled:
                        social_reports.append(sample_social(page, url, viewport["name"], cancelled=cancelled,
                            asset_store=social_store, loaded_images=social_loaded,
                            screenshot=relative.as_posix(), screenshot_sha256=artifacts[baseline_index]["sha256"]))
                        try:
                            asset_reports.append(inventory(page, url, viewport["name"]))
                        except Exception as exc:
                            errors.append({"url": url, "viewport": viewport["name"], "stage": "assets", "error": str(exc)[:500]})
                    snapshot = None
                    if measurements or interactions:
                        try:
                            snapshot = measure(page, measurements, interactions)
                        except Exception as exc:
                            errors.append({"url": url, "viewport": viewport["name"], "stage": "design", "error": str(exc)[:500]})
                    if snapshot is not None:
                        try:
                            summary = summarize(snapshot)
                            hover_observations = inspect_interactions(page, snapshot) if interactions else None
                            report_path = Path("design") / viewport["name"] / (Path(name).stem + ".json")
                            report_target = root / report_path
                            report_target.parent.mkdir(parents=True, exist_ok=True)
                            probes = {"status":"skipped","observations":[],"limitations":PROBE_LIMITATIONS,
                                      "reason":"Measurements disabled, non-desktop viewport, route budget or already probed"}
                            if measurements and viewport["width"] >= 600 and index < MAX_ROUTES and not probes_attempted:
                                probes_attempted = True
                                try:
                                    probes = probe_widths(page, snapshot, cancelled)
                                except CaptureCancelled:
                                    raise
                                except Exception:
                                    probes = {"status":"partial","observations":[],"limitations":PROBE_LIMITATIONS,
                                              "reason":"Responsive probe setup failed"}
                                if probes["status"] != "observed":
                                    errors.append({"url":url,"viewport":viewport["name"],"stage":"responsive",
                                                   "error":"Some responsive measurements unavailable"})
                            report = build_report(url, viewport["name"], relative.as_posix(), snapshot,
                                                  summary, hover_observations, probes)
                            write_json(report_target, report)
                            design_entries.append({"path": report_path.as_posix(), "url": url, "viewport": viewport["name"],
                                                   "screenshot_index": len(artifacts)-1, "element_count": summary["element_count"],
                                                   "hover_count": len(hover_observations["hover"]) if hover_observations else 0,
                                                   "animation_count": len(summary["motion"]["observed"]),
                                                   "report_schema_version": 2,
                                                   "probe_status": probes["status"],
                                                   "probe_count": sum(p["status"]=="observed" for p in probes["observations"]),
                                                   "summary": summary})
                        except CaptureCancelled:
                            raise
                        except Exception as exc:
                            errors.append({"url": url, "viewport": viewport["name"], "stage": "design", "error": str(exc)[:500]})
                except CaptureCancelled:
                    raise
                except QualityFailure as exc:
                    capture_quality.append({"url":url,"viewport":viewport["name"],"quality":exc.quality,"cookie_consent":consent})
                    errors.append({"url":url,"viewport":viewport["name"],"stage":"quality",
                                   "code":exc.quality["code"],"error":str(exc)})
                except Exception as exc:
                    code="capture_timeout" if type(exc).__name__=="TimeoutError" else "capture_failed"
                    if baseline_index is None:
                        capture_quality.append({"url":url,"viewport":viewport["name"],"quality":{"status":"invalid","code":code},"cookie_consent":consent})
                    errors.append({"url": url, "viewport": viewport["name"], "stage":"capture", "code":code, "error":"Page load or capture failed"})
                finally:
                    context.close()
                if evidence:
                    result = consent or {}
                    consent_entries.append({"url":url,"viewport":viewport["name"],
                        "strategy":result.get("strategy",consent_config.get("strategy","reject_optional")),
                        "outcome":result.get("status","not_attempted"),
                        "code":result.get("code","capture_failed"),"before":before,"analysis":analysis,
                        "observation":observation,
                        "after_baseline_index":baseline_index,"after_kind":"prepared_baseline_not_immediate",
                        "not_verified":list(CONSENT_GAPS)})
                    if analysis["status"] != "observed":
                        errors.append({"url":url,"viewport":viewport["name"],"stage":"cookie_analysis",
                                       "code":analysis["code"],"error":"Pre-consent component analysis unavailable"})
                    if before["status"] != "captured":
                        errors.append({"url":url,"viewport":viewport["name"],"stage":"cookie_evidence",
                                       "code":before["code"],"error":"Pre-click cookie screenshot unavailable"})
                done += 1
                record()
                if (index == 0 and lifecycle_config.get("enabled") and
                        viewport["name"] in lifecycle_config["viewports"]):
                    for branch in BRANCHES:
                        result = capture_lifecycle(browser, context_for, viewport, expected, root, url,
                                                   consent_config, branch, cancelled, **({"original_store": original_store} if original_store is not None else {}))
                        lifecycle_entries.append(result)
                        if result["status"] != "observed" or result["network_status"] != "no_declared_optional_request_observed":
                            errors.append({"url":url,"viewport":viewport["name"],"stage":"cookie_lifecycle",
                                           "branch":branch,"code":result["code"] if result["status"] != "observed" else "network_inconclusive",
                                           "error":"Cookie lifecycle evidence incomplete or inconclusive"})
                        record()
                if viewport["name"] in timeline_profiles and (urlsplit(url).path or "/") in timeline_routes:
                    slot=len(timeline_entries)
                    timeline_entries.append({"url":url,"viewport":viewport["name"],"status":"not_attempted","frames":[]})
                    record()
                    def timeline_checkpoint(entry):
                        timeline_entries[slot]=entry
                        record()
                    result=capture_timeline(browser,viewport,expected,root,url,timeline_options,
                                            timeline_profiles[viewport["name"]],consent_config,cancelled,timeline_checkpoint,
                                            **({"original_store": original_store} if original_store is not None else {}))
                    timeline_entries[slot]=result
                    if result["status"]!="captured":
                        errors.append({"url":url,"viewport":viewport["name"],"stage":"scroll_timeline",
                                       "code":result["stop_reason"],"error":"Scroll timeline incomplete"})
                    record()
                for state_index, state in enumerate(scenario_states):
                    if state["url"] != url or state["viewport"] != viewport["name"]:
                        continue
                    if cancelled():
                        raise CaptureCancelled("Capture cancelled at interaction boundary")
                    if baseline_index is None:
                        result = dict(state, status="skipped", reason="Baseline unavailable")
                    else:
                        result = capture_state(browser, viewport, expected, root, state, cancelled, consent_config=consent_config, social_enabled=assets_enabled, social_store=social_store, **({"original_store": original_store} if original_store is not None else {}))
                        social_report = result.pop("social_discovery", None)
                        if social_report is not None and result["status"] == "captured":
                            social_reports.append(social_report)
                        result["baseline_index"] = baseline_index
                    scenario_states[state_index] = result
                    if consent_unresolved(result.get("cookie_consent",{})):
                        errors.append({"url":url,"viewport":viewport["name"],"stage":"cookie_consent",
                                       "state_id":state["id"],"code":result["cookie_consent"]["code"],
                                       "error":"Cookie consent: "+result["cookie_consent"]["code"]})
                    if result["status"] != "captured":
                        errors.append({"url": url, "viewport": viewport["name"], "stage": "interaction",
                                       "state_id": state["id"], "error": result["reason"],
                                       "code":result.get("code","state_unavailable"),"failure_stage":result.get("failure_stage")})
                    record()
            if device_enabled and index < device_route_limit:
                start = len(device_entries)
                device_entries.extend(planned_devices(url))
                record()
                for device_index in range(start,len(device_entries)):
                    device = device_entries[device_index]
                    if cancelled():
                        raise CaptureCancelled("Capture cancelled at device boundary")
                    result = capture_device(browser, expected, root, device, cancelled, consent_config=consent_config, social_enabled=assets_enabled, social_store=social_store, **({"original_store": original_store} if original_store is not None else {}))
                    social_report = result.pop("social_discovery", None)
                    if social_report is not None and result["status"] == "captured":
                        social_reports.append(social_report)
                    device_entries[device_index] = result
                    if consent_unresolved(result.get("cookie_consent",{})):
                        errors.append({"url":url,"viewport":device["id"],"stage":"cookie_consent",
                                       "code":result["cookie_consent"]["code"],"error":"Cookie consent: "+result["cookie_consent"]["code"]})
                    if result["status"] != "captured":
                        errors.append({"url":url,"viewport":device["id"],"stage":"device",
                                       "error":result["reason"],"code":result.get("quality",{}).get("code","device_failed")})
                    record()
            index += 1
    if original_store is not None:
        report = original_store.report()
        for item in report["items"]:
            if item["status"] != "captured" or item["issues"] or item.get("css_unresolved") or item.get("css_truncated") or any(dep["status"] == "missing" for dep in item["dependencies"]):
                errors.append({"stage":"original_assets","code":"original_or_dependency_incomplete",
                               "error":"Reviewed asset or dependency evidence incomplete"})
    return record()
