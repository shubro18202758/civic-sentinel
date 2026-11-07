"""Alert delivery beyond the dashboard (PRD FR-09): a webhook and/or email, off until an administrator configures them. Messages carry
the alert's condition and a link, never source text, so personal data does not spread through mail systems."""

from __future__ import annotations

import asyncio
import logging
import smtplib
from email.message import EmailMessage
from urllib.parse import urlparse

import httpx

from . import config, db
from .ingest import is_public_url

log = logging.getLogger("civic.notify")
DEFAULTS = {"enabled": False, "min_severity": "medium", "webhook_url": "", "email_to": [], "kinds": [], "max_per_run": 10}
RANK = {"low": 0, "medium": 1, "high": 2}
TRANSPORT: httpx.AsyncBaseTransport | None = None  # tests inject a mock transport here


async def settings_doc() -> dict:
    return DEFAULTS | dict(await db.setting("notifications", {}) or {})


def validate(doc: dict) -> dict:
    out = DEFAULTS | {k: v for k, v in doc.items() if k in DEFAULTS}
    if out["min_severity"] not in RANK:
        raise ValueError("min_severity must be low, medium or high")
    if out["webhook_url"] and not str(out["webhook_url"]).lower().startswith(("http://", "https://")):
        raise ValueError("webhook_url must be an http(s) URL")
    if not isinstance(out["email_to"], list) or not all(isinstance(x, str) and "@" in x for x in out["email_to"]):
        raise ValueError("email_to must be a list of addresses")
    if out["email_to"] and not config.SMTP_HOST:
        raise ValueError("email needs CIVIC_SMTP_HOST in the server environment")
    out["max_per_run"] = max(1, min(100, int(out["max_per_run"])))
    return out


def _body(a: dict) -> str:
    link = config.env("CIVIC_PUBLIC_URL", "")
    return (
        f"{a['severity'].upper()} alert: {a['title']}\n\nCondition: {a['condition']}\nWindow: {a['window_from']} to {a['window_to']}\n"
        f"Category: {a.get('category') or '-'}  Area: {a.get('area') or '-'}  Department: {a.get('department') or '-'}\nConfidence: {a.get('confidence')}\n"
        f"Supporting records: {len(a.get('evidence_ids') or [])}\n{(link + '/#alerts') if link else ''}\n\n"
        "This is a signal for human verification, not a finding that a service failed. Online feedback is not a representative poll."
    )


def _send_email(to: list[str], subject: str, body: str) -> None:
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = config.SMTP_FROM, ", ".join(to), subject
    msg.set_content(body)
    with smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORT, timeout=20) as s:
        s.starttls()
        if config.SMTP_USER:
            s.login(config.SMTP_USER, config.SMTP_PASSWORD)
        s.send_message(msg)


def _short_error(e: Exception) -> str:
    """Webhook URLs often hold a secret, and httpx errors repeat the URL, so only the kind of failure is kept."""
    if isinstance(e, httpx.HTTPStatusError):
        return f"HTTP {e.response.status_code}"
    return type(e).__name__


async def _deliver(a: dict, cfg: dict) -> int:
    sent = 0
    if cfg["webhook_url"]:
        status, error = "sent", None
        host = urlparse(cfg["webhook_url"]).hostname or "?"
        try:
            if not await is_public_url(cfg["webhook_url"]):
                raise ValueError("address refused: not a public http(s) address")
            async with httpx.AsyncClient(timeout=15, transport=TRANSPORT) as c:
                payload = {k: a.get(k) for k in ("id", "kind", "severity", "title", "condition", "category", "area", "department", "confidence")} | {
                    "text": f"{a['severity'].upper()}: {a['title']}. {a['condition']}"
                }
                r = await c.post(cfg["webhook_url"], json=payload)
                r.raise_for_status()
            sent += 1
        except httpx.HTTPError as e:
            status, error = "failed", _short_error(e)
            log.warning("webhook to %s for alert %s failed: %s", host, a.get("id"), error)
        except ValueError as e:
            status, error = "failed", str(e)
            log.warning("webhook to %s for alert %s refused", host, a.get("id"))
        await db.execute("INSERT INTO notifications(alert_id, channel, target, status, error) VALUES ($1,'webhook',$2,$3,$4)", a.get("id"), host, status, error)
    if cfg["email_to"]:
        status, error = "sent", None
        try:
            await asyncio.to_thread(_send_email, cfg["email_to"], f"[Civic Sentinel] {a['severity'].upper()}: {a['title']}"[:180], _body(a))
            sent += 1
        except (OSError, smtplib.SMTPException) as e:
            status, error = "failed", str(e)[:200]
            log.warning("email for alert %s failed: %s", a.get("id"), e)
        await db.execute("INSERT INTO notifications(alert_id, channel, target, status, error) VALUES ($1,'email',$2,$3,$4)", a.get("id"), ",".join(cfg["email_to"])[:200], status, error)
    return sent


async def dispatch(alert_ids: list[int]) -> int:
    """The most severe first, so that a run with many alerts cannot crowd a serious one out of the per-run cap."""
    cfg = await settings_doc()
    if not cfg["enabled"] or not (cfg["webhook_url"] or cfg["email_to"]):
        return 0
    rows = await db.fetch("SELECT * FROM alerts WHERE id = ANY($1::bigint[]) ORDER BY id", alert_ids)
    wanted = [dict(r) for r in rows if RANK.get(r["severity"], 0) >= RANK[cfg["min_severity"]] and (not cfg["kinds"] or r["kind"] in cfg["kinds"])]
    wanted.sort(key=lambda a: -RANK.get(a["severity"], 0))
    if len(wanted) > cfg["max_per_run"]:
        log.warning("%d alerts over the per-run delivery cap of %d were not sent", len(wanted) - cfg["max_per_run"], cfg["max_per_run"])
    sent = 0
    for a in wanted[: cfg["max_per_run"]]:
        sent += await _deliver(a, cfg)
    return sent


async def send_test() -> dict:
    cfg = await settings_doc()
    if not (cfg["webhook_url"] or cfg["email_to"]):
        return {"sent": 0, "detail": "no webhook or email configured"}
    fake = {
        "id": None,
        "kind": "test",
        "severity": "low",
        "title": "Civic Sentinel test notification",
        "condition": "Sent from Administration to check delivery.",
        "window_from": None,
        "window_to": None,
        "evidence_ids": [],
        "confidence": None,
    }
    return {"sent": await _deliver(fake, cfg)}
