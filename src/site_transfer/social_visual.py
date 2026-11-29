"""Conservative social visual comparisons, entirely offline.

A structural match is a candidate correspondence, never an identity guarantee.
Missing samples are not evidence of CSS hiding or removal.
"""
from collections import defaultdict
from math import isfinite

MAX_RESPONSIVE_PAIRS = 200
MAX_COMPARISON_ROWS = 150


def visual_dimensions(visual):
    rect = (visual or {}).get("rect") or {}
    def number(value):
        return value if type(value) in (int, float) and isfinite(value) and value >= 0 else None
    return {"width": number(rect.get("width")), "height": number(rect.get("height"))}


def _box(row):
    rect = (row.get("visual") or {}).get("rect")
    if not rect or not row.get("visible"):
        return None
    if any(type(rect.get(k)) not in (int, float) or not isfinite(rect[k]) for k in ("x","y","width","height")):
        return None
    if rect["width"] <= 0 or rect["height"] <= 0:
        return None
    return rect


def _gaps(rows):
    """Only report physical gaps for unambiguous, non-overlapping single-axis samples."""
    boxes = [(r, _box(r)) for r in rows]
    boxes = [(r, b) for r, b in boxes if b]
    if len(boxes) < 2:
        return None
    for axis, cross, size, cross_size in (("x","y","width","height"),("y","x","height","width")):
        ordered = sorted(boxes, key=lambda pair: pair[1][axis])
        common = min(b[cross] + b[cross_size] for _,b in ordered) - max(b[cross] for _,b in ordered)
        if common <= 0:
            continue
        gaps = []
        for (left, a), (right, b) in zip(ordered, ordered[1:]):
            distance = b[axis] - a[axis] - a[size]
            if distance < 0:
                break
            gaps.append({"from":left["id"],"to":right["id"],"css_px":round(distance,3)})
        else:
            return {"axis":"horizontal" if axis=="x" else "vertical",
                    "visual_order":[r["id"] for r,_ in ordered],"gaps":gaps,
                    "basis":"visible_axis_aligned_bounding_boxes"}
    return None


def build_groups(rows, group_visuals):
    groups = defaultdict(list)
    for row in rows:
        groups[row["group_locator"]].append(row)
    return [{"locator":key,"members":[r["id"] for r in members],
             "visual":group_visuals.get(key),
             "physical_layout":_gaps(members)}
            for key,members in groups.items()]


def _key(row):
    return (row.get("locator"),row.get("platform"),row.get("purpose"),row.get("component"))


def _index(sample):
    by_key = defaultdict(list)
    for row in sample.get("items", []):
        by_key[_key(row)].append(row)
    return by_key


def _delta(a,b):
    return {k:{"before":a.get(k),"after":b.get(k)}
            for k in sorted(a.keys() | b.keys()) if a.get(k)!=b.get(k)}


def _icon_index(row):
    index = defaultdict(list)
    for item in row.get("icon_candidates", []):
        index[(item.get("locator"),item.get("kind"),item.get("pseudo"))].append(item)
    return index


def _visual_delta(before,after):
    av,bv=before.get("visual") or {},after.get("visual") or {}
    return {"style":_delta(av.get("style") or {},bv.get("style") or {}),
            "rect":_delta(av.get("rect") or {},bv.get("rect") or {})}


def _pair(a,b):
    ai,bi=_index(a),_index(b)
    matches=[]
    for key, aa in ai.items():
        bb=bi.get(key,[])
        if len(aa)!=1 or len(bb)!=1:
            continue
        before,after=aa[0],bb[0]
        icons=[]
        ic_a,ic_b=_icon_index(before),_icon_index(after)
        for ik, values in ic_a.items():
            other=ic_b.get(ik,[])
            if len(values)==len(other)==1:
                changes=_visual_delta(values[0],other[0])
                if any(changes.values()):
                    icons.append({"locator":ik[0],"kind":ik[1],"pseudo":ik[2],"changes":changes})
        matches.append({"before_id":before["id"],"after_id":after["id"],
                        "locator":key[0],"platform":key[1],
                        "changes":_visual_delta(before,after),
                        "states":_delta(before.get("states") or {},after.get("states") or {}),
                        "visible_before":before.get("visible"),"visible_after":after.get("visible"),
                        "icon_changes":icons})
        if len(matches)>=MAX_COMPARISON_ROWS:
            break
    unmatched_before=[r["id"] for k,rows in ai.items() if len(rows)!=1 or len(bi.get(k,[]))!=1 for r in rows]
    unmatched_after=[r["id"] for k,rows in bi.items() if len(rows)!=1 or len(ai.get(k,[]))!=1 for r in rows]
    return {"basis":"structural_locator_platform_purpose_component_candidate",
            "matches":matches,"unmatched_before":unmatched_before,"unmatched_after":unmatched_after,
            "partial":a.get("status")!="observed" or b.get("status")!="observed" or any(not r.get("visual") for s in (a,b) for r in s.get("items",[])),
            "limitations":["Correspondence is not proven identity; unmatched is not evidence of hiding.",
                           "Style changes are sampled, not proof of transition completion."]}


def compare_interaction(before,after):
    if not before or before.get("status")=="unavailable" or after.get("status")=="unavailable":
        return {"status":"unavailable","reason":"before_or_after_unavailable"}
    result=_pair(before,after)
    # Before is an unscreenshoted DOM sample in the same scenario/context.
    # Keep it to support property-level provenance for the reported deltas.
    return dict(result,status="partial" if result["partial"] else "observed",
                before_sample=before,after_screenshot=after.get("screenshot"))


def compare_samples(reports):
    """Compare actual baseline/device samples by route; no invented breakpoint."""
    by_route=defaultdict(list)
    for sample in reports:
        if sample.get("sample_kind") in {"baseline","device"} and sample.get("status")!="unavailable":
            by_route[sample["route"]].append(sample)
    comparisons=[]
    for route,samples in by_route.items():
        # Fixed first successful baseline (or first device) avoids quadratic growth.
        if len(samples)<2:
            continue
        anchor=next((s for s in samples if s["sample_kind"]=="baseline"),samples[0])
        for other in samples:
            if other is anchor:
                continue
            if len(comparisons)>=MAX_RESPONSIVE_PAIRS:
                return {"comparisons":comparisons,"truncated":True}
            comparisons.append({"route":route,
                                "before":{"kind":anchor["sample_kind"],"viewport":anchor["viewport"],"size":anchor.get("viewport_size"),"screenshot":anchor.get("screenshot")},
                                "after":{"kind":other["sample_kind"],"viewport":other["viewport"],"size":other.get("viewport_size"),"screenshot":other.get("screenshot")},
                                **_pair(anchor,other)})
    return {"comparisons":comparisons,"truncated":False}
