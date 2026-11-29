"""Export a scoped social extension of the shared Codex handoff graph."""
from collections import Counter
from dataclasses import asdict
import json

from .structure import build_structure


def export_social_integration(bundle):
    structure=build_structure(bundle)
    social=structure.social
    if social is None:
        return {}
    components=[c for c in structure.components.components if c.kind=="social_control"]
    ids={c.id for c in components}
    pages=[{"page_id":p.page.id,"route":p.page.route,
            "component_ids":[i for i in p.component_ids if i in ids],
            "evidence":[asdict(e) for e in p.page.evidence if e.kind=="social"]}
           for p in structure.pages if any(e.kind=="social" for e in p.page.evidence)]
    design=[]
    for value in structure.design.component_values:
        uses=[asdict(u) for u in value.uses if u.component_id in ids]
        if uses:
            design.append({"category":value.category,"property":value.property,"value":value.value,
                           "count":len(uses),"uses":uses})
    # Ref resolution stays local to the kit; include the evidence catalog, not raw documents.
    catalog={file.id:{"path":file.path,"sha256":file.sha256,"kind":file.kind.value}
             for file in bundle.files.values()}
    graph={"schema_version":1,"scope":"social_extension","evidence":catalog,
           "pages":pages,"components":[asdict(c) for c in components],"design_values":design,
           **asdict(social)}
    counts=Counter(t.status for t in social.requirements)
    gap_counts=Counter(g.code for g in social.gaps)
    plan=[
        "# Implementation plan — social media extension","",
        "Scope: social media only. This is not the complete site implementation plan.",
        "Use docs/handoff/SOCIAL_MEDIA.md and design/reference/handoff/social-integration.json.",
        "Evidence IDs resolve via the graph evidence catalog; JSON pointers resolve in those files.","",
        "## Execution order","",
        "1. Review page and component attribution and asset rights. Use recorded local paths only.",
        "2. Implement ready asset and visual tasks in dependency order. Structural locators are snapshot-local, not executable selectors.",
        "3. Compare observed responsive and interaction evidence. Do not invent breakpoints or states.",
        "4. Review and approve destinations before enabling links or handlers.",
        "5. Verify against contextual screenshots, test behavior, record gaps, update CONTEXT.md.","",
        "## Task status (not implementation results)","",
        f"- Ready: {counts['ready']}",
        f"- Review required: {counts['review_required']}",
        f"- Blocked: {counts['blocked']}", "",
        "The graph contains stable task IDs, dependencies, evidence pointers and acceptance conditions.",
        "Do not execute blocked tasks or infer business logic from DOM hints.",
        "No target implementation or exact visual parity is verified.", "",
    ]
    missing=["# Missing evidence — social media extension","",
             "See design/reference/handoff/social-integration.json for stable gap IDs, evidence and blocked task IDs.",
             "Also read social-missing-evidence.json for detailed extraction issues and withheld destinations.","",
             "## Gap counts",""]
    missing.extend(f"- {code}: {count}" for code,count in sorted(gap_counts.items()))
    missing.extend(["","Missing or unmatched observations do not establish absence. Do not repeat a full capture or search for missing icons; request narrowly scoped evidence or approved target configuration.",""])
    return {
        "design/reference/handoff/social-integration.json":(json.dumps(graph,ensure_ascii=False,indent=2,allow_nan=False)+"\n").encode(),
        "docs/handoff/IMPLEMENTATION_PLAN.md":"\n".join(plan).encode(),
        "docs/handoff/MISSING_EVIDENCE.md":"\n".join(missing).encode(),
    }
