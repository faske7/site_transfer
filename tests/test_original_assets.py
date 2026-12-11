"""Exact-byte original asset authorization, deduplication and export regressions."""
import copy
import hashlib
import json
from types import SimpleNamespace
from zipfile import ZipFile

import pytest

from site_transfer.config import ConfigError, validate_config
from site_transfer.original_assets import (
    OriginalStore, asset_path, css_hints, selected_original_files,
    source_url, validate_bytes, require_current_grants,
)
from site_transfer.manifest import build_kit

URL = "https://example.com/"
CSS = b"body { color: blue; }"
SHA = hashlib.sha256(CSS).hexdigest()
A = URL+"a.css"
B = URL+"b.css"


def grant(source=A, raw=CSS, mime="text/css", **changes):
    return dict(source=source, sha256=hashlib.sha256(raw).hexdigest(), mime=mime,
                license="user-authorized", attribution="Synthetic reviewed fixture",
                routes=["/"], reviewed_public_bytes=True, **{}) | changes


def config(*grants):
    return {"source":{"url":URL,"pages":["/"]}, "target":{"project_name":"fixture"},
            "discovery":{"enabled":False,"max_pages":1},
            "assets":{"enabled":True,"original_files":{"enabled":True,"approvals":list(grants)}}}


class Page:
    def __init__(self):
        self.url = URL
        self.main_frame = object()
        self.events = {}
    def on(self,event,handler):
        self.events[event]=handler


class Request:
    def __init__(self,page,source=A,raw=CSS,headers=None,response_headers=None,
                 method="GET",status=200,redirected_from=None):
        self.url=source
        self.frame=page.main_frame
        self.method=method
        self.redirected_from=redirected_from
        self.resource_type="stylesheet"
        self._headers=headers or {}
        self._response_headers={"content-type":"text/css","content-length":str(len(raw))} | (response_headers or {})
        self.raw=raw
        self.status=status
        self.reads=0
    def all_headers(self):
        return self._headers
    def response(self):
        return SimpleNamespace(url=self.url,status=self.status,
                               all_headers=lambda:self._response_headers,body=self.body)
    def body(self):
        self.reads+=1
        return self.raw


def collect(store,source=A,**kwargs):
    page=Page()
    store.attach(page,URL,"desktop","baseline")
    req=Request(page,source,**kwargs)
    page.events["requestfinished"](req)
    return req


@pytest.mark.parametrize("source",[
    "https://example.com/a.css?token=x", "https://example.com/a.css#x",
    "https://user:pass@example.com/a.css", "https://example.com/private/a.css",
    "https://example.com/a/../b.css", "data:text/css,x",
])
def test_invalid_source(source):
    with pytest.raises(ValueError):
        source_url(source)


def test_grant_requires_review_and_seed_scope():
    validate_config(config(grant()))
    for changes in ({"reviewed_public_bytes":False},{"routes":["/unapproved"]}):
        with pytest.raises(ConfigError):
            validate_config(config(grant(**changes)))


def test_dedup_exact_bytes_and_verified_observation(tmp_path):
    store=OriginalStore(tmp_path,config(grant(),grant(B)))
    collect(store)
    collect(store,B)
    report=store.report()
    assert report["unique_files"]==1 and report["bytes"]==len(CSS)
    assert all(row["verified_on"] and row["status"]=="captured" for row in report["items"])
    path=asset_path(SHA,"text/css")
    assert (tmp_path/path).read_bytes()==CSS
    assert selected_original_files(report,{"routes":[URL]})=={path:(SHA,len(CSS),"text/css")}


@pytest.mark.parametrize("options",[
    {"headers":{"cookie":"consent=private"}},
    {"headers":{"authorization":"Bearer secret"}},
    {"headers":{"range":"bytes=0-10"}},
    {"response_headers":{"set-cookie":"secret=value"}},
    {"response_headers":{"cache-control":"private"}},
    {"response_headers":{"vary":"Cookie"}},
    {"response_headers":{"content-encoding":"gzip"}},
    {"response_headers":{"content-length":"0"}},
    {"response_headers":{"content-type":"text/html"}},
    {"method":"POST"}, {"status":206}, {"redirected_from":object()},
])
def test_reject_before_read(tmp_path,options):
    store=OriginalStore(tmp_path,config(grant()))
    request=collect(store,**options)
    report=store.report()
    assert request.reads==0
    assert report["items"][0]["status"]=="omitted"
    assert report["unique_files"]==0
    assert "Bearer secret" not in json.dumps(report)


def test_changed_original_not_verified(tmp_path):
    store=OriginalStore(tmp_path,config(grant()))
    collect(store)
    page=Page()
    store.attach(page,URL,"mobile","baseline")
    page.events["requestfinished"](Request(page,raw=b"body { color: pink; }"))
    row=store.report()["items"][0]
    assert row["status"]=="captured" and row["issues"]
    assert len(row["observed_on"])==2 and len(row["verified_on"])==1


def test_unapproved_not_read_and_no_raw_url(tmp_path):
    store=OriginalStore(tmp_path,config(grant()))
    req=collect(store,URL+"x.css?token=secret")
    assert req.reads==0
    assert store.report()["unapproved_request_observations"]==1
    assert "token=secret" not in json.dumps(store.report())


def test_dependencies_missing_then_captured(tmp_path):
    raw=b'@import "b.css"; body{background:url("/unapproved.png?token=secret")}'
    store=OriginalStore(tmp_path,config(grant(raw=raw),grant(B)))
    collect(store,raw=raw)
    row=store.report()["items"][0]
    assert row["dependencies"][0]["status"]=="missing"
    assert row["css_unresolved"]==1
    assert "token=secret" not in json.dumps(store.report())
    collect(store,B)
    assert store.report()["items"][0]["dependencies"][0]["status"]=="captured"


@pytest.mark.parametrize("raw,mime",[
    (b'<html>not CSS</html>',"text/css"),
    (b'const access_token="sensitive-value";',"text/javascript"),
    (b'<svg xmlns="http://www.w3.org/2000/svg" onload="evil()"><path d="M0 0"/></svg>',"image/svg+xml"),
    (b'%PDF-1.7 /JavaScript %%EOF',"application/pdf"),
    (b"not a font","font/woff2"),
])
def test_format_screening(raw,mime):
    with pytest.raises(ValueError):
        validate_bytes(raw,mime)


def kit_fixture(root):
    store=OriginalStore(root,config(grant()))
    collect(store)
    report=store.report()
    def dump(name,obj):
        p=root/name
        p.write_text(json.dumps(obj))
        return hashlib.sha256(p.read_bytes()).hexdigest()
    baseline=root/"screenshots/desktop/base.png"
    baseline.parent.mkdir(parents=True)
    baseline.write_bytes(b"baseline")
    manifest={"routes":[URL],"errors":[],"artifacts":[{"path":"screenshots/desktop/base.png",
                "sha256":hashlib.sha256(baseline.read_bytes()).hexdigest()}],
              "original_asset_manifest":"original-assets.json",
              "original_asset_sha256":dump("original-assets.json",report)}
    dump("routes.json",[URL])
    dump("capture-manifest.json",manifest)
    return {"id":"fixture","status":"completed","manifest":manifest}


def test_kit_hash_grant_and_revocation(tmp_path):
    root=tmp_path/"run"
    job=kit_fixture(root)
    cfg=config(grant())
    output=tmp_path/"kit.zip"
    build_kit(cfg,job,root,output)
    name="design/reference/"+asset_path(SHA,"text/css")
    with ZipFile(output) as archive:
        assert archive.read(name)==CSS
        index=json.loads(archive.read("reference-kit.json"))
        item=next(x for x in index["files"] if x["path"]==name)
        assert item["sha256"]==SHA
    require_current_grants(job,root,cfg)
    revoked=config(grant(attribution="different grant"))
    with pytest.raises(ValueError,match="grant"):
        require_current_grants(job,root,revoked)
    with pytest.raises(ValueError,match="grant"):
        build_kit(revoked,job,root,output)
    (root/asset_path(SHA,"text/css")).write_bytes(b"x"*len(CSS))
    with pytest.raises(ValueError,match="checksum"):
        build_kit(cfg,job,root,output)


def test_invalid_original_registry_path(tmp_path):
    store=OriginalStore(tmp_path,config(grant()))
    collect(store)
    report=store.report()
    report["items"][0]["path"]="../private.css"
    with pytest.raises(ValueError):
        selected_original_files(report,{"routes":[URL]})
