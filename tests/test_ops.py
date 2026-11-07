"""Start-up behaviour, scheduled jobs, email delivery, and backup and restore on a real database container."""

from __future__ import annotations

import shutil
import subprocess

import pytest
from conftest import login, run

from civic import api, config, db, notify, ops


def test_production_refuses_to_start_on_unsafe_defaults(monkeypatch):
    monkeypatch.setattr(config, "IS_PROD", True)
    monkeypatch.setattr(config, "DSN", config.DEV_DSN)
    monkeypatch.setattr(config, "DEMO_USERS", True)

    async def start():
        async with api.app.router.lifespan_context(api.app):
            pass

    with pytest.raises(RuntimeError, match="Refusing to start"):
        run(start())


def test_every_scheduled_job_is_registered(fresh, monkeypatch):
    monkeypatch.setattr(config, "SCHEDULER", True)
    seen: list[str] = []

    async def start():
        async with api.app.router.lifespan_context(api.app):
            seen.extend(j.id for j in api.scheduler.get_jobs())

    run(start())
    assert {"ingest", "analyze", "trends", "summaries", "retention", "heartbeat", "report-daily", "report-weekly", "report-monthly", "backup"} <= set(seen)


def test_email_delivery_carries_no_source_text(fresh, monkeypatch):
    sent = []

    class FakeSMTP:
        def __init__(self, host, port, timeout):
            self.host = host

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def starttls(self):
            pass

        def login(self, user, password):
            pass

        def send_message(self, msg):
            sent.append(msg)

    monkeypatch.setattr(notify.smtplib, "SMTP", FakeSMTP)
    monkeypatch.setattr(config, "SMTP_HOST", "mail.example.org")
    admin = login("admin")
    assert admin.put("/api/admin/notifications", json={"enabled": True, "email_to": ["ops@example.org"]}).status_code == 200
    assert admin.post("/api/admin/notifications/test").json()["sent"] == 1
    assert sent[0]["To"] == "ops@example.org" and "not a representative poll" in sent[0].get_content()
    assert run(db.fetchval("SELECT count(*) FROM notifications WHERE channel='email' AND status='sent'")) == 1


def _container_available() -> bool:
    if not shutil.which("docker"):
        return False
    return subprocess.run(["docker", "exec", config.PG_CONTAINER, "pg_isready"], capture_output=True).returncode == 0


@pytest.mark.skipif(not _container_available(), reason="needs the database container")
def test_backup_then_restore_drill_round_trip(admin, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "BACKUP_DIR", tmp_path)
    monkeypatch.setattr(config, "BACKUP_KEEP", 1)
    first = admin.post("/api/admin/backups/run").json()
    assert first["ok"] and (tmp_path / first["file"]).exists() and first["counts"]["users"] == 5
    assert admin.get("/api/admin/backups").json()["last_backup"]["file"] == first["file"]
    drill = admin.post("/api/admin/backups/drill").json()
    assert drill["ok"] is True and drill["restored"]["users"] == 5 and drill["mismatches"] == {}
    leftovers = subprocess.run(
        ["docker", "exec", config.PG_CONTAINER, "psql", "-U", config.PG_ADMIN_USER, "-d", config.PG_ADMIN_USER, "-Atc", "SELECT count(*) FROM pg_database WHERE datname LIKE 'civic_restore_drill%'"],
        capture_output=True,
        text=True,
    ).stdout.strip()
    assert leftovers == "0", "the throw-away database is dropped"
    assert run(ops.restore_drill("../../etc/passwd"))["ok"] is False, "a path outside the backup folder is refused"
