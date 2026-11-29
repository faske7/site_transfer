"""API contract tests without a live database; Compose smoke test is separate."""
from uuid import UUID

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("psycopg")
pytest.importorskip("redis")

from fastapi.testclient import TestClient
from site_transfer.server import api


@pytest.fixture
def client():
    return TestClient(api.app, base_url="http://localhost")


@pytest.fixture
def config():
    return {"source": {"url": "https://example.com"}, "target": {"project_name": "demo"}}


def test_live(client):
    assert client.get("/health/live").json() == {"status": "ok"}


def test_bad_host():
    with TestClient(api.app, base_url="http://evil.example") as client:
        assert client.get("/health/live").status_code == 400


def test_cross_origin_denied(client, config):
    response = client.post("/api/v1/projects", json=config, headers={"Origin": "https://evil.example"})
    assert response.status_code == 403


def test_validate(client, config):
    assert client.post("/api/v1/config/validate", json=config).json() == {"valid": True}
    assert client.post("/api/v1/config/validate", json={}).status_code == 422


def test_create_project(client, config, tmp_path, monkeypatch):
    monkeypatch.setattr(api, "project_root", lambda: tmp_path)

    def save(project_id, data):
        assert (tmp_path / str(project_id) / "CONTEXT.md").is_file()
        assert (tmp_path / str(project_id) / "AGENTS.md").is_file()
        return {"id": project_id, "config": data}

    monkeypatch.setattr(api.db, "create_project", save)
    response = client.post("/api/v1/projects", json=config, headers={"Origin": "http://localhost"})
    assert response.status_code == 201
    UUID(response.json()["id"])
    assert response.json()["config"] == config


def test_list_and_read(client, monkeypatch):
    monkeypatch.setattr(api.db, "list_projects", lambda limit, offset: [])
    monkeypatch.setattr(api.db, "get_project", lambda project_id: None)
    assert client.get("/api/v1/projects").json()["items"] == []
    assert client.get("/api/v1/projects/00000000-0000-0000-0000-000000000000").status_code == 404
    assert client.get("/api/v1/projects?limit=101").status_code == 422


PROJECT="00000000-0000-0000-0000-000000000001"
RUN="00000000-0000-0000-0000-000000000002"
SOCIAL=f"/api/v1/projects/{PROJECT}/captures/{RUN}/social"
APPROVALS=f"/api/v1/projects/{PROJECT}/social-approvals"


def test_social_review_legacy_and_terminal_guard(client, monkeypatch, config, tmp_path):
    job={"manifest":{},"status":"completed"}
    monkeypatch.setattr(api.jobs,"get",lambda *args:job)
    monkeypatch.setattr(api.db,"get_project",lambda *args:{"config":config})
    monkeypatch.setattr(api,"run_root",lambda *args:tmp_path)
    assert client.get(SOCIAL).json()=={"status":"unavailable","reason":"legacy_or_disabled","items":[],"total":0}
    assert client.get(SOCIAL+"?limit=21").status_code==422
    job["status"]="running"
    assert client.get(SOCIAL).status_code==409
    monkeypatch.setattr(api.jobs,"get",lambda *args:None)
    assert client.get(SOCIAL).status_code==404


def test_social_approval_confirmation_and_conflict(client, monkeypatch, config):
    grant={"sha256":"a"*64,"license":"CC0-1.0","attribution":"fixture"}
    payload={"expected":[],"approvals":[grant],"confirmed":True}
    calls=[]
    def save(pid,expected,approvals):
        calls.append((expected,approvals))
        return {"config":dict(config,assets={"social_original_approvals":approvals})}
    monkeypatch.setattr(api.db,"update_social_approvals",save)
    assert client.put(APPROVALS,json=dict(payload,confirmed=False)).status_code==422
    assert client.put(APPROVALS,json=payload,headers={"Origin":"https://evil.example"}).status_code==403
    assert calls==[]
    assert client.put(APPROVALS,json=payload).json()=={"approvals":[grant]}
    assert calls==[([], [grant])]
    def conflict(*args):
        raise RuntimeError("Approvals changed")
    monkeypatch.setattr(api.db,"update_social_approvals",conflict)
    assert client.put(APPROVALS,json=payload).status_code==409


def test_cached_social_kit_revoked_grant_blocks_download(client,monkeypatch,config,tmp_path):
    from site_transfer.server import social
    monkeypatch.setattr(api.jobs,"get",lambda *args:{"kit_status":"ready","manifest":{"social_discovery_manifest":"social-discovery.json"},"kit_info":{}})
    monkeypatch.setattr(api.db,"get_project",lambda *args:{"config":config})
    monkeypatch.setattr(api,"run_root",lambda *args:tmp_path)
    def denied(*args):
        raise ValueError("Original social asset approval missing")
    monkeypatch.setattr(social,"require_current_grants",denied)
    assert client.get(f"/api/v1/projects/{PROJECT}/captures/{RUN}/pipeline-kit").status_code==409
