"""Regression coverage for the shared interaction sequence extension."""
import hashlib
import json
from zipfile import ZipFile

import pytest

from site_transfer.config import ConfigError, validate_config
from site_transfer.behavior_sequence import frame_path, selected_sequence_files
from site_transfer.interaction_capture import planned_states, capture_state
from site_transfer.manifest import build_kit
from site_transfer.browser import origin
from test_interaction_capture import browser

URL = "https://example.com/"
VIEWS = [{"name":"desktop","width":1440,"height":900},
         {"name":"mobile","width":390,"height":844}]


def config(steps=None, **changes):
    seq = dict(id="menu-flow", route="/", kind="menu", viewports=["desktop","mobile"],
               steps=steps if steps is not None else [
                   {"action":"click","selector":"#menu","expect_visible":"#panel"},
                   {"action":"key","key":"Escape","expect_hidden":"#panel"}])
    seq.update(changes)
    return {"source":{"url":URL,"pages":["/"]},"target":{"project_name":"fixture"},
            "discovery":{"enabled":False,"max_pages":1},
            "interactions":{"enabled":True,"sequences":[seq]}}


def test_plans_both_viewports_and_preserves_legacy():
    cfg = config()
    cfg["interactions"]["scenarios"] = [
        {"id":"old","route":"/","action":"click","selector":"#menu","viewports":["desktop"]}]
    states = planned_states(validate_config(cfg), [URL], VIEWS)
    assert [(s["action"],s["viewport"]) for s in states] == [
        ("click","desktop"),("sequence","desktop"),("sequence","mobile")]


@pytest.mark.parametrize("step", [
    {"action":"submit"}, {"action":"key","key":"Enter"},
    {"action":"key","key":"Control+L"}, {"action":"click","selector":"button"},
    {"action":"fill_fixture","selector":"#email","fixture":"arbitrary"},
    {"action":"inspect_link","selector":"#link","destination":"/unapproved"},
    {"action":"observe","expect_loading":True},
    {"action":"click","selector":"#menu","fixture":"text"},
])
def test_invalid_steps(step):
    with pytest.raises(ConfigError):
        validate_config(config([step]))


def test_form_fixture_requires_form_kind():
    with pytest.raises(ConfigError):
        validate_config(config([{"action":"fill_fixture","selector":"#email","fixture":"email"}]))


def test_duplicate_ids_and_total_budget():
    cfg = config()
    cfg["interactions"]["scenarios"] = [
        {"id":"menu-flow","route":"/","action":"click","selector":"#menu"}]
    with pytest.raises(ConfigError):
        validate_config(cfg)
    cfg = config([{"action":"observe"}]*8)
    cfg["interactions"]["sequences"] = [
        dict(cfg["interactions"]["sequences"][0], id=f"flow-{i}") for i in range(4)]
    with pytest.raises(ConfigError):
        validate_config(cfg)


HTML = """<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<style>body{background:#e0ecff;color:#112233}button,section{padding:15px}</style>
<h1>Authorized synthetic behavior fixture</h1>
<button id=menu onclick="panel.hidden=false;this.focus()">Menu</button>
<section id=panel hidden>Menu contents</section>
<button id=filter onclick="loading.hidden=false;setTimeout(()=>{loading.hidden=true;error.hidden=false},1000)">Filter</button>
<section id=loading hidden>Loading</section><section id=error hidden>Local error</section>
<select id="sort"><option>Default</option><option>Price</option></select>
<input id="available" type="checkbox">
<a id="home" href="/">Home</a>
<form><input id=email type=email required><input id=secret type=password>
<button id=submit>Send</button></form>
<button id=leave onclick="location.href='/elsewhere'">Next page</button>
<button id=write onclick="fetch('/write',{method:'POST'}).catch(()=>{})">Refresh</button>
<script>document.addEventListener('keydown',e=>{if(e.key==='Escape')panel.hidden=true})</script>"""


@pytest.fixture
def guarded_fixture(monkeypatch):
    from site_transfer import interaction_capture as module
    original = module.context_for
    sent = []
    def context(browser, viewport, expected, network_gate):
        ctx = original(browser, viewport, expected, network_gate)
        def route(r):
            if network_gate["closed"]:
                network_gate["blocked"] += 1
                r.abort()
            elif r.request.url == URL:
                r.fulfill(status=200, content_type="text/html; charset=utf-8", body=HTML)
            else:
                sent.append(r.request.method)
                r.abort()
        ctx.route("**/*", route)
        return ctx
    monkeypatch.setattr(module,"context_for",context)
    return sent


@pytest.mark.parametrize("view", VIEWS, ids=["desktop","mobile"])
def test_real_menu_sequence(browser,tmp_path,guarded_fixture,view):
    state = planned_states(validate_config(config()),[URL],[view])[0]
    result = capture_state(browser,view,origin(URL),tmp_path,state)
    assert result["status"] == "captured", result
    assert result["network_mode"] == "offline"
    assert [s["status"] for s in result["sequence_observations"]] == ["observed","observed"]
    assert len(selected_sequence_files(result)) == 4
    assert not guarded_fixture


def test_loading_error_and_offline_write(browser,tmp_path,guarded_fixture):
    steps=[{"action":"click","selector":"#filter","loading_selector":"#loading",
            "error_selector":"#error","expect_loading":True,"expect_error":True,
            "expect_visible":"#error","wait_ms":1500},
           {"action":"click","selector":"#write"}]
    cfg=config(steps,kind="filters",viewports=["desktop"])
    state=planned_states(validate_config(cfg),[URL],VIEWS)[0]
    result=capture_state(browser,VIEWS[0],origin(URL),tmp_path,state)
    assert result["status"] == "captured", result
    assert set(result["sequence_observations"][0]["images"]) == {"before","loading","error","after"}
    assert not guarded_fixture


def test_synthetic_form_and_unsafe_field(browser,tmp_path,guarded_fixture):
    cfg=config([{"action":"fill_fixture","selector":"#email","fixture":"email"},
                {"action":"fill_fixture","selector":"#email","fixture":"empty","expect_invalid":"#email"},
                {"action":"fill_fixture","selector":"#secret","fixture":"text"}],
               kind="form",viewports=["desktop"])
    state=planned_states(validate_config(cfg),[URL],VIEWS)[0]
    result=capture_state(browser,VIEWS[0],origin(URL),tmp_path,state)
    assert result["status"] == "skipped", result
    assert [s["status"] for s in result["sequence_observations"]] == ["observed","observed","failed"]
    assert result["sequence_observations"][1]["field_state"]["value_missing"]
    assert "test@example.invalid" not in json.dumps(result)
    assert not guarded_fixture


def test_navigation_stops_remaining_steps(browser,tmp_path,guarded_fixture):
    cfg=config([{"action":"click","selector":"#leave"},{"action":"observe"}],viewports=["desktop"])
    state=planned_states(validate_config(cfg),[URL],VIEWS)[0]
    result=capture_state(browser,VIEWS[0],origin(URL),tmp_path,state)
    assert result["status"] == "failed",result
    assert result["code"] == "navigation_changed",result
    assert len(result["sequence_observations"]) == 1
    assert not guarded_fixture


def _kit_fixture(root):
    state={"id":"flow","viewport":"desktop","action":"sequence","status":"failed",
           "steps":[{"action":"observe"},{"action":"observe"}]}
    relative=frame_path(state,1,"before")
    image=root/relative
    image.parent.mkdir(parents=True)
    image.write_bytes(b"recorded fixture bytes")
    sha=lambda path:hashlib.sha256(path.read_bytes()).hexdigest()
    state["sequence_observations"]=[{"index":1,"action":"observe","status":"failed",
        "images":{"before":{"status":"captured","path":relative,"sha256":sha(image),
                            "quality":{"status":"valid"}}}}]
    baseline=root/"screenshots/desktop/base.png"
    baseline.parent.mkdir(parents=True)
    baseline.write_bytes(b"baseline fixture")
    report=root/"interaction-manifest.json"
    report.write_text(json.dumps({"schema_version":1,"states":[state]}))
    manifest={"routes":[URL],"artifacts":[{"path":"screenshots/desktop/base.png","sha256":sha(baseline)}],
              "interaction_manifest":"interaction-manifest.json","interaction_sha256":sha(report),
              "interaction_states":[state],"errors":[]}
    (root/"routes.json").write_text(json.dumps([URL]))
    (root/"capture-manifest.json").write_text(json.dumps(manifest))
    return state,image,{"id":"fixture","status":"partial","manifest":manifest}


def test_partial_sequence_zip_and_tamper(tmp_path):
    root=tmp_path/"run"
    state,image,job=_kit_fixture(root)
    output=tmp_path/"kit.zip"
    build_kit(config(),job,root,output)
    with ZipFile(output) as z:
        path="design/reference/"+frame_path(state,1,"before")
        assert z.read(path)==image.read_bytes()
        assert not any("02-after.png" in name for name in z.namelist())
        index=json.loads(z.read("reference-kit.json"))
        item=next(i for i in index["files"] if i["path"]==path)
        assert item["sha256"]==hashlib.sha256(z.read(path)).hexdigest()
    image.write_bytes(b"tampered")
    with pytest.raises(ValueError,match="checksum"):
        build_kit(config(),job,root,output)


@pytest.mark.parametrize("change", ["path","digest","order","missing","action"])
def test_invalid_sequence_registry(tmp_path,change):
    state,_,_=_kit_fixture(tmp_path/"run")
    row=state["sequence_observations"][0]
    if change=="path":
        row["images"]["before"]["path"]="../secret.png"
    elif change=="digest":
        row["images"]["before"]["sha256"]="bad"
    elif change=="order":
        row["index"]=2
    elif change=="missing":
        state["status"]="captured"
        del state["sequence_observations"]
    else:
        row["action"]="click"
    with pytest.raises(ValueError):
        selected_sequence_files(state)


def test_native_filter_controls(browser,tmp_path,guarded_fixture):
    cfg=config([{"action":"select_option","selector":"#sort","option_index":1},
                {"action":"set_checked","selector":"#available","checked":True}],
               kind="filters",viewports=["desktop"])
    state=planned_states(validate_config(cfg),[URL],VIEWS)[0]
    result=capture_state(browser,VIEWS[0],origin(URL),tmp_path,state)
    assert result["status"]=="captured",result
    assert result["sequence_observations"][0]["filter_state"]=={"selected_index":1}
    assert result["sequence_observations"][1]["filter_state"]=={"checked":True}


def test_inspect_navigation_without_following(browser,tmp_path,guarded_fixture):
    cfg=config([{"action":"inspect_link","selector":"#home","destination":"/"}],
               kind="navigation",viewports=["desktop"])
    state=planned_states(validate_config(cfg),[URL],VIEWS)[0]
    result=capture_state(browser,VIEWS[0],origin(URL),tmp_path,state)
    assert result["status"]=="captured",result
    assert result["sequence_observations"][0]["link"]=={
        "declared_destination_matched":True,"navigation_performed":False}
    assert not guarded_fixture
