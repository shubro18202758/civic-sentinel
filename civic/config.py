"""Configuration. Everything is an environment variable (optionally from a git-ignored `.env`); see docs/CONFIGURATION in
docs/DEPLOYMENT.md. Defaults suit the single-machine pilot; `CIVIC_ENV=production` refuses to start on demo credentials."""

from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
VAR_DIR = ROOT / "var"
WEB_DIR = ROOT / "web"
EVAL_DIR = ROOT / "eval"


def _load_dotenv(path: Path = ROOT / ".env") -> None:
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip("'\""))


_load_dotenv()


def env(name: str, default: str) -> str:
    return os.environ.get(name, default)


ENV = env("CIVIC_ENV", "pilot")  # pilot | production
IS_PROD = ENV == "production"
DEV_DSN = "postgresql://civic:civic_rmc_2026@127.0.0.1:55433/civic"
DSN = env("CIVIC_DSN", DEV_DSN)
DECIDER_URL = env("CIVIC_DECIDER_URL", "http://127.0.0.1:30003")
GENERATOR_URL = env("CIVIC_GENERATOR_URL", "http://127.0.0.1:30001")
GENERATOR_MODEL = env("CIVIC_GENERATOR_MODEL", "osint-argus-gemma4")
EMBED_URL = env("CIVIC_EMBED_URL", "http://127.0.0.1:30003")
API_HOST = env("CIVIC_API_HOST", "127.0.0.1")
API_PORT = int(env("CIVIC_API_PORT", "8900"))
JWT_SECRET = env("CIVIC_JWT_SECRET", "")  # generated into var/jwt.secret on first run when empty
JWT_TTL_S = int(env("CIVIC_JWT_TTL_S", str(12 * 3600)))
DEMO_USERS = env("CIVIC_DEMO_USERS", "0" if IS_PROD else "1") == "1"
PUBLIC_DOCS = env("CIVIC_PUBLIC_DOCS", "0" if IS_PROD else "1") == "1"
SCHEDULER = env("CIVIC_SCHEDULER", "1") == "1"
INGEST_EVERY_MIN = int(env("CIVIC_INGEST_EVERY_MIN", "10"))
ANALYZE_EVERY_MIN = int(env("CIVIC_ANALYZE_EVERY_MIN", "2"))
TRENDS_EVERY_MIN = int(env("CIVIC_TRENDS_EVERY_MIN", "10"))
SUMMARY_EVERY_MIN = int(env("CIVIC_SUMMARY_EVERY_MIN", "60"))
TIMEZONE = env("CIVIC_TIMEZONE", "Asia/Kolkata")
REPORT_DAILY_HOUR = int(env("CIVIC_REPORT_DAILY_HOUR", "6"))  # local time; weekly on Monday, monthly on the 1st
RETENTION_DAYS_DEFAULT = int(env("CIVIC_RETENTION_DAYS", "180"))
DECIDER_TIER_SCREEN = env("CIVIC_DECIDER_SCREEN_TIER", "flash")
DECIDER_TIER_LABEL = env("CIVIC_DECIDER_LABEL_TIER", "full")
ANALYZE_CONCURRENCY = int(env("CIVIC_ANALYZE_CONCURRENCY", "4"))
# pplx-embed-v1 cosine, measured on civic records: identical syndicated story 0.89-0.90, distinct articles on one event <= 0.85.
NEAR_DUP_COSINE = float(env("CIVIC_NEAR_DUP_COSINE", "0.88"))
USER_AGENT = env("CIVIC_USER_AGENT", "CivicSentinel/1.0 (RMC pilot; civic-feedback research; contact: rmc-it)")
ALLOW_PRIVATE_FEEDS = env("CIVIC_ALLOW_PRIVATE_FEEDS", "0") == "1"
MAX_UPLOAD_MB = int(env("CIVIC_MAX_UPLOAD_MB", "50"))
TILE_URL = env("CIVIC_TILE_URL", "https://tile.openstreetmap.org/{z}/{x}/{y}.png")  # empty = no base map (restricted deployments)
TILE_ATTRIBUTION = env("CIVIC_TILE_ATTRIBUTION", "&copy; OpenStreetMap contributors")
LOG_JSON = env("CIVIC_LOG_JSON", "1") == "1"
LOG_FILE = env("CIVIC_LOG_FILE", str(VAR_DIR / "api.log"))
TRUSTED_PROXIES = env("CIVIC_TRUSTED_PROXIES", "127.0.0.1")  # whose X-Forwarded-For to believe, so that sign-in throttling sees real client addresses
METRICS_TOKEN = env("CIVIC_METRICS_TOKEN", "")  # optional bearer for Prometheus scraping
BACKUP_DIR = Path(env("CIVIC_BACKUP_DIR", str(VAR_DIR / "backups")))
BACKUP_KEEP = int(env("CIVIC_BACKUP_KEEP", "14"))
PG_CONTAINER = env("CIVIC_PG_CONTAINER", "argus-sandbox-db")  # empty = pg_dump / psql from PATH
PG_ADMIN_USER = env("CIVIC_PG_ADMIN_USER", "polyoculus")  # role allowed to CREATE DATABASE for the restore drill
SMTP_HOST = env("CIVIC_SMTP_HOST", "")
SMTP_PORT = int(env("CIVIC_SMTP_PORT", "587"))
SMTP_USER = env("CIVIC_SMTP_USER", "")
SMTP_PASSWORD = env("CIVIC_SMTP_PASSWORD", "")
SMTP_FROM = env("CIVIC_SMTP_FROM", "civic-sentinel@localhost")


def production_problems() -> list[str]:
    """Reasons a production start must be refused. Empty in a correctly configured deployment."""
    problems = []
    if DSN == DEV_DSN:
        problems.append("CIVIC_DSN still uses the development password")
    if DEMO_USERS:
        problems.append("CIVIC_DEMO_USERS must be 0 (demo accounts have published passwords)")
    if not JWT_SECRET:
        problems.append("CIVIC_JWT_SECRET must be set from the secret store")
    if API_HOST not in ("127.0.0.1", "::1", "localhost") and not env("CIVIC_TLS_TERMINATED", ""):
        problems.append("binding beyond loopback needs TLS at a reverse proxy; set CIVIC_TLS_TERMINATED=1 once it is in place")
    return problems


# --- default taxonomy (administrators override it through /api/admin/taxonomy; see civic/taxonomy.py) ------------------
CATEGORIES = {
    "roads_infrastructure": "Roads and infrastructure: potholes, damaged roads, footpaths, speed breakers, road works",
    "drainage_sewerage": "Drainage and sewerage: blocked drains, sewage overflow, gutter (gataar) smell, waterlogging",
    "waste_management": "Waste management: garbage (kachro) accumulation, missed collection, dustbins, dumping, sweeping, waste processing",
    "water_supply": "Water supply: supply interruptions, low pressure, leakage, water quality, timing of supply (nal/paani), dams and water sources for the city",
    "traffic_parking": "Traffic and parking: congestion, signal failures, illegal parking, encroachment on roads, road accidents and traffic management",
    "street_lighting": "Street lighting: non-functional street lights, dark streets, lights on by day",
    "public_health_sanitation": "Public health and sanitation: public toilets, cleanliness, mosquito breeding, stray animals, dengue/malaria and disease outbreaks, food safety inspections",
    "parks_public_spaces": "Parks and public spaces: garden maintenance, damaged facilities, playgrounds, lakes, public halls",
    "other_civic": "Other civic matter handled by the municipal corporation: property tax and fees, birth/death certificates, building permission and town planning, municipal housing, demolition of encroachments, fire safety and fire incidents, markets and hawkers, city buses, the corporation's budget and projects, conduct of its officials, its online services and public events",
    "not_civic": "Not a civic-service matter at all: sport, films, shopping and personal life, crime with no municipal angle, weather reports, party politics and election results, job vacancies and staff pay at the corporation, or events in other cities",
}
ISSUE_TYPES = {
    "roads_infrastructure": {
        "pothole": "Pothole or crater",
        "damaged_road": "Damaged or broken road surface",
        "footpath": "Footpath or pavement",
        "road_works": "Road construction, resurfacing or digging",
        "speed_breaker": "Speed breaker",
        "other": "Another road issue",
    },
    "drainage_sewerage": {
        "blocked_drain": "Blocked or choked drain",
        "sewage_overflow": "Sewage overflow",
        "waterlogging": "Waterlogging after rain",
        "drain_smell": "Smell from a gutter",
        "open_manhole": "Open or broken manhole",
        "drain_works": "Drainage construction or sewage plant",
        "other": "Another drainage issue",
    },
    "waste_management": {
        "garbage_accumulation": "Garbage piling up",
        "missed_collection": "Collection vehicle missed or irregular",
        "dustbin": "Dustbin missing or overflowing",
        "illegal_dumping": "Illegal dumping or burning",
        "street_sweeping": "Street sweeping",
        "waste_processing": "Waste processing, recycling or waste-to-energy",
        "other": "Another waste issue",
    },
    "water_supply": {
        "supply_interruption": "No supply, water cut, shortage or restored supply",
        "low_pressure": "Low pressure",
        "leakage": "Leaking pipeline",
        "water_quality": "Dirty or contaminated water",
        "supply_timing": "Timing or schedule of supply",
        "water_source_infrastructure": "Dams, treatment plants, new pipelines or water conservation",
        "other": "Another water issue",
    },
    "traffic_parking": {
        "congestion": "Traffic congestion",
        "signal_failure": "Traffic signal failure",
        "illegal_parking": "Illegal parking",
        "encroachment": "Encroachment on a road",
        "road_safety": "Road accident or road safety",
        "traffic_management": "Traffic management systems or plans",
        "other": "Another traffic issue",
    },
    "street_lighting": {
        "light_not_working": "Street light not working",
        "dark_street": "Dark street or area",
        "lights_on_daytime": "Lights on during the day",
        "pole_hazard": "Dangerous pole or wiring",
        "other": "Another lighting issue",
    },
    "public_health_sanitation": {
        "public_toilet": "Public toilets",
        "public_cleanliness": "Public cleanliness",
        "mosquito_breeding": "Mosquito breeding, dengue or malaria control",
        "stray_animals": "Stray animals or cattle",
        "disease_outbreak": "Disease outbreak",
        "food_safety": "Food safety or adulteration",
        "other": "Another health issue",
    },
    "parks_public_spaces": {
        "garden_maintenance": "Garden maintenance or development",
        "damaged_facility": "Damaged equipment or facility",
        "playground": "Playground",
        "lake_water_body": "Lake or water body",
        "public_hall": "Public hall or community space",
        "other": "Another public-space issue",
    },
    "other_civic": {
        "taxes_fees": "Property tax, water tax, vehicle tax or other fees",
        "certificates": "Birth, death or other certificates and documents",
        "building_town_planning": "Building permission or town planning",
        "housing": "Municipal housing schemes",
        "demolition_encroachment": "Demolition or removal of encroachments",
        "fire_safety": "Fire safety or a fire incident",
        "market_hawkers": "Markets and hawkers",
        "public_transport": "City buses and public transport",
        "staff_conduct": "Conduct or corruption of officials",
        "online_service": "Online services, helplines and grievance systems",
        "budget_project": "Budget, funding or a development project",
        "public_event": "A public event run by the corporation",
        "other": "Another civic matter",
    },
}
CONTENT_TYPES = {
    "first_person_report": "The writer reports something they or their neighbourhood experienced",
    "news_report": "Third-person journalism or a news headline",
    "official_notice": "An announcement, notice or promotional item from the municipal corporation or another authority",
    "opinion_discussion": "Opinion or general discussion",
    "question": "A question or a request for information or recommendations",
    "other": "Advertisement, entertainment or anything else",
}
INTENTS = {
    "complaint": "A complaint: the writer reports a problem or failure and wants it fixed",
    "suggestion": "A suggestion or proposal for how a service could be improved",
    "appreciation": "Appreciation or praise for work done or a service that works",
    "question": "A question or request for information (when, where, whom to contact, is it true)",
    "general": "General discussion, news reporting or a third-person informational post",
    "other": "None of the above / unclear",
}
SENTIMENTS = {
    "positive": "Positive about the service or situation",
    "negative": "Negative, critical, angry or frustrated (including sarcasm whose real meaning is critical)",
    "neutral": "Neutral, factual, informational",
    "mixed": "Both positive and negative elements",
    "uncertain": "Cannot tell",
}
LANGUAGES = {
    "gu": "Gujarati (in Gujarati script or written in Latin letters)",
    "hi": "Hindi (in Devanagari or written in Latin letters)",
    "en": "English",
    "mixed": "Code-mixed: substantial mix of two or more of Gujarati, Hindi and English",
    "unknown": "Unknown or another language",
}
SEVERITY_LEVELS = [
    "no service impact described",
    "minor inconvenience or cosmetic issue",
    "moderate: a service is degraded for a street or group of residents",
    "serious: a service is out for a locality, or there is a safety/health hazard",
    "critical: injury, disease outbreak risk, flooding, or a whole-ward outage described",
]
DEPARTMENTS = {
    "Roads & Buildings": ["roads_infrastructure"],
    "Drainage": ["drainage_sewerage"],
    "Solid Waste Management": ["waste_management"],
    "Water Works": ["water_supply"],
    "Traffic & Town Planning": ["traffic_parking"],
    "Street Light": ["street_lighting"],
    "Health & Sanitation": ["public_health_sanitation"],
    "Gardens & Public Spaces": ["parks_public_spaces"],
    "General Administration": ["other_civic"],
}
ROLES = ("admin", "municipal_admin", "department_user", "analyst", "viewer")
REVIEW_STATUSES = ("pending", "relevant", "irrelevant", "needs_verification", "corrected", "excluded")
REVIEW_FLAGS = ("duplicate", "misleading", "low_quality")
