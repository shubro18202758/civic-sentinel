from __future__ import annotations
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
VAR_DIR = ROOT / "var"
WEB_DIR = ROOT / "web"
EVAL_DIR = ROOT / "eval"

def env(name: str, default: str) -> str:
    return os.environ.get(name, default)

DSN = env("CIVIC_DSN", "postgresql://civic:civic_rmc_2026@127.0.0.1:55433/civic")
DECIDER_URL = env("CIVIC_DECIDER_URL", "http://127.0.0.1:30003")
GENERATOR_URL = env("CIVIC_GENERATOR_URL", "http://127.0.0.1:30001")
GENERATOR_MODEL = env("CIVIC_GENERATOR_MODEL", "osint-argus-gemma4")
EMBED_URL = env("CIVIC_EMBED_URL", "http://127.0.0.1:30003")
API_HOST = env("CIVIC_API_HOST", "127.0.0.1")
API_PORT = int(env("CIVIC_API_PORT", "8900"))
JWT_SECRET = env("CIVIC_JWT_SECRET", "")  # generated into var/jwt.secret on first run when empty
JWT_TTL_S = int(env("CIVIC_JWT_TTL_S", str(12 * 3600)))
INGEST_EVERY_MIN = int(env("CIVIC_INGEST_EVERY_MIN", "10"))
ANALYZE_EVERY_MIN = int(env("CIVIC_ANALYZE_EVERY_MIN", "2"))
TRENDS_EVERY_MIN = int(env("CIVIC_TRENDS_EVERY_MIN", "10"))
SUMMARY_EVERY_MIN = int(env("CIVIC_SUMMARY_EVERY_MIN", "60"))
RETENTION_DAYS_DEFAULT = int(env("CIVIC_RETENTION_DAYS", "180"))
DECIDER_TIER_SCREEN = env("CIVIC_DECIDER_SCREEN_TIER", "flash")
DECIDER_TIER_LABEL = env("CIVIC_DECIDER_LABEL_TIER", "full")
ANALYZE_CONCURRENCY = int(env("CIVIC_ANALYZE_CONCURRENCY", "4"))
NEAR_DUP_COSINE = float(env("CIVIC_NEAR_DUP_COSINE", "0.88"))   # pplx-embed-v1: identical syndicated story scores 0.89-0.90, distinct articles on one event <= 0.85
USER_AGENT = env("CIVIC_USER_AGENT", "CivicSentinel/0.1 (RMC pilot; civic-feedback research; contact: rmc-it)")

CATEGORIES = {
    "roads_infrastructure": "Roads and infrastructure: potholes, damaged roads, footpaths, speed breakers, road works",
    "drainage_sewerage": "Drainage and sewerage: blocked drains, sewage overflow, gutter (gataar) smell, waterlogging",
    "waste_management": "Waste management: garbage (kachro) accumulation, missed collection, dustbins, dumping, sweeping",
    "water_supply": "Water supply: supply interruptions, low pressure, leakage, water quality, timing of supply (nal/paani)",
    "traffic_parking": "Traffic and parking: congestion, signal failures, illegal parking, encroachment on roads",
    "street_lighting": "Street lighting: non-functional street lights, dark streets, lights on by day",
    "public_health_sanitation": "Public health and sanitation: public toilets, cleanliness, mosquito breeding, stray animals, dengue/malaria",
    "parks_public_spaces": "Parks and public spaces: garden maintenance, damaged facilities, playgrounds, lakes, public halls",
    "other_civic": "Other civic issue handled by the municipal corporation: property tax, birth/death certificates, building permission, fire, markets, hawkers",
    "not_civic": "Not a civic-service matter at all (sport, films, personal life, national politics without a municipal service)",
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
