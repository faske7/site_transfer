"""Social observations linked to the shared immutable evidence graph.

No guessing URL identity, CSS selectors, business logic, or visual parity.
A structural locator is snapshot-local, not a runnable selector.
"""
from collections import defaultdict
from dataclasses import dataclass
from .models import EvidenceBundle, EvidenceKind, EvidenceRef
from .pages import PREFIX, obj, rows, ref, stable_id, quality

NAME = "social-discovery.json"


@dataclass(frozen=True, slots=True)
class SocialSample:
    index: int
    url: str | None
    viewport: str | None
    kind: str
    status: str
    record: EvidenceRef
    screenshot: EvidenceRef | None
    quality: str
    rows: tuple


def social_samples(bundle: EvidenceBundle):
    doc = obj(bundle.documents.get(PREFIX + NAME))
    if ref(bundle, NAME, kind=EvidenceKind.SOCIAL_DISCOVERY) is None:
        return ()
    manifest = bundle.document(PREFIX+"capture-manifest.json")
    routes = set(bundle.document(PREFIX+"routes.json"))
    records = defaultdict(list)
    for key, kind, artifact_kind in (
        ("artifacts","baseline",EvidenceKind.SCREENSHOT),
        ("device_captures","device",EvidenceKind.DEVICE_SCREENSHOT),
        ("interaction_states","interaction",EvidenceKind.INTERACTION_SCREENSHOT),
    ):
        for raw in rows(manifest.get(key)):
            row=obj(raw)
            path=row.get("path")
            if isinstance(path,str):
                records[path].append((kind,artifact_kind,row))
    result=[]
    for index, raw in enumerate(rows(doc.get("samples"))):
        sample=obj(raw)
        kind=sample.get("sample_kind")
        viewport=sample.get("viewport")
        candidates=records.get(sample.get("screenshot"),[])
        url=None
        screenshot=None
        q="unknown"
        if len(candidates)==1:
            k,ak,row=candidates[0]
            candidate=row.get("url")
            view=row.get("id") if k=="device" else row.get("viewport")
            if (k==kind and candidate in routes and view==viewport and
                row.get("sha256")==sample.get("screenshot_sha256") and
                (k!="interaction" or row.get("id")==sample.get("state_id"))):
                from urllib.parse import urlsplit
                if (urlsplit(candidate).path or "/")==sample.get("route"):
                    screenshot=ref(bundle,sample.get("screenshot"),kind=ak)
                    if screenshot:
                        url=candidate
                        q=quality(row)
        result.append(SocialSample(index,url,viewport,kind,sample.get("status"),
                    ref(bundle,NAME,f"/samples/{index}",EvidenceKind.SOCIAL_DISCOVERY),
                    screenshot,q,rows(sample.get("items"))))
    return tuple(result)


def social_component_id(bundle, sample, row):
    return stable_id("SOC",bundle.run_id,sample.index,row["id"])


@dataclass(frozen=True, slots=True)
class SocialRequirement:
    id: str
    component_id: str | None
    page_id: str | None
    category: str
    status: str
    evidence: EvidenceRef
    dependencies: tuple[str, ...]
    acceptance: str


@dataclass(frozen=True, slots=True)
class SocialGap:
    id: str
    component_id: str | None
    code: str
    evidence: EvidenceRef
    blocks: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class SocialIntelligence:
    requirements: tuple[SocialRequirement, ...]
    gaps: tuple[SocialGap, ...]
    responsive: tuple[EvidenceRef, ...]
    interactions: tuple[EvidenceRef, ...]
    limitations: tuple[str, ...]


def build_social_intelligence(bundle):
    if ref(bundle,NAME,kind=EvidenceKind.SOCIAL_DISCOVERY) is None:
        return None
    doc=obj(bundle.documents.get(PREFIX+NAME))
    requirements=[]
    gaps=[]
    responsive=[]
    interactions=[]
    for sample in social_samples(bundle):
        base=sample.record.json_pointer
        def gap(code, evidence, component=None, blocks=()):
            gaps.append(SocialGap(stable_id("SGAP",bundle.run_id,evidence.json_pointer,code),
                                  component,code,evidence,blocks))
        if sample.url is None:
            gap("social_page_attribution_unavailable",sample.record)
            continue
        if sample.status!="observed":
            gap("social_sample_"+sample.status,sample.record)
        page_id=stable_id("PAGE",bundle.run_id,sample.url)
        for j,row in enumerate(sample.rows):
            component=social_component_id(bundle,sample,row)
            pointer=f"{base}/items/{j}"
            record=ref(bundle,NAME,pointer,EvidenceKind.SOCIAL_DISCOVERY)
            def task(category,status,acceptance,deps=()):
                identity=stable_id("STASK",bundle.run_id,component,category)
                requirements.append(SocialRequirement(identity,component,page_id,category,status,record,deps,acceptance))
                return identity
            asset=obj(row.get("asset"))
            local_file=bundle.files.get(asset.get("path"))
            usable=(not row.get("hint_conflict") and local_file is not None and local_file.kind==EvidenceKind.SOCIAL_ASSET
                    and local_file.sha256==asset.get("sha256")
                    and asset.get("source") in {"original","registry_approximation","registry_exact"})
            asset_task=task("asset","ready" if usable else "blocked",
                "Use the recorded local asset and preserve attribution; never download replacements.")
            if not usable:
                gap("social_asset_unavailable",record,component,(asset_task,))
            elif asset.get("source")=="registry_approximation":
                gap("social_asset_approximation",record,component)
            visual=bool(obj(row.get("visual")))
            visual_task=task("visual","ready" if usable and visual else "blocked",
                "Reproduce sampled CSS and compare with the contextual screenshot; do not claim exact parity.",(asset_task,))
            if not visual:
                gap("social_visual_evidence_unavailable",record,component,(visual_task,))
            href=row.get("href")
            link_task=task("destination","review_required" if href and not row.get("hint_conflict") and usable and visual else "blocked",
                "Confirm destination ownership and target configuration; never invent a missing href or activate an unapproved destination.",(visual_task,))
            if not href:
                gap("social_destination_unavailable",record,component,(link_task,))
            if row.get("hint_conflict"):
                gap("social_platform_conflict",record,component,(asset_task,link_task))
            if row.get("has_inline_handler") or row.get("custom_target"):
                gap("social_behavior_unverified",record,component,(link_task,))
        raw=obj(rows(doc.get("samples"))[sample.index])
        if sample.kind=="interaction":
            if raw.get("interaction_comparison"):
                interactions.append(ref(bundle,NAME,base+"/interaction_comparison",EvidenceKind.SOCIAL_DISCOVERY))
            else:
                gap("social_interaction_comparison_unavailable",sample.record)
    if not rows(doc.get("samples")):
        gaps.append(SocialGap(stable_id("SGAP",bundle.run_id,"samples"),None,"social_samples_unavailable",ref(bundle,NAME),()))
    for j,_ in enumerate(rows(obj(doc.get("responsive_comparisons")).get("comparisons"))):
        responsive.append(ref(bundle,NAME,f"/responsive_comparisons/comparisons/{j}",EvidenceKind.SOCIAL_DISCOVERY))
    if not responsive:
        gaps.append(SocialGap(stable_id("SGAP",bundle.run_id,"responsive"),None,"social_responsive_unavailable",ref(bundle,NAME),()))
    if not interactions:
        gaps.append(SocialGap(stable_id("SGAP",bundle.run_id,"interaction"),None,"social_interactions_unavailable",ref(bundle,NAME),()))
    return SocialIntelligence(tuple(requirements),tuple(gaps),tuple(responsive),tuple(interactions),
        ("Social tasks are a scoped extension, not a complete site implementation plan.",
         "Ready means evidence available, not acceptance passed. All destinations require review.",
         "Structural correspondence and computed CSS do not prove visual parity."))
