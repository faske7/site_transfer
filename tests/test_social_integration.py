"""Social extension uses shared evidence, not invented selectors or routes."""
import hashlib
import json
from zipfile import ZipFile

import pytest

from site_transfer.handoff import build_structure, load_evidence
from site_transfer.handoff.social_export import export_social_integration
from site_transfer.manifest import build_kit


def write(root,name,value):
    path=root/name
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(value))
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture
def captured(tmp_path):
    url="https://example.org/"
    name="screenshots/desktop/a.png"
    path=tmp_path/name
    path.parent.mkdir(parents=True)
    path.write_bytes(b"fixture")
    digest=hashlib.sha256(path.read_bytes()).hexdigest()
    row={"id":"social-"+"a"*20,"route":"/","viewport":"desktop","platform":"instagram",
         "purpose":"unknown","locator":"1/2/3","component":"footer","evidence":[name],
         "href":None,"target_href":None,"asset":{"source":"unresolved","path":None,"sha256":None},
         "visual":{"rect":{"x":10,"y":20,"width":24,"height":24},"style":{"color":"rgb(1, 2, 3)","border-top-left-radius":"12px"}}}
    report={"schema_version":1,"count":1,"samples":[{"route":"/","viewport":"desktop","sample_kind":"baseline",
           "status":"observed","screenshot":name,"screenshot_sha256":digest,"items":[row]}]}
    manifest={"routes":[url],"artifacts":[{"url":url,"viewport":"desktop","path":name,"sha256":digest}],
              "social_discovery_manifest":"social-discovery.json","social_discovery_count":1,
              "social_discovery_sha256":write(tmp_path,"social-discovery.json",report)}
    write(tmp_path,"routes.json",[url])
    write(tmp_path,"capture-manifest.json",manifest)
    return tmp_path,{"id":"test","status":"completed","manifest":manifest}


def test_shared_structure(captured):
    root,job=captured
    bundle=load_evidence(job,root)
    result=build_structure(bundle)
    component=result.components.components[0]
    assert component.kind=="social_control" and component.confidence=="candidate"
    assert component.selector=="structural:1/2/3"
    assert result.pages[0].component_ids==(component.id,)
    assert any(e.kind=="social" for e in result.pages[0].page.evidence)
    color=next(v for v in result.design.component_values if v.property=="color")
    assert color.uses[0].evidence.json_pointer=="/samples/0/items/0/visual/style/color"
    assert all(t.status=="blocked" for t in result.social.requirements)
    assert result.social.requirements[1].dependencies==(result.social.requirements[0].id,)
    assert any(g.code=="social_destination_unavailable" for g in result.social.gaps)
    assert build_structure(bundle)==result


def test_mismatched_viewport_not_attributed(captured):
    root,job=captured
    job["manifest"]["artifacts"][0]["viewport"]="mobile"
    write(root,"capture-manifest.json",job["manifest"])
    result=build_structure(load_evidence(job,root))
    assert not result.components.components
    assert not result.social.requirements
    assert any(g.code=="social_page_attribution_unavailable" for g in result.social.gaps)


def test_export_graph_evidence_and_zip(captured):
    root,job=captured
    bundle=load_evidence(job,root)
    files=export_social_integration(bundle)
    name="design/reference/handoff/social-integration.json"
    graph=json.loads(files[name])
    assert graph["scope"]=="social_extension"
    for task in graph["requirements"]:
        assert task["evidence"]["evidence_id"] in graph["evidence"]
        assert all(dep in {t["id"] for t in graph["requirements"]} for dep in task["dependencies"])
    out=root/"kit.zip"
    build_kit({"source":{"url":"https://example.org/"},"target":{"project_name":"fixture"}},job,root,out)
    with ZipFile(out) as z:
        index=json.loads(z.read("reference-kit.json"))
        for path,data in files.items():
            assert z.read(path)==data
            assert next(f for f in index["files"] if f["path"]==path)["sha256"]==hashlib.sha256(data).hexdigest()


def test_legacy_no_social_extension(captured):
    root,job=captured
    for key in ("social_discovery_manifest","social_discovery_count","social_discovery_sha256"):
        del job["manifest"][key]
    write(root,"capture-manifest.json",job["manifest"])
    bundle=load_evidence(job,root)
    assert build_structure(bundle).social is None
    assert export_social_integration(bundle)=={}
