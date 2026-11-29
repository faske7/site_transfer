"""Offline social handoff integration and integrity fixtures."""
import hashlib
import json
from zipfile import ZipFile
import pytest

from site_transfer.manifest import build_kit, verify_selected_evidence
from site_transfer.social_registry import get_registry
from site_transfer.social_links import public_social_href
from site_transfer.social_extraction import SocialAssetStore

def digest(data):
    return hashlib.sha256(data).hexdigest()

@pytest.fixture
def fixture(tmp_path):
    root = tmp_path / "run"
    screenshot = "screenshots/desktop/a.png"
    path = root / screenshot
    path.parent.mkdir(parents=True)
    path.write_bytes(b"synthetic screenshot")
    config = {"source":{"url":"https://example.org/"},"target":{"project_name":"fixture"}}
    manifest = {"artifacts":[{"path":screenshot,"sha256":digest(path.read_bytes())}],"errors":[]}
    store = SocialAssetStore(root)
    icon = get_registry().lookup("instagram")
    asset = store.save(icon.svg,"svg",icon.evidence_source)
    provenance = {"kind":"registry","registry_id":icon.id,"license":icon.license,
                  "attribution":get_registry().attribution,"license_sha256":get_registry().license_sha256,
                  "visual_parity":"unverified","variant":icon.variant}
    row = {"id":"social-"+"a"*20,"route":"/","viewport":"desktop","platform":"instagram",
           "purpose":"unknown","href":"https://instagram.com/example","href_attribute":"href",
           "href_status":"observed_public_candidate","target_href":None,"target":"_blank","rel":["noopener"],
           "evidence":[screenshot],"asset":asset,"asset_provenance":provenance,
           "visual":{"style":{"color":"rgb(0, 0, 0)"}},"component":"footer"}
    sample = {"route":"/","viewport":"desktop","sample_kind":"baseline","status":"observed",
              "screenshot":screenshot,"screenshot_sha256":digest(path.read_bytes()),"items":[row]}
    report = {"schema_version":1,"samples":[sample],"count":1}
    job = {"id":"fixture","status":"completed","manifest":manifest}
    (root/"routes.json").write_text("[]")
    return root,config,job,report,tmp_path/"kit.zip"

def publish_fixture(f):
    root,config,job,report,out = f
    data = json.dumps(report).encode()
    (root/"social-discovery.json").write_bytes(data)
    job["manifest"].update(social_discovery_manifest="social-discovery.json",
                           social_discovery_sha256=digest(data),social_discovery_count=report["count"])
    (root/"capture-manifest.json").write_text(json.dumps(job["manifest"]))
    return build_kit(config,job,root,out)

def test_zip_reports_index_and_assets(fixture):
    root,config,job,report,out=fixture
    (root/"assets/social/unlisted.svg").write_text("not selected")
    index=publish_fixture(fixture)
    with ZipFile(out) as z:
        assert len(z.namelist())==len(set(z.namelist()))
        assert "docs/handoff/SOCIAL_MEDIA.md" in z.namelist()
        assert "design/reference/assets/social/LICENSES.txt" in z.namelist()
        for name in ("links","assets","components","responsive","interactions","missing-evidence"):
            assert "design/reference/handoff/social-"+name+".json" in z.namelist()
        assert not any("unlisted" in n for n in z.namelist())
        for item in index["files"]:
            data=z.read(item["path"])
            assert digest(data)==item["sha256"] and len(data)==item["bytes"]
        assert b"SOCIAL_MEDIA.md" in z.read("TASK.md")
        assert index["social_media"]["unique_assets"]==1
    entries, reports, selected=verify_selected_evidence(job,root)
    assert "social-discovery.json" in reports

@pytest.mark.parametrize("change",["tampered","missing","symlink","traversal","license","screenshot","count","private_href"])
def test_reject_invalid_evidence(fixture,change):
    root,config,job,report,out=fixture
    row=report["samples"][0]["items"][0]
    path=root/row["asset"]["path"].removeprefix("design/reference/")
    if change=="tampered": path.write_bytes(b"bad")
    elif change=="missing": path.unlink()
    elif change=="symlink":
        other=root/"other.svg"
        path.rename(other)
        path.symlink_to(other)
    elif change=="traversal": row["asset"]["path"]="design/reference/assets/social/../bad.svg"
    elif change=="license": row["asset_provenance"]["license"]="unknown"
    elif change=="screenshot": report["samples"][0]["screenshot_sha256"]="0"*64
    elif change=="count": report["count"]=2
    elif change=="private_href": row["href"]+="?token=secret"
    with pytest.raises(ValueError):
        publish_fixture(fixture)

def test_legacy_capture_unchanged(fixture):
    root,config,job,report,out=fixture
    (root/"capture-manifest.json").write_text(json.dumps(job["manifest"]))
    index=build_kit(config,job,root,out)
    assert "social_media" not in index
    assert len(index["files"])==3

@pytest.mark.parametrize("url",["https://instagram.com/example?token=x","mailto:a@example.org","https://discord.gg/secret","https://facebook.com/login","https://instagram.com.evil.invalid/example"])
def test_private_or_ambiguous_href(url):
    assert public_social_href(url)[0] is None

def test_public_href_unchanged():
    url="https://www.instagram.com/example/"
    assert public_social_href(url)==(url,"observed_public_candidate")
    assert public_social_href(url,attribute="data-url")[0] is None
