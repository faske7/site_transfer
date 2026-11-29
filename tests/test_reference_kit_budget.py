"""Budget checks use small synthetic files, never allocate multi-GiB fixtures."""
import hashlib
import json

import pytest

from site_transfer import manifest


def test_reference_kit_budget_boundary():
    assert manifest.MAX_BYTES == 2 * 1024**3
    manifest.check_kit_size(manifest.MAX_BYTES)
    with pytest.raises(ValueError, match=r"Reference kit exceeds 2048 MiB"):
        manifest.check_kit_size(manifest.MAX_BYTES + 1)


def test_selected_evidence_rejects_over_budget(tmp_path, monkeypatch):
    image = tmp_path / "screenshots/desktop/a.png"
    image.parent.mkdir(parents=True)
    image.write_bytes(b"x" * 100)
    data = {"artifacts": [{"path": "screenshots/desktop/a.png",
                           "sha256": hashlib.sha256(image.read_bytes()).hexdigest()}]}
    (tmp_path / "routes.json").write_text("[]")
    (tmp_path / "capture-manifest.json").write_text(json.dumps(data))
    job = {"status": "completed", "manifest": data}
    size = sum((tmp_path / name).stat().st_size
               for name in ("routes.json", "capture-manifest.json", "screenshots/desktop/a.png"))
    monkeypatch.setattr(manifest, "MAX_BYTES", size)
    entries, _, _ = manifest.verify_selected_evidence(job, tmp_path)
    assert sum(item[2] for item in entries) == size
    monkeypatch.setattr(manifest, "MAX_BYTES", size - 1)
    with pytest.raises(ValueError, match="Reference kit exceeds"):
        manifest.verify_selected_evidence(job, tmp_path)


def test_derived_reports_count_toward_budget(tmp_path, monkeypatch):
    monkeypatch.setattr(manifest, "verify_selected_evidence",
                        lambda job, root: ([("a", tmp_path / "a", 95, "hash")],
                                           {"social-discovery.json": {}}, {}))
    from site_transfer import social_handoff
    from site_transfer.handoff import evidence, social_export
    monkeypatch.setattr(social_handoff, "build_social_handoff",
                        lambda *args: ({"derived.json": b"x" * 6}, {}))
    monkeypatch.setattr(evidence, "bundle_from_verified", lambda *args: None)
    monkeypatch.setattr(social_export, "export_social_integration", lambda *args: {})
    monkeypatch.setattr(manifest, "MAX_BYTES", 100)
    with pytest.raises(ValueError, match="counted 101 bytes; limit 100 bytes"):
        manifest.build_kit({}, {"manifest": {}}, tmp_path, tmp_path / "kit.zip")
