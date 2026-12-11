"""Lifecycle privacy, scope, evidence and synthetic browser checks."""
import json
from types import SimpleNamespace

import pytest

from site_transfer.browser import origin, context_for
from site_transfer.config import validate_config, ConfigError
from site_transfer.cookie_lifecycle import (
    ScriptObserver, cookie_metadata, selected_lifecycle_files,
    lifecycle_path, capture_lifecycle,
)
from test_cookie_consent import browser

URL = "https://example.com/"
VIEW = {"name": "mobile", "width": 390, "height": 844}
OPTIONS = {
    "enabled": True, "banner_selector": "#cookie-banner",
    "lifecycle": {
        "enabled": True, "allow_accept_all": True, "viewports": ["mobile"],
        "preferences_root": "#cookie-settings", "reopen_root": "#cookie-footer",
        "open_preferences": "#open", "reopen_control": "#reopen",
        "save_preferences": "#save", "withdraw_control": "#withdraw",
        "categories": [{"selector": "#analytics", "custom_enabled": True},
                       {"selector": "#marketing", "custom_enabled": False}],
        "cookie_names": ["consent"],
        "optional_scripts": [URL+"optional.js"], "necessary_scripts": [URL+"necessary.js"],
        "observe_ms": 500,
    },
}


def config():
    return {"source": {"url": URL}, "target": {"project_name": "demo"},
            "browser": {"cookie_consent": json.loads(json.dumps(OPTIONS))}}


def test_lifecycle_requires_explicit_accept_authorization():
    cfg = config()
    validate_config(cfg)
    del cfg["browser"]["cookie_consent"]["lifecycle"]["allow_accept_all"]
    with pytest.raises(ConfigError):
        validate_config(cfg)


def test_lifecycle_script_conflict():
    cfg = config()
    cfg["browser"]["cookie_consent"]["lifecycle"]["necessary_scripts"] = [URL+"optional.js"]
    with pytest.raises(ConfigError):
        validate_config(cfg)


def test_observer_redacts_url_and_distinguishes_unknown():
    obs = ScriptObserver([URL+"optional.js"], [URL+"necessary.js"])
    obs.request(SimpleNamespace(resource_type="script", url=URL+"necessary.js?secret=private"))
    assert obs.report(True)["result"] == "no_declared_optional_request_observed"
    obs.request(SimpleNamespace(resource_type="script", url=URL+"unknown.js"))
    assert obs.report(True)["result"] == "inconclusive"
    obs.request(SimpleNamespace(resource_type="script", url=URL+"optional.js?token=secret"))
    report = obs.report(True)
    assert report["result"] == "optional_request_observed"
    assert report["execution_verified"] is False
    assert report["optional_by_config_index"] == {"1": 1}
    assert "secret" not in json.dumps(report)
    assert "example.com" not in json.dumps(report)


def test_cookie_metadata_does_not_export_values():
    context = SimpleNamespace(cookies=lambda urls: [
        {"name": "consent", "value": "secret-value", "expires": -1},
        {"name": "auth", "value": "secret-auth", "expires": -1}])
    result = cookie_metadata(context, URL, ["consent"])
    assert result == [{"config_index": 1, "present": True, "matches": 1,
                       "expiration": [{"session": True, "remaining_seconds": None}]}]
    assert "secret" not in json.dumps(result)


def test_lifecycle_registered_path():
    path = lifecycle_path(URL, "mobile", "reject", "fresh")
    image = {"status": "captured", "path": path, "sha256": "a"*64,
             "quality": {"status": "valid"}}
    manifest = {"routes": [URL], "cookie_lifecycle": [
        {"url": URL, "viewport": "mobile", "branch": "reject",
         "steps": [{"phase": "fresh", "image": image}]}]}
    assert selected_lifecycle_files(manifest) == {path: "a"*64}
    image["path"] = "../secret.png"
    with pytest.raises(ValueError):
        selected_lifecycle_files(manifest)


HTML = """<!doctype html><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>body{background:#ddeeff;color:#113355} #cookie-banner,#cookie-settings{
background:white;border:2px solid navy;padding:20px}</style>
<h1>Authorized synthetic reference</h1>
<div id="cookie-banner">Cookies
<button onclick="choose(false,false)">Reject all</button>
<button onclick="choose(true,true)">Accept all</button>
<button id="open" onclick="prefs()">Settings</button></div>
<div id="cookie-settings" hidden>Cookie settings
<input type="checkbox" id="analytics"><input type="checkbox" id="marketing">
<button id="save" onclick="choose(analytics.checked,marketing.checked)">Save preferences</button>
<button id="withdraw" onclick="choose(false,false)">Withdraw consent</button></div>
<footer id="cookie-footer">Cookie preferences <button id="reopen" onclick="prefs()">Settings</button></footer>
<script>
const banner=document.querySelector('#cookie-banner'),settings=document.querySelector('#cookie-settings');
const analytics=document.querySelector('#analytics'),marketing=document.querySelector('#marketing');
function stored(){return JSON.parse(localStorage.getItem('consent')||'[false,false]')}
function prefs(){[analytics.checked,marketing.checked]=stored();settings.hidden=false}
function choose(a,m){localStorage.setItem('consent',JSON.stringify([a,m]));
 document.cookie='consent=synthetic-secret; Max-Age=3600; Path=/; Secure';
 banner.hidden=true;settings.hidden=true}
if(localStorage.getItem('consent'))banner.hidden=true;
</script>"""


@pytest.mark.parametrize("branch", ["reject", "accept", "custom"])
def test_browser_lifecycle(browser, tmp_path, branch):
    def factory(browser, viewport, expected, network_gate=None):
        ctx = context_for(browser, viewport, expected, network_gate)
        # Synthetic route only; preserve the lifecycle navigation gate.
        def route(r):
            if r.request.url == URL and not network_gate["scroll_read_only"]:
                r.fulfill(status=200, content_type="text/html; charset=utf-8", body=HTML)
            else:
                r.fallback()
        ctx.route("**/*", route)
        return ctx
    result = capture_lifecycle(browser, factory, VIEW, origin(URL), tmp_path,
                               URL, OPTIONS, branch, lambda: False)
    assert result["status"] == "observed", result
    phases = [s["phase"] for s in result["steps"]]
    assert "reload_preferences" in phases and "revisit_preferences" in phases
    if branch == "accept":
        assert "withdraw_preferences" in phases
    if branch == "custom":
        assert "categories_selected" in phases
    assert "synthetic-secret" not in json.dumps(result)
    assert "execution_verified" in json.dumps(result)
    assert selected_lifecycle_files({"routes":[URL],"cookie_lifecycle":[result]})


def automatic_options():
    return {"enabled":True,"capture_evidence":True,"strategy":"reject_optional",
            "lifecycle":{"enabled":True,"mode":"automatic","allow_accept_all":True,
                         "viewports":["mobile"],"observe_ms":500}}


def test_automatic_lifecycle_needs_no_manual_selectors():
    cfg={"source":{"url":URL},"target":{"project_name":"demo"},
         "browser":{"cookie_consent":automatic_options()}}
    validate_config(cfg)
    cfg["browser"]["cookie_consent"]["lifecycle"]["preferences_root"]="#cookie-settings"
    with pytest.raises(ConfigError):
        validate_config(cfg)


@pytest.mark.parametrize("field",["allow_accept_all","capture_evidence"])
def test_automatic_lifecycle_requires_explicit_authorization_and_analysis(field):
    options=automatic_options()
    if field=="allow_accept_all":
        del options["lifecycle"][field]
    else:
        del options[field]
    with pytest.raises(ConfigError):
        validate_config({"source":{"url":URL},"target":{"project_name":"demo"},
                         "browser":{"cookie_consent":options}})


AUTO_HTML = (HTML.replace(">Settings</button>",">Cookie settings</button>")
            .replace('<input type="checkbox" id="analytics">','<label>Analytics cookies<input type="checkbox" id="analytics"></label>')
            .replace('<input type="checkbox" id="marketing">','<label>Marketing cookies<input type="checkbox" id="marketing"></label>'))


@pytest.mark.parametrize("branch",["reject","accept","custom"])
def test_automatic_browser_lifecycle(browser,tmp_path,branch):
    contexts=[]
    def factory(browser,viewport,expected,network_gate=None):
        ctx=context_for(browser,viewport,expected,network_gate)
        contexts.append(ctx)
        def route(r):
            if r.request.url==URL and not network_gate["scroll_read_only"]:
                r.fulfill(status=200,content_type="text/html; charset=utf-8",body=AUTO_HTML)
            else:
                r.fallback()
        ctx.route("**/*",route)
        return ctx
    result=capture_lifecycle(browser,factory,VIEW,origin(URL),tmp_path,URL,
                             automatic_options(),branch,lambda:False)
    assert len(contexts)==1
    assert result["status"]=="observed",result
    steps={s["phase"]:s for s in result["steps"]}
    assert steps["fresh"]["component"]["status"]=="observed"
    assert steps["fresh"]["checks"]["banner_visible"] is True
    assert steps["choice"]["checks"]["banner_visible"] is False
    assert "reload_preferences" in steps and "revisit_preferences" in steps
    assert steps["fresh"]["observation"]["storage"]["cookies"]==[]
    assert steps["choice"]["observation"]["storage"]["cookies"]
    assert result["network_status"]=="inconclusive"
    if branch=="custom":
        assert result["automatic_custom_choice"]=={"analytics":True,"marketing":False}
        assert steps["categories_selected"]["checks"]["categories_observed"]==result["automatic_custom_choice"]
    if branch=="accept":
        assert steps["withdraw_preferences"]["checks"]["categories_observed"]=={"analytics":False,"marketing":False}
    assert "synthetic-secret" not in json.dumps(result)
    assert selected_lifecycle_files({"routes":[URL],"cookie_lifecycle":[result]})


def test_automatic_lifecycle_without_preferences_preserves_revisit(browser,tmp_path):
    html=AUTO_HTML.replace("Cookie settings</button>","Unrecognized action</button>")
    def factory(browser,viewport,expected,network_gate=None):
        ctx=context_for(browser,viewport,expected,network_gate)
        ctx.route("**/*",lambda r:r.fulfill(status=200,content_type="text/html; charset=utf-8",body=html)
                  if r.request.url==URL and not network_gate["scroll_read_only"] else r.fallback())
        return ctx
    row=capture_lifecycle(browser,factory,VIEW,origin(URL),tmp_path,URL,
                          automatic_options(),"reject",lambda:False)
    assert row["status"]=="partial",row
    assert [s["phase"] for s in row["steps"]]==["fresh","choice","reload","revisit"]
    assert "missing_preferences_scope" in row["discovery_gaps"]


def test_automatic_storage_and_network_redaction():
    from site_transfer.consent_observation import ConsentObservation
    obs=ConsentObservation(origin(URL))
    obs.request(SimpleNamespace(resource_type="script",url=URL+"private.js?token=secret"))
    obs.request(SimpleNamespace(resource_type="xhr",url="https://other.example/secret"))
    context=SimpleNamespace(cookies=lambda urls:[{"name":"secret-name","domain":"secret-domain",
        "path":"/secret-path","value":"secret-value","expires":-1,"secure":True,"httpOnly":True}])
    page=SimpleNamespace(evaluate=lambda js:{"local_storage_entries":1,"session_storage_entries":0})
    first=obs.snapshot(context,page,URL)
    obs.reset()
    obs.request(SimpleNamespace(resource_type="script",url=URL+"private.js?token=another"))
    second=obs.snapshot(context,page,URL)
    assert first["storage"]["cookies"][0]["alias"]==second["storage"]["cookies"][0]["alias"]=="1"
    assert second["network"]["script_attempts_by_context_alias"]=={"1":1}
    assert first["network"]["by_type_and_origin"]["xhr"]=={"other_origin":1}
    assert "secret" not in json.dumps([first,second])
    assert "private.js" not in json.dumps([first,second])


@pytest.mark.parametrize("action,allowed", [
    ("history.replaceState({}, '', location.href)", True),
    ("history.pushState({}, '', location.href)", True),
    ("history.pushState({}, '', '?changed=1'); history.replaceState({}, '', '/')", False),
    ("location.reload()", False),
])
def test_lifecycle_navigation_classification(browser, tmp_path, action, allowed):
    # A delayed hydration event reproduces the pre-consent timing reported by
    # RE/MAX; no external reference or additional network permission is used.
    html = AUTO_HTML + "<script>setTimeout(() => {" + action + "}, 100)</script>"

    def factory(browser, viewport, expected, network_gate=None):
        ctx = context_for(browser, viewport, expected, network_gate)
        def route(r):
            if r.request.url == URL and not network_gate["scroll_read_only"]:
                r.fulfill(status=200, content_type="text/html; charset=utf-8", body=html)
            else:
                r.fallback()
        ctx.route("**/*", route)
        return ctx

    row = capture_lifecycle(browser, factory, VIEW, origin(URL), tmp_path,
                            URL, automatic_options(), "reject", lambda: False)
    if allowed:
        assert row["status"] == "observed", row
        assert row["steps"][0]["phase"] == "fresh"
        assert row["steps"][0]["image"]["status"] == "captured"
        assert row["preflight"]["status"] == "dismissed"
    else:
        assert row["status"] == "partial", row
        assert row["code"] == "unexpected_navigation", row
        assert not row.get("preflight")
