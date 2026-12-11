"""Versioned PostgreSQL schema and project registry."""
from uuid import UUID

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from .settings import database_options


def connect():
    return psycopg.connect(**database_options(), row_factory=dict_row)


def migrate():
    with connect() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(73102001)")
        conn.execute("CREATE TABLE IF NOT EXISTS studio_schema (version integer PRIMARY KEY)")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS projects (
                id uuid PRIMARY KEY,
                config jsonb NOT NULL,
                created_at timestamptz NOT NULL DEFAULT now()
            )
        """)
        conn.execute("INSERT INTO studio_schema (version) VALUES (1) ON CONFLICT DO NOTHING")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS capture_jobs (
                id uuid PRIMARY KEY,
                project_id uuid NOT NULL REFERENCES projects(id),
                status text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued','running','completed','partial','failed')),
                manifest jsonb NOT NULL DEFAULT '{}'::jsonb,
                error text,
                created_at timestamptz NOT NULL DEFAULT now(),
                updated_at timestamptz NOT NULL DEFAULT now()
            )
        """)
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS capture_active_project ON capture_jobs(project_id) WHERE status IN ('queued','running')")
        conn.execute("INSERT INTO studio_schema (version) VALUES (2) ON CONFLICT DO NOTHING")
        conn.execute("ALTER TABLE capture_jobs ADD COLUMN IF NOT EXISTS pipeline_enabled boolean NOT NULL DEFAULT false")
        conn.execute("ALTER TABLE capture_jobs ADD COLUMN IF NOT EXISTS cancel_requested boolean NOT NULL DEFAULT false")
        conn.execute("ALTER TABLE capture_jobs ADD COLUMN IF NOT EXISTS kit_status text NOT NULL DEFAULT 'not_requested'")
        conn.execute("ALTER TABLE capture_jobs ADD COLUMN IF NOT EXISTS kit_info jsonb NOT NULL DEFAULT '{}'::jsonb")
        conn.execute("INSERT INTO studio_schema (version) VALUES (3) ON CONFLICT DO NOTHING")
        if not conn.execute("SELECT version FROM studio_schema WHERE version=4").fetchone():
            from .lifecycle_schema import upgrade
            upgrade(conn)
            conn.execute("INSERT INTO studio_schema (version) VALUES (4)")
        if not conn.execute("SELECT version FROM studio_schema WHERE version=5").fetchone():
            conn.execute("""ALTER TABLE capture_jobs ADD COLUMN capture_mode text NOT NULL DEFAULT 'full'
                CHECK (capture_mode IN ('full','cookie_only') AND
                       NOT (capture_mode='cookie_only' AND pipeline_enabled))""")
            conn.execute("INSERT INTO studio_schema (version) VALUES (5)")


def create_project(project_id: UUID, config: dict) -> dict:
    with connect() as conn:
        return conn.execute(
            "INSERT INTO projects (id, config) VALUES (%s, %s) RETURNING id, config, created_at",
            (project_id, Jsonb(config)),
        ).fetchone()


def get_project(project_id: UUID) -> dict | None:
    with connect() as conn:
        return conn.execute("SELECT id, config, created_at FROM projects WHERE id = %s", (project_id,)).fetchone()


def list_projects(limit: int, offset: int) -> list[dict]:
    with connect() as conn:
        return conn.execute(
            "SELECT id, config, created_at FROM projects ORDER BY created_at DESC, id DESC LIMIT %s OFFSET %s",
            (limit, offset),
        ).fetchall()


def ready() -> bool:
    with connect() as conn:
        return conn.execute("SELECT version FROM studio_schema WHERE version = 5").fetchone() is not None


def update_social_approvals(project_id, expected, approvals):
    """Update only approval metadata, with optimistic concurrency and a project lock."""
    from site_transfer.config import validate_config
    with connect() as conn:
        item=conn.execute("SELECT id,config,created_at FROM projects WHERE id=%s FOR UPDATE",
                          (project_id,)).fetchone()
        if item is None:
            return None
        config=item["config"]
        current=config.get("assets",{}).get("social_original_approvals",[])
        if current!=expected:
            raise RuntimeError("Approvals changed; refresh before editing")
        active=conn.execute("""SELECT id FROM capture_jobs WHERE project_id=%s AND
            (status IN ('queued','running') OR kit_status IN ('pending','building')) LIMIT 1""",
            (project_id,)).fetchone()
        if active:
            raise RuntimeError("Finish active capture or kit before editing approvals")
        config=dict(config)
        config["assets"]=dict(config.get("assets",{}),social_original_approvals=approvals)
        validate_config(config)
        return conn.execute("UPDATE projects SET config=%s WHERE id=%s RETURNING id,config,created_at",
                            (Jsonb(config),project_id)).fetchone()
