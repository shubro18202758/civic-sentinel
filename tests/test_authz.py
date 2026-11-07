"""PRD 4.1 and 14.1: permissions are enforced by the backend, on every route, for every role. The route table is walked, so a new route
without a permission fails this test rather than shipping unprotected."""

from __future__ import annotations

import re
import time

import jwt
import pytest
from conftest import Api, add_records, login, run

from civic import auth, config, db
from civic.api import app

PUBLIC = {("POST", "/api/auth/login"), ("GET", "/api/meta"), ("GET", "/api/health"), ("GET", "/api/docs"), ("GET", "/api/docs/oauth2-redirect"), ("GET", "/api/openapi.json")}
SESSION_ONLY = {("GET", "/api/me"), ("POST", "/api/auth/change-password")}
SELF_GUARDED = {("GET", "/api/metrics")}  # administrator session or metrics bearer, checked in the handler
ROLE_USERS = {"viewer": "viewer", "department_user": "dept_roads", "analyst": "analyst", "municipal_admin": "muni", "admin": "admin"}


def _routes():
    for route in app.routes:
        path = getattr(route, "path", "")
        if not path.startswith("/api/") or not hasattr(route, "dependant"):
            continue
        for method in route.methods - {"HEAD", "OPTIONS"}:
            yield method, path, route


def _permission(route) -> str | None:
    for dep in route.dependant.dependencies:
        p = getattr(dep.call, "permission", None)
        if p:
            return p
    return None


def _concrete(path: str) -> str:
    return re.sub(r"\{(rid|aid|cluster|record_id)\}", "1", re.sub(r"\{(\w+)\}", "x", path)) if "{" in path else path


def test_every_route_declares_a_permission():
    missing = [(m, p) for m, p, r in _routes() if (m, p) not in PUBLIC | SESSION_ONLY | SELF_GUARDED and _permission(r) is None]
    assert not missing, f"routes without a permission: {missing}"


def test_anonymous_requests_are_refused_everywhere(fresh):
    client = Api()
    for method, path, _ in _routes():
        if (method, path) in PUBLIC:
            continue
        r = client.request(method, _concrete(path), json={} if method != "GET" else None)
        assert r.status_code == 401, f"{method} {path} gave {r.status_code} without a token"


def test_roles_outside_a_permission_are_refused_everywhere(fresh):
    tokens = {role: login(u) for role, u in ROLE_USERS.items()}
    checked = 0
    for method, path, route in _routes():
        perm = _permission(route)
        if perm is None:
            continue
        for role, client in tokens.items():
            if role in auth.PERMISSIONS[perm]:
                continue
            r = client.request(method, _concrete(path), json={} if method != "GET" else None)
            assert r.status_code == 403, f"{role} on {method} {path} gave {r.status_code}"
            checked += 1
    assert checked > 100


def test_metrics_endpoint_needs_admin_or_token(fresh):
    assert login("viewer").get("/api/metrics").status_code == 403
    assert login("admin").get("/api/metrics").status_code == 200


@pytest.fixture()
def world(fresh):
    ids = add_records(
        [
            {"text": "Big pothole on Kalawad Road near the mall, please fix it"},
            {"text": "Garbage is piling up near Raiya Road for three days, please clean"},
            {"text": "No water supply in Mavdi since morning"},
            {"text": "This is about a cricket match in the city stadium"},
        ]
    )
    return dict(zip(("road", "waste", "water", "other"), ids))


def test_department_user_is_scoped_in_every_read(world):
    dept = login("dept_roads")
    items = dept.get("/api/records?size=50").json()["items"]
    assert {i["id"] for i in items} == {world["road"]}
    assert dept.get(f"/api/records/{world['waste']}").status_code == 404
    assert dept.get(f"/api/records/{world['road']}").status_code == 200
    ov = dept.get("/api/overview?days=7").json()
    assert ov["totals"]["relevant"] == 1 and {c["category"] for c in ov["categories"]} == {"roads_infrastructure"}
    assert [d["department"] for d in dept.get("/api/departments?days=7").json()] == ["Roads & Buildings"]
    assert all(a["name"] != "Raiya Road" for a in dept.get("/api/geo?days=7").json()["areas"])
    trends = dept.get("/api/trends?days=28").json()
    assert set(trends["daily"]) <= {"roads_infrastructure"}
    csv_text = dept.get("/api/export/records.csv").text
    assert "Kalawad" in csv_text and "Garbage" not in csv_text
    assert all(i["id"] == world["road"] for i in dept.get("/api/search?q=road").json()["items"])


def test_department_user_without_department_sees_nothing(world):
    admin = login("admin")
    assert admin.post("/api/admin/users", json={"username": "lost", "password": "a-long-enough-pass", "role": "viewer"}).status_code == 200
    run(db.execute("UPDATE users SET role='department_user', must_change_password=FALSE WHERE username='lost'"))
    r = Api().post("/api/auth/login", json={"username": "lost", "password": "a-long-enough-pass"})
    client = Api(r.json()["token"])
    assert client.get("/api/records").json()["total"] == 0
    assert client.get("/api/overview?days=7").json()["totals"]["analyzed"] == 0
    assert client.get("/api/departments?days=7").json() == []


def test_viewer_gets_dashboards_but_no_source_text(world):
    viewer = login("viewer")
    assert viewer.get("/api/records").status_code == 403
    assert viewer.get(f"/api/records/{world['road']}").status_code == 403
    assert viewer.get("/api/search?q=road").status_code == 403
    assert viewer.get("/api/export/records.csv").status_code == 403
    assert viewer.get("/api/overview?days=7").status_code == 200
    for d in viewer.get("/api/departments?days=7").json():
        assert all(r["content_text"] is None for r in d["representative"])
        assert all(r["content_text"] is None for r in d["uncertain"])


def test_tampered_expired_and_foreign_tokens_are_refused(fresh):
    good = login("viewer").token
    assert Api(good[:-3] + "abc").get("/api/me").status_code == 401
    expired = jwt.encode({"sub": "viewer", "iat": 1, "exp": 2}, auth._secret(), algorithm="HS256")
    assert Api(expired).get("/api/me").status_code == 401
    foreign = jwt.encode({"sub": "admin", "iat": 9999999999, "exp": 9999999999}, "someone-elses-secret-key-long-enough", algorithm="HS256")
    assert Api(foreign).get("/api/admin/users").status_code == 401
    none_alg = jwt.encode({"sub": "admin", "exp": 9999999999}, "", algorithm="none")
    assert Api(none_alg).get("/api/admin/users").status_code == 401


def test_role_in_token_is_not_trusted(fresh):
    forged = jwt.encode({"sub": "viewer", "role": "admin", "iat": int(time.time()), "exp": 9999999999}, auth._secret(), algorithm="HS256")
    assert Api(forged).get("/api/admin/users").status_code == 403


def test_disabling_a_user_ends_their_session(fresh):
    admin, analyst = login("admin"), login("analyst")
    assert analyst.get("/api/me").status_code == 200
    assert admin.put("/api/admin/users/analyst", json={"disabled": True}).status_code == 200
    assert analyst.get("/api/me").status_code == 401
    assert Api().post("/api/auth/login", json={"username": "analyst", "password": "analyst123"}).status_code == 401


def test_password_change_ends_old_sessions_and_enforces_policy(fresh):
    analyst = login("analyst")
    assert analyst.post("/api/auth/change-password", json={"current_password": "wrong", "new_password": "a-long-new-password"}).status_code == 403
    assert analyst.post("/api/auth/change-password", json={"current_password": "analyst123", "new_password": "short"}).status_code == 422
    assert analyst.post("/api/auth/change-password", json={"current_password": "analyst123", "new_password": "analyst-is-my-name"}).status_code == 422
    run(db.execute("UPDATE users SET password_changed_at = now() - interval '1 hour' WHERE username='analyst'"))
    assert analyst.post("/api/auth/change-password", json={"current_password": "analyst123", "new_password": "a-long-new-password"}).status_code == 200
    run(db.execute("UPDATE users SET password_changed_at = now() + interval '1 hour' WHERE username='analyst'"))
    assert analyst.get("/api/me").status_code == 401
    assert Api().post("/api/auth/login", json={"username": "analyst", "password": "a-long-new-password"}).status_code == 200


def test_new_user_must_choose_a_password_first(fresh):
    admin = login("admin")
    assert admin.post("/api/admin/users", json={"username": "newbie", "password": "first-password-1", "role": "analyst"}).status_code == 200
    assert admin.post("/api/admin/users", json={"username": "newbie", "password": "first-password-1", "role": "analyst"}).status_code == 409
    r = Api().post("/api/auth/login", json={"username": "newbie", "password": "first-password-1"})
    assert r.json()["user"]["must_change_password"] is True
    client = Api(r.json()["token"])
    assert client.get("/api/overview?days=7").status_code == 403
    assert client.get("/api/me").status_code == 200
    run(db.execute("UPDATE users SET password_changed_at = now() - interval '1 hour' WHERE username='newbie'"))
    assert client.post("/api/auth/change-password", json={"current_password": "first-password-1", "new_password": "my-own-password-2"}).status_code == 200
    r = Api().post("/api/auth/login", json={"username": "newbie", "password": "my-own-password-2"})
    assert Api(r.json()["token"]).get("/api/overview?days=7").status_code == 200


def test_account_locks_after_repeated_failures_and_is_audited(fresh):
    for _ in range(auth.MAX_FAILED_LOGINS):
        assert Api().post("/api/auth/login", json={"username": "analyst", "password": "nope"}).status_code == 401
    assert Api().post("/api/auth/login", json={"username": "analyst", "password": "analyst123"}).status_code == 429
    actions = [r["action"] for r in run(db.fetch("SELECT action FROM audit_log WHERE actor='analyst'"))]
    assert actions.count("login.failed") == auth.MAX_FAILED_LOGINS and "login.account_locked" in actions and "login.locked" in actions
    assert login("admin").put("/api/admin/users/analyst", json={"disabled": False}).status_code == 200
    assert login("analyst").get("/api/me").status_code == 200


def test_address_is_throttled_across_usernames(fresh):
    auth._ip_failures.clear()
    last = None
    for i in range(auth.IP_MAX_FAILURES + 1):
        last = Api().post("/api/auth/login", json={"username": f"ghost{i}", "password": "nope"})
    assert last.status_code == 429
    auth._ip_failures.clear()


def test_last_administrator_cannot_be_removed(fresh):
    admin = login("admin")
    assert admin.put("/api/admin/users/admin", json={"disabled": True}).status_code == 409
    assert admin.put("/api/admin/users/admin", json={"role": "viewer"}).status_code == 409


def test_department_user_needs_a_real_department(fresh):
    admin = login("admin")
    assert admin.post("/api/admin/users", json={"username": "d1", "password": "long-enough-pass", "role": "department_user", "department": "Nope"}).status_code == 422
    assert admin.post("/api/admin/users", json={"username": "d1", "password": "long-enough-pass", "role": "department_user", "department": "Water Works"}).status_code == 200


def test_user_changes_are_audited_with_old_and_new_values(fresh):
    admin = login("admin")
    assert admin.put("/api/admin/users/viewer", json={"role": "analyst"}).status_code == 200
    row = run(db.fetchrow("SELECT actor, detail FROM audit_log WHERE action='user.update' AND target='viewer'"))
    assert row["actor"] == "admin" and row["detail"]["old"]["role"] == "viewer" and row["detail"]["new"]["role"] == "analyst"


def test_mutations_record_the_actor_in_the_audit_trail(fresh):
    login("admin").put("/api/admin/retention", json={"days": 90})
    row = run(db.fetchrow("SELECT actor FROM audit_log WHERE action LIKE 'http.PUT%' ORDER BY id DESC LIMIT 1"))
    assert row["actor"] == "admin"


def test_public_health_reveals_nothing_but_signed_in_health_does(fresh):
    assert Api().get("/api/health").json() == {"status": "ok"}
    h = login("viewer").get("/api/health").json()
    assert "models" in h and "pending_analysis" in h


def test_production_mode_lists_every_unsafe_default(monkeypatch):
    monkeypatch.setattr(config, "DSN", config.DEV_DSN)
    monkeypatch.setattr(config, "DEMO_USERS", True)
    monkeypatch.setattr(config, "JWT_SECRET", "")
    problems = " ".join(config.production_problems())
    assert "CIVIC_DSN" in problems and "CIVIC_DEMO_USERS" in problems and "CIVIC_JWT_SECRET" in problems
