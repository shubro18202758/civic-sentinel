"""Who and what a query is about. Every analytic query goes through the `eff` view rendered here, so two rules cannot be forgotten:
synthetic records are excluded unless explicitly asked for, and a department user only ever sees their department's categories."""

from __future__ import annotations

import datetime as dt
import re
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from zoneinfo import ZoneInfo

from . import config, db

DATA_SCOPES = ("live", "all", "synthetic")
_ID_RE = re.compile(r"^[a-z][a-z0-9_]*$")
TZ = ZoneInfo(config.TIMEZONE)


@dataclass(frozen=True)
class Scope:
    data: str = "live"  # live: real sources only | all: live + labelled demo set | synthetic: demo set only
    categories: tuple[str, ...] | None = None  # None = every category; a tuple restricts to these (department users)


_current: ContextVar[Scope] = ContextVar("civic_scope", default=Scope())  # noqa: B039 - Scope is a frozen dataclass


def current() -> Scope:
    return _current.get()


@contextmanager
def using(scope: Scope):
    token = _current.set(scope)
    try:
        yield scope
    finally:
        _current.reset(token)


async def job_scope() -> Scope:
    """Background analytics (alerts, topics, summaries, scheduled reports) run on live data unless an administrator opts a demo in."""
    return Scope(data="all" if await db.setting("analytics_include_synthetic", False) else "live")


_EFF = """
eff AS (
  SELECT * FROM (
    SELECT r.id, r.source_id, s.kind AS source_kind, COALESCE(r.published_at, r.ingested_at) AS published_at, r.ingested_at, r.synthetic, r.content_text, r.source_url,
           COALESCE(a.dedupe_cluster, r.id) AS cluster, a.is_duplicate, a.dedupe_method, COALESCE(rs.corrected->>'language', a.language) AS language, a.romanized, a.severity, a.content_type, a.summary_en, a.key_phrases, a.locations,
           a.sentiment_p, a.intent_p, a.relevance_p, a.review_reasons,
           COALESCE(rs.corrected->>'location_method', a.location_method) AS location_method,
           COALESCE(rs.corrected->>'issue_type', a.issue_type) AS issue_type,
           COALESCE(rs.review_status, 'pending') AS review_status,
           (COALESCE(a.relevant, false) OR COALESCE(rs.review_status, '') IN ('relevant', 'corrected'))
             AND COALESCE(rs.review_status, 'pending') NOT IN ('irrelevant', 'excluded')
             AND NOT COALESCE(rs.flags ?| array['duplicate', 'misleading', 'low_quality'], false) AS relevant,
           COALESCE(rs.corrected->>'primary_category', a.primary_category) AS category,
           array_remove(ARRAY[COALESCE(rs.corrected->>'primary_category', a.primary_category)]
             || ARRAY(SELECT c->>'category' FROM jsonb_array_elements(a.categories) c WHERE c->>'category' IS DISTINCT FROM a.primary_category), NULL) AS cats,
           COALESCE(rs.corrected->>'sentiment', a.sentiment) AS sentiment,
           COALESCE(rs.corrected->>'intent', a.intent) AS intent
    FROM records r JOIN sources s ON s.id=r.source_id JOIN analyses a ON a.record_id=r.id LEFT JOIN record_review_state rs ON rs.record_id=r.id
    WHERE r.deleted_at IS NULL {data}
  ) eff_inner {categories})
"""


def render_eff(s: Scope) -> str:
    data = {"live": "AND NOT r.synthetic", "synthetic": "AND r.synthetic", "all": ""}[s.data if s.data in DATA_SCOPES else "live"]
    cats = ""
    if s.categories is not None:
        safe = [c for c in s.categories if _ID_RE.fullmatch(c)]  # ids are validated by the taxonomy; re-checked because they are inlined
        cats = "WHERE cats && ARRAY[" + ",".join(f"'{c}'" for c in safe) + "]::text[]" if safe else "WHERE false"
    return _EFF.format(data=data, categories=cats)


class _Eff:
    """Formats to the view for the scope of the current context, so `f"WITH {EFF} SELECT ..."` is always scoped."""

    def __format__(self, spec: str) -> str:
        return render_eff(current())

    def __str__(self) -> str:
        return render_eff(current())


EFF = _Eff()


@dataclass(frozen=True)
class Window:
    start: dt.datetime
    end: dt.datetime
    days: float
    label: str

    def previous(self) -> Window:
        length = self.end - self.start
        return Window(self.start - length, self.start, self.days, "previous period")


def window_of(days: float = 7, end: dt.datetime | None = None) -> Window:
    end = end or dt.datetime.now(dt.timezone.utc)
    return Window(end - dt.timedelta(days=days), end, days, f"last {days:g} day{'' if days == 1 else 's'}")


def parse_window(days: float | None = None, date_from: str | None = None, date_to: str | None = None) -> Window:
    """A rolling window, or an explicit local-date range (inclusive of both dates). Raises ValueError on a malformed range."""
    if date_from or date_to:
        end_day = dt.date.fromisoformat(date_to) if date_to else dt.datetime.now(TZ).date()
        start_day = dt.date.fromisoformat(date_from) if date_from else end_day - dt.timedelta(days=(days or 7) - 1)
        if start_day > end_day:
            raise ValueError("date_from is after date_to")
        if (end_day - start_day).days > 3660:
            raise ValueError("date range is longer than ten years")
        start = dt.datetime.combine(start_day, dt.time.min, TZ)
        end = dt.datetime.combine(end_day + dt.timedelta(days=1), dt.time.min, TZ)
        length = (end - start).days
        return Window(start.astimezone(dt.timezone.utc), end.astimezone(dt.timezone.utc), length, f"{start_day.isoformat()} to {end_day.isoformat()}")
    if days is not None and not 0 < days <= 3660:
        raise ValueError("days must be between 1 and 3660")
    return window_of(days or 7)
