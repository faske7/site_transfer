"""Read-only social review adapter for the Studio API.

Only registered terminal-run evidence and bundled registry icons are used.
Preview bytes are sanitized and transported as data, never served as an SVG document.
"""
from base64 import b64encode
from collections import Counter
from hashlib import sha256
from pathlib import Path

from site_transfer.manifest import evidence_file, selected_files, read_verified_json
from site_transfer.social_handoff import (MANIFEST, MAX_REPORT, validate_social_assets,
    selected_social_manifest)
from site_transfer.social_extraction import MAX_BYTES, sanitize_svg, _raster
from site_transfer.social_registry import get_registry


def read_social(job, root):
    manifest=job["manifest"]
    selected=selected_social_manifest(manifest)
    if not selected:
        return None, {}, []
    path=evidence_file(Path(root),MANIFEST)
    if path.stat().st_size>MAX_REPORT:
        raise ValueError("Social report too large")
    report=read_verified_json(path,selected[MANIFEST])
    assets,provenance=validate_social_assets(report,manifest,selected_files(manifest))
    return report,assets,provenance


def approval_matches(meta, approvals):
    grant=approvals.get(meta.get("original_sha256"),{})
    return all(grant.get(k) and grant[k]==meta.get(k) for k in ("license","attribution"))


def require_current_grants(job, root, config):
    """Cached pipeline ZIPs must not bypass current original redistribution grants."""
    _,_,provenance=read_social(job,root)
    grants={a["sha256"]:a for a in config.get("assets",{}).get("social_original_approvals",[])}
    if any(source=="original" and not approval_matches(meta,grants)
           for _,source,meta in provenance):
        raise ValueError("Original social asset approval missing or changed")


def preview(raw, extension):
    if not 0<len(raw)<=MAX_BYTES:
        raise ValueError("Invalid preview size")
    if extension=="svg":
        data,_=sanitize_svg(raw)
        mime="image/svg+xml"
    else:
        data,_=_raster("image/png",raw)
        mime="image/png"
    return "data:"+mime+";base64,"+b64encode(data).decode("ascii")


def review_social(job, root, config, offset=0, limit=12, platform=None):
    report,assets,_=read_social(job,root)
    if report is None:
        return {"status":"unavailable","reason":"legacy_or_disabled","items":[],"total":0}
    grants={a["sha256"]:a for a in config.get("assets",{}).get("social_original_approvals",[])}
    platforms=Counter()
    sources=Counter()
    gaps=Counter()
    items=[]
    total=0
    links=0
    eligible=0
    registry=None
    previews={}
    for index,sample in enumerate(report["samples"]):
        if sample["status"]!="observed":
            gaps["sample_"+sample["status"]]+=1
        for row in sample["items"]:
            p=row["platform"]
            platforms[p]+=1
            asset=row["asset"]
            source=asset["source"]
            sources[source]+=1
            meta=row.get("asset_provenance") or {}
            approved=source!="original" or approval_matches(meta,grants)
            links+=bool(row.get("href"))
            if not row.get("href"):
                gaps[row.get("href_status") or "destination_unavailable"]+=1
            if source!="original":
                gaps[source]+=1
            if not approved:
                gaps["original_approval_missing_or_changed"]+=1
            if not row.get("visual"):
                gaps["visual_evidence_missing"]+=1
            for issue in row.get("extraction_issues",[]):
                gaps[issue.get("code","extraction_issue")]+=1
            if approved and asset.get("path"):
                eligible+=1
            if platform and platform!=p:
                continue
            total+=1
            if not offset<total<=offset+limit:
                continue
            data=None
            preview_error=None
            if asset.get("path") and approved:
                try:
                    name=asset["path"].removeprefix("design/reference/")
                    if name not in previews:
                        path=evidence_file(Path(root),name)
                        if path.stat().st_size>MAX_BYTES:
                            raise ValueError("Preview too large")
                        raw=path.read_bytes()
                        if sha256(raw).hexdigest()!=assets[name]:
                            raise ValueError("Preview checksum mismatch")
                        previews[name]=preview(raw,path.suffix[1:])
                    data=previews[name]
                except (ValueError,OSError,KeyError):
                    preview_error="local_asset_integrity_failed"
            fallback=None
            if registry is None:
                registry=get_registry()
            icon=registry.lookup(p)
            if icon:
                fallback={"id":icon.id,"variant":icon.variant,"license":icon.license,
                          "preview":preview(icon.svg,"svg")}
            items.append({"sample_index":index,"sample_kind":sample["sample_kind"],
                          "state_id":sample.get("state_id"),"row":row,"preview":data,
                          "preview_error":preview_error,"approval_current":approved,
                          "registry_candidate":fallback})
    if not report["samples"]:
        gaps["no_social_samples"]+=1
    if not any(s["sample_kind"]=="interaction" for s in report["samples"]):
        gaps["interaction_states_not_observed"]+=1
    responsive=report.get("responsive_comparisons") or {}
    if not responsive.get("comparisons"):
        gaps["responsive_comparison_unavailable"]+=1
    return {"status":"observed","samples":len(report["samples"]),"occurrences":report["count"],
            "platforms":dict(platforms),"sources":dict(sources),"public_candidates":links,
            "asset_candidates_with_grants":eligible,"unique_assets":len(assets),
            "gaps":dict(gaps),"total":total,"offset":offset,"items":items,
            "responsive_count":len(responsive.get("comparisons",[])),
            "interaction_count":sum(s["sample_kind"]=="interaction" for s in report["samples"]),
            "limitations":["Counts describe recorded evidence, not visual parity or verified ZIP readiness.",
                           "Preview integrity is checked for the displayed page only."]}
