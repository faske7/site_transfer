"""Visual intelligence regression fixtures: offline, synthetic DOM only."""
from contextlib import nullcontext
from hashlib import sha256
import json

import pytest

from site_transfer.social_discovery import discover_social
from site_transfer.social_visual import build_groups, compare_interaction, compare_samples, visual_dimensions


def row(id, x, y=0, *, platform="instagram", locator="1/2/1", visible=True, color="rgb(0, 0, 0)", states=None):
    return {"id":id,"locator":locator,"platform":platform,"purpose":"unknown","component":"footer",
            "group_locator":"1/2","visible":visible,"states":states or {},
            "visual":{"rect":{"x":x,"y":y,"width":24,"height":24},"style":{"color":color}},
            "icon_candidates":[]}


def sample(rows, viewport="desktop", kind="baseline", status="observed"):
    return {"route":"/","viewport":viewport,"sample_kind":kind,"status":status,
            "items":rows,"viewport_size":{"width":1440 if viewport=="desktop" else 390,"height":900}}


def test_dimensions_reject_nonfinite_or_negative():
    assert visual_dimensions({"rect":{"width":24,"height":24.5}})=={"width":24,"height":24.5}
    assert visual_dimensions({"rect":{"width":float("nan"),"height":-2}})=={"width":None,"height":None}
    assert visual_dimensions(None)=={"width":None,"height":None}


def test_group_visual_order_and_gap():
    a=row("a",40)
    b=row("b",4,locator="1/2/2")
    group=build_groups([a,b],{"1/2":{"style":{"column-gap":"12px"}}})[0]
    assert group["members"]==["a","b"]
    assert group["physical_layout"]["visual_order"]==["b","a"]
    assert group["physical_layout"]["axis"]=="horizontal"
    assert group["physical_layout"]["gaps"]==[{"from":"b","to":"a","css_px":12}]
    assert group["visual"]["style"]["column-gap"]=="12px"


def test_group_wrap_or_overlap_not_invented():
    a=row("a",0)
    assert build_groups([a,row("b",12,locator="1/2/2")],{})[0]["physical_layout"] is None
    assert build_groups([a,row("b",50,50,locator="1/2/2")],{})[0]["physical_layout"] is None


def test_interaction_delta_and_missing_identity():
    before=row("before",0,states={"hover":False})
    after=row("after",0,color="rgb(255, 0, 0)",states={"hover":True})
    before["icon_candidates"]=[{"kind":"inline_svg","locator":"1/2/1/1","pseudo":None,
                               "visual":{"style":{"fill":"rgb(0, 0, 0)"},"rect":None}}]
    after["icon_candidates"]=[{"kind":"inline_svg","locator":"1/2/1/1","pseudo":None,
                              "visual":{"style":{"fill":"rgb(255, 0, 0)"},"rect":None}}]
    result=compare_interaction(sample([before]),sample([after,row("new",60,locator="1/2/9")],kind="interaction"))
    match=result["matches"][0]
    assert match["states"]["hover"]=={"before":False,"after":True}
    assert match["changes"]["style"]["color"]["after"]=="rgb(255, 0, 0)"
    assert match["icon_changes"][0]["changes"]["style"]["fill"]["after"]=="rgb(255, 0, 0)"
    assert result["unmatched_after"]==["new"]
    assert result["before_sample"]["items"][0]["id"]=="before"


def test_responsive_visibility_and_ambiguous_matches():
    before=sample([row("desktop",0),row("dupe1",0,locator="1/2/2"),row("dupe2",0,locator="1/2/2")])
    after=sample([row("mobile",0,visible=False),row("other",0,locator="1/2/2")],"mobile")
    result=compare_samples([before,after])["comparisons"][0]
    assert len(result["matches"])==1
    assert result["matches"][0]["visible_before"] is True
    assert result["matches"][0]["visible_after"] is False
    assert result["unmatched_before"]==["dupe1","dupe2"]
    assert result["unmatched_after"]==["other"]


def test_incomplete_samples():
    assert compare_interaction(None,sample([]))["status"]=="unavailable"
    assert compare_interaction(sample([],status="partial"),sample([]))["status"]=="partial"


@pytest.fixture
def browser():
    pw=pytest.importorskip("playwright.sync_api")
    with pw.sync_playwright() as playwright:
        try:
            browser=playwright.chromium.launch(headless=True)
        except pw.Error as exc:
            if "Executable doesn't exist" in str(exc):
                pytest.skip("Chromium not installed")
            raise
        try:
            yield browser
        finally:
            browser.close()


HTML="""<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1">
<style>
body{margin:20px;background:#ace;color:#123}
.social-links{display:flex;gap:12px;align-items:center}
.social-links a{box-sizing:border-box;width:40px;height:40px;padding:8px;border-radius:20px;
color:rgb(10,20,30);background-color:rgb(240,240,240);display:flex;align-items:center;justify-content:center;
transition:background-color 200ms ease 50ms}
.social-links a:hover{background-color:rgb(255,0,0)}
.social-links a:focus{outline:2px solid blue}
.social-links svg{width:24px;height:24px;fill:currentColor}
.social-links a::before{content:"PRIVATE";font-size:0}
@media(max-width:600px){.social-links{flex-direction:column;gap:8px}.second{display:none!important}}
</style>
<h1>Visual fixture</h1><footer><div class="social-links">
<a id="first" href="https://instagram.com/example"><svg viewBox="0 0 24 24"><path d="M0 0L12 12Z"/></svg></a>
<a class="second" href="https://facebook.com/pages/example"><svg viewBox="0 0 24 24"><path d="M0 0L12 12Z"/></svg></a>
</div></footer>"""


def test_real_browser_styles_groups_and_states(browser):
    page=browser.new_page(viewport={"width":1200,"height":800})
    try:
        page.set_content(HTML)
        base=discover_social(page,"https://example.org/","desktop")
        first=base["items"][0]
        assert first["dimensions"]=={"width":40,"height":40}
        assert first["visual"]["style"]["border-top-left-radius"]=="20px"
        assert first["visual"]["style"]["padding-left"]=="8px"
        assert first["visual"]["style"]["color"]=="rgb(10, 20, 30)"
        assert first["visual"]["style"]["transition-duration"]=="0.2s"
        svg=next(i for i in first["icon_candidates"] if i["kind"]=="inline_svg")
        assert svg["visual"]["rect"]["width"]==24
        pseudo=next(i for i in first["icon_candidates"] if i["kind"]=="pseudo_content")
        assert pseudo["visual"]["rect"] is None
        assert "PRIVATE" not in json.dumps(base)
        assert base["groups"][0]["physical_layout"]["gaps"][0]["css_px"]==12
        page.locator("#first").hover()
        page.wait_for_timeout(300)
        hovered=discover_social(page,"https://example.org/","desktop",sample_kind="interaction",state_id="hover")
        match=compare_interaction(base,hovered)["matches"][0]
        assert match["states"]["hover"]["after"] is True
        assert match["changes"]["style"]["background-color"]["after"]=="rgb(255, 0, 0)"
        page.locator("#first").focus()
        focused=discover_social(page,"https://example.org/","desktop",sample_kind="interaction",state_id="focus")
        assert focused["items"][0]["states"]["focus"] is True
        page.set_viewport_size({"width":390,"height":844})
        mobile=discover_social(page,"https://example.org/","mobile")
        assert mobile["groups"][0]["visual"]["style"]["flex-direction"]=="column"
        assert mobile["items"][1]["visible"] is False
        assert compare_samples([base,mobile])["comparisons"][0]["matches"][1]["visible_after"] is False
    finally:
        page.close()


def test_actual_interaction_capture_comparison(browser,tmp_path,monkeypatch):
    from site_transfer import interaction_capture
    from site_transfer.browser import context_for,origin
    def fixture_context(browser,viewport,expected,network_gate):
        ctx=context_for(browser,viewport,expected,network_gate)
        def route(r):
            if r.request.url=="https://example.com/" and not network_gate["closed"]:
                r.fulfill(status=200,content_type="text/html",body=HTML)
            else:
                r.abort()
        ctx.route("**/*",route)
        return ctx
    monkeypatch.setattr(interaction_capture,"context_for",fixture_context)
    view={"name":"desktop","width":1200,"height":800}
    state={"id":"hover-social","viewport":"desktop","url":"https://example.com/","action":"hover",
           "selector":"#first","wait_ms":300,"expect_visible":None}
    result=interaction_capture.capture_state(browser,view,origin(state["url"]),tmp_path,state,social_enabled=True)
    assert result["status"]=="captured",result
    report=result["social_discovery"]
    assert report["interaction_action"]=="hover"
    comparison=report["interaction_comparison"]
    assert comparison["before_sample"]["screenshot"] is None
    assert comparison["matches"][0]["states"]["hover"]["after"] is True
    assert report["screenshot_sha256"]==sha256((tmp_path/result["path"]).read_bytes()).hexdigest()
