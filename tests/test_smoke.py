"""Smoke tests that need no model services: normalisation, script detection, gazetteer matching, macro-F1, RBAC ranks."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from civic import nlp, config
from civic.auth import ROLE_RANK, hash_password, verify_password
from scripts.eval import macro_f1


def test_normalize_strips_handles_and_urls():
    t = nlp.normalize("@someone see https://x.com/abc kachrooooo everywhere!!!")
    assert "@[user]" in t and "https://" not in t and "kachroo" in t and "kachrooo" not in t


def test_script_detection():
    assert nlp.script_of("કાલાવડ રોડ પર કચરો")[0] == "gujarati"
    assert nlp.script_of("राजकोट में पानी नहीं")[0] == "devanagari"
    assert nlp.script_of("water problem in mavdi")[0] == "latin"
    assert nlp.script_of("કાલાવડ રોડ RMC please fix the garbage problem")[0] == "mixed"


def test_ward_regex():
    assert nlp.WARD_RE.search("ward no. 12 me light band").group(1) == "12"
    assert nlp.WARD_RE.search("વોર્ડ ૭ માં ગટર").group(1).translate(nlp.GUJ_DIGITS) == "7"


def test_macro_f1():
    pairs = [("a", "a"), ("b", "b"), ("a", "b"), ("c", "c")]
    assert 0.7 < macro_f1(pairs, {"a", "b", "c"}) < 0.9


def test_password_roundtrip():
    h = hash_password("s3cret")
    assert verify_password("s3cret", h) and not verify_password("nope", h)


def test_roles_cover_prd_model():
    assert set(config.ROLES) == set(ROLE_RANK) and ROLE_RANK["admin"] > ROLE_RANK["analyst"] > ROLE_RANK["viewer"]


def test_departments_cover_every_civic_category():
    mapped = {c for cats in config.DEPARTMENTS.values() for c in cats}
    assert mapped == set(config.CATEGORIES) - {"not_civic"}


def test_gazetteer_file_if_present():
    p = Path(__file__).resolve().parent.parent / "data" / "gazetteer_rajkot.json"
    if p.exists():
        g = json.loads(p.read_text())
        assert len(g) > 40 and all("id" in e and "kind" in e for e in g)
