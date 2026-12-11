"""Offline PR-20 integration graph and selected ZIP regression tests."""
import copy
import hashlib
import json
from zipfile import ZipFile

import pytest

from site_transfer.handoff.transfer_export import (
    GRAPH, CAPTURE, INTERACTIONS, ORIGINALS, build_graph, export_transfer, validate_graph,
)
from site_transfer.manifest import build_kit
from site_transfer.cookie_evidence import before_path
from site_transfer.cookie_lifecycle import lifecycle_path
from site_transfer.behavior_sequence import frame_path
from test_original_assets import kit_fixture, config, grant

URL = "https://example.com/"


def write(root, name, data):
    path=root/name
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_bytes(data)
    return hashlib.sha256(data).hexdigest()


def dump(root,name,obj):
    return write(root,name,json.dumps(obj,sort_keys=True).encode())


def image(root,name):
    return {"status":"captured","path":name,"sha256":write(root,name,b"fixture image"),
            "quality":{"status":"valid"}}


def fixture(root):
    job=kit_fixture(root)
    manifest=job["manifest"]
    before=image(root,before_path(URL,"desktop"))
    manifest["cookie_evidence"]=[{"url":URL,"viewport":"desktop","strategy":"reject_optional",
        "outcome":"dismissed","before":before,"after_baseline_index":None,
        "not_verified":["script_execution_unverified"]}]
    fresh=image(root,lifecycle_path(URL,"mobile","reject","fresh"))
    manifest["cookie_lifecycle"]=[{"url":URL,"viewport":"mobile","branch":"reject",
        "status":"partial","network_status":"inconclusive","steps":[{
            "phase":"fresh","status":"observed","image":fresh,
            "network":{"result":"inconclusive"},"cookies":[]}]}]
    state={"id":"menu-flow","url":URL,"viewport":"desktop","action":"sequence",
           "kind":"menu","status":"failed","steps":[{"action":"observe"},{"action":"observe"},
                  {"action":"observe"}]}
    state["sequence_observations"]=[
        {"index":1,"action":"observe","status":"observed","assertions":{},
         "images":{p:image(root,frame_path(state,1,p)) for p in ("before","after")}},
        {"index":2,"action":"observe","status":"failed",
         "images":{"before":image(root,frame_path(state,2,"before"))}}]
    report={"schema_version":1,"states":[state]}
    manifest.update(interaction_manifest=INTERACTIONS,interaction_sha256=dump(root,INTERACTIONS,report),
                    interaction_states=[state])
    # The approved CSS exists, but a declared dependency has not been captured.
    originals=json.loads((root/ORIGINALS).read_text())
    originals["items"][0]["dependencies"]=[{"source":URL+"missing.png","status":"missing","path":None}]
    manifest["original_asset_sha256"]=dump(root,ORIGINALS,originals)
    job["status"]="partial"
    dump(root,CAPTURE,manifest)
    return job


def test_graph_zip_and_immutable_capture(tmp_path):
    root=tmp_path/"run"
    job=fixture(root)
    output=tmp_path/"kit.zip"
    snapshot={p.relative_to(root):p.read_bytes() for p in root.rglob("*") if p.is_file()}
    cfg=config(grant())
    index=build_kit(cfg,job,root,output)
    with ZipFile(output) as z:
        assert len(z.namelist())==len(set(z.namelist()))
        for item in index["files"]:
            raw=z.read(item["path"])
            assert len(raw)==item["bytes"]
            assert hashlib.sha256(raw).hexdigest()==item["sha256"]
        graph=json.loads(z.read(GRAPH))
        assert graph["capture_status"]=="partial"
        assert [s["status"] for s in graph["behavior"][0]["steps"]]==[
            "review_required","blocked","blocked"]
        assert graph["cookie"][1]["ui_complete"] is False
        codes={g["code"] for g in graph["gaps"]}
        assert {"phase_not_observed","branch_not_recorded","step_not_attempted",
                "dependency_missing","negative_request_check_not_established"}<=codes
        asset_task=graph["originals"][0]["task_id"]
        assert next(t for t in graph["tasks"] if t["id"]==asset_task)["status"]=="blocked"
        for name in ("COOKIE_CONSENT.md","BEHAVIOR_MAP.md","ORIGINAL_ASSETS.md",
                     "IMPLEMENTATION_PLAN.md","MISSING_EVIDENCE.md"):
            assert "docs/handoff/"+name in z.namelist()
        assert b"Never repeat reference capture in Codex" in z.read("TASK.md")
        assert index["transfer_handoff"]["graph"]==GRAPH
        assert all(e["sha256"] for e in graph["evidence"].values())
    assert snapshot=={p.relative_to(root):p.read_bytes() for p in root.rglob("*") if p.is_file()}
    other=tmp_path/"second.zip"
    build_kit(cfg,job,root,other)
    with ZipFile(output) as a, ZipFile(other) as b:
        assert a.read(GRAPH)==b.read(GRAPH)


def test_social_plan_preserved_and_legacy_unchanged(tmp_path):
    root=tmp_path/"run"
    job=fixture(root)
    from site_transfer.manifest import verify_selected_evidence
    entries,reports,_=verify_selected_evidence(job,root)
    hashes={n:h for n,_,_,h in entries}
    path="docs/handoff/IMPLEMENTATION_PLAN.md"
    missing="docs/handoff/MISSING_EVIDENCE.md"
    legacy={path:b"social task marker",missing:b"social gap marker"}
    result,summary=export_transfer(job,reports,hashes,legacy)
    assert result[path].endswith(legacy[path])
    assert result[missing].endswith(legacy[missing])
    assert legacy[path]==b"social task marker"
    assert summary["blocked"]>0
    assert export_transfer({"manifest":{"artifacts":[]}}, {}, {},legacy)==({},None)


@pytest.mark.parametrize("change",["pointer","evidence","task","gap","hash"])
def test_graph_validation_rejects_invalid_references(tmp_path,change):
    root=tmp_path/"run"
    job=fixture(root)
    from site_transfer.manifest import verify_selected_evidence
    entries,reports,_=verify_selected_evidence(job,root)
    hashes={n:h for n,_,_,h in entries}
    graph=build_graph(job,reports,hashes)
    if change=="pointer":
        graph["cookie"][0]["record"]["json_pointer"]="/missing"
    elif change=="evidence":
        graph["cookie"][0]["record"]["evidence_id"]="unknown"
    elif change=="task":
        graph["tasks"][0]["depends_on"]=[graph["tasks"][0]["id"]]
    elif change=="gap":
        graph["gaps"][0]["blocked_task_ids"]=["unknown"]
    else:
        next(iter(graph["evidence"].values()))["sha256"]="0"*64
    with pytest.raises(ValueError):
        validate_graph(graph,reports,hashes)


def test_packaging_detects_change_after_verification(tmp_path,monkeypatch):
    from site_transfer import manifest as module
    root=tmp_path/"run"
    job=fixture(root)
    original=module.verify_selected_evidence
    def altered(*args):
        result=original(*args)
        (root/"capture-manifest.json").write_text("{}")
        return result
    monkeypatch.setattr(module,"verify_selected_evidence",altered)
    with pytest.raises(ValueError,match="changed during packaging"):
        build_kit(config(grant()),job,root,tmp_path/"kit.zip")


def test_automatic_cookie_handoff_references_and_gaps(tmp_path):
    root=tmp_path/"run"
    job=fixture(root)
    manifest=job["manifest"]
    manifest["cookie_evidence"][0]["analysis"]={"status":"observed","controls_status":"observed",
        "choices":{"accept_all":"recognized_unique","reject_optional":"ambiguous"},
        "not_verified":["category_semantics"]}
    manifest["cookie_evidence"][0]["observation"]={"clicked":False,"click_completed":False}
    row=manifest["cookie_lifecycle"][0]
    row.update(mode="automatic",discovery_gaps=["missing_preferences_scope"],code="automatic_discovery_incomplete")
    row["steps"][0]["component"]={"status":"observed"}
    row["steps"][0]["observation"]={"storage":{"status":"observed","cookies":[]},
                                   "network":{"truncated":False}}
    dump(root,CAPTURE,manifest)
    output=tmp_path/"automatic.zip"
    index=build_kit(config(grant()),job,root,output)
    with ZipFile(output) as z:
        graph=json.loads(z.read(GRAPH))
        assert graph["cookie"][0]["analysis"]["json_pointer"]=="/cookie_evidence/0/analysis"
        assert graph["cookie"][0]["observation"]["json_pointer"]=="/cookie_evidence/0/observation"
        assert graph["cookie"][1]["phases"][0]["component"]["json_pointer"]=="/cookie_lifecycle/0/steps/0/component"
        codes={g["code"] for g in graph["gaps"]}
        assert {"choice_reject_optional:ambiguous","discovery:missing_preferences_scope",
                "before_after_observation_incomplete"}<=codes
        assert b"missing_preferences_scope" in z.read("docs/handoff/MISSING_EVIDENCE.md")
        for item in index["files"]:
            assert hashlib.sha256(z.read(item["path"])).hexdigest()==item["sha256"]
