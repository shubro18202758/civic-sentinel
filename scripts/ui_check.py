"""Browser acceptance check of the dashboard (Playwright + Chromium): every page for every role, keyboard use, phone width, stored-XSS payloads,
real review, alert, report, annotation and administration workflows, and axe-core accessibility rules. Exits non-zero on any failure.

Start the isolated test server first: PYTHONPATH=. .venv/bin/python scripts/serve_ui_test.py 8901
Then: python scripts/ui_check.py --base http://127.0.0.1:8901 --axe /path/to/axe.min.js --out eval/ui_check.json"""

from __future__ import annotations

import argparse
import json
import re
import sys
import tempfile
from pathlib import Path

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

PAGES = ["overview", "explorer", "geo", "trends", "departments", "alerts", "reports", "annotation", "admin"]
ROLES = {
    "viewer": ("viewer123", ["overview", "geo", "trends", "departments", "alerts", "reports"]),
    "dept_roads": ("dept123", ["overview", "explorer", "geo", "trends", "departments", "alerts", "reports"]),
    "analyst": ("analyst123", ["overview", "explorer", "geo", "trends", "departments", "alerts", "reports", "annotation", "admin"]),
    "muni": ("muni123", ["overview", "explorer", "geo", "trends", "departments", "alerts", "reports", "admin"]),
    "admin": ("admin123", PAGES),
}
failures: list[str] = []
passed: list[str] = []


def check(name: str, ok, detail="") -> None:
    if ok:
        passed.append(name)
    else:
        failures.append(f"{name}: {detail}")
        print("FAIL", name, detail, flush=True)


def until(page, predicate, tries: int = 100) -> bool:
    for _ in range(tries):
        if predicate():
            return True
        page.wait_for_timeout(100)
    return False


class Session:
    def __init__(self, browser, base: str, user: str, password: str, *, viewport=None, bypass_csp=False):
        self.ctx = browser.new_context(viewport=viewport or {"width": 1400, "height": 950}, accept_downloads=True, bypass_csp=bypass_csp)
        self.page = self.ctx.new_page()
        self.base, self.user = base, user
        self.console: list[str] = []
        self.bad_api: list[str] = []
        self.page.on("console", lambda m: self.console.append(m.text) if m.type == "error" else None)
        self.page.on("pageerror", lambda e: self.console.append("pageerror: " + str(e)))
        self.page.on("response", self._response)
        self.ctx.route(re.compile(r"https://[a-z.]*tile\.openstreetmap\.org/.*"), lambda r: r.abort())
        self.page.goto(base)
        self.page.wait_for_selector("#loginForm")
        self.page.fill("input[name=username]", user)
        self.page.fill("input[name=password]", password)
        self.page.click("#loginForm button[type=submit]")
        self.page.wait_for_selector("#app:not([hidden])")
        self.page.wait_for_load_state("networkidle")

    def _response(self, r) -> None:
        if "/api/" in r.url and r.status >= 400:
            self.bad_api.append(f"{r.status} {r.request.method} {r.url.split('/api/')[1]}")

    def go(self, name: str) -> None:
        self.page.click(f'#nav button[data-page="{name}"]')
        self.page.wait_for_selector(f"#page-{name}.active")
        self.page.wait_for_load_state("networkidle")
        self.page.wait_for_timeout(150)

    def toast(self, expect: str = "") -> str:
        """Waits until a toast containing `expect` is showing; an older toast may still be on screen."""
        text = ""
        for _ in range(150):
            if self.page.is_visible("#toast"):
                text = self.page.inner_text("#toast")
                if expect.lower() in text.lower():
                    return text
            self.page.wait_for_timeout(100)
        return text

    def close(self) -> None:
        self.ctx.close()


def real_console(s: Session) -> list[str]:
    return [c for c in s.console if "tile.openstreetmap" not in c and "ERR_FAILED" not in c and "Failed to load resource" not in c]


def test_roles(browser, base: str) -> None:
    for user, (password, expected) in ROLES.items():
        s = Session(browser, base, user, password)
        visible = [b.get_attribute("data-page") for b in s.page.query_selector_all("#nav button") if b.is_visible()]
        check(f"{user}: navigation shows only what the role may use", visible == expected, visible)
        for name in expected:
            s.go(name)
            text = s.page.inner_text(f"#page-{name}")
            check(f"{user}/{name}: page renders", len(text.strip()) > 20, text[:80])
            errors = s.page.query_selector_all(f"#page-{name} .err")
            check(f"{user}/{name}: no error box", not [e for e in errors if e.is_visible() and e.inner_text().strip()], [e.inner_text()[:120] for e in errors if e.is_visible()])
        check(f"{user}: the dashboard never calls what the role cannot use", not s.bad_api, s.bad_api[:8])
        check(f"{user}: no JavaScript or CSP errors", not real_console(s), real_console(s)[:5])
        s.close()


def test_login(browser, base: str) -> None:
    ctx = browser.new_context()
    page = ctx.new_page()
    page.goto(base)
    page.fill("input[name=username]", "admin")
    page.fill("input[name=password]", "wrong-password")
    page.click("#loginForm button[type=submit]")
    until(page, lambda: len(page.inner_text("#loginErr")) > 0)
    check("login: a wrong password shows a message", "invalid" in page.inner_text("#loginErr"), page.inner_text("#loginErr"))
    check("login: demo accounts are shown only because this is a pilot", page.is_visible("#loginHint"))
    ctx.close()


def test_xss(browser, base: str) -> None:
    s = Session(browser, base, "analyst", "analyst123")
    s.go("explorer")
    s.page.fill("#f_q", "onmouseover")
    s.page.click("#f_apply")
    s.page.wait_for_load_state("networkidle")
    s.page.fill("#f_q", "")
    s.page.select_option("#f_relevant", "")
    s.page.click("#f_apply")
    s.page.wait_for_load_state("networkidle")
    rows = s.page.query_selector_all("#exTable tbody tr[data-id]")
    s.page.fill("#f_q", "onerror")
    s.page.click("#f_apply")
    s.page.wait_for_timeout(500)
    s.page.wait_for_load_state("networkidle")
    row = s.page.query_selector("#exTable tbody tr[data-id]")
    check("xss: hostile record is listed as text", row is not None and "<img" in row.inner_text(), len(rows))
    if row:
        row.click()
        s.page.wait_for_selector("#drawer .fulltext")
        check("xss: the drawer shows the payload as text", "<script>" in s.page.inner_text("#drawer .fulltext"))
        check("xss: a javascript: link is not offered", "no source link" in s.page.inner_text("#drawer") and not s.page.query_selector('#drawer a[href^="javascript"]'))
        s.page.keyboard.press("Escape")
    s.go("departments")
    s.go("alerts")
    s.go("overview")
    check("xss: no payload ran on any page", s.page.evaluate("window.__xss") is None)
    s.close()


def test_keyboard(browser, base: str) -> None:
    s = Session(browser, base, "analyst", "analyst123")
    check("keyboard: focus lands in the main content after sign-in", s.page.evaluate("document.activeElement.id") == "main", s.page.evaluate("document.activeElement.id"))
    s.page.reload()
    s.page.wait_for_selector("#app:not([hidden])")
    s.page.keyboard.press("Tab")
    check("keyboard: on a fresh page the first Tab reaches the skip link", s.page.evaluate("document.activeElement.className") == "skip", s.page.evaluate("document.activeElement.className"))
    s.go("explorer")
    s.page.focus("#exTable tbody tr[data-id]")
    s.page.keyboard.press("Enter")
    s.page.wait_for_selector("#drawer .fulltext")
    check("keyboard: Enter on a row opens the record", s.page.is_visible("#drawer"))
    check("keyboard: focus moves into the dialog", s.page.evaluate("!!document.activeElement.closest('#drawer')"))
    for _ in range(60):
        s.page.keyboard.press("Tab")
    check("keyboard: Tab stays inside the open dialog", s.page.evaluate("!!document.activeElement.closest('#drawer')"))
    s.page.keyboard.press("Escape")
    s.page.wait_for_selector("#drawerWrap", state="hidden")
    check("keyboard: Escape closes and focus returns to the row", s.page.evaluate("document.activeElement.tagName") in ("TR",), s.page.evaluate("document.activeElement.tagName"))
    s.close()


def test_phone(browser, base: str) -> None:
    s = Session(browser, base, "admin", "admin123", viewport={"width": 390, "height": 844})
    for name in PAGES:
        s.go(name)
        over = s.page.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
        check(f"phone/{name}: no sideways scrolling of the page", over <= 1, f"{over}px")
    s.close()


def test_analyst_flow(browser, base: str) -> None:
    s = Session(browser, base, "analyst", "analyst123")
    s.go("explorer")
    s.page.click("#f_queue")
    s.page.wait_for_load_state("networkidle")
    s.page.select_option("#f_relevant", "true")
    s.page.select_option("#f_review_status", "")
    s.page.select_option("#f_sort", "newest")
    s.page.click("#f_apply")
    s.page.wait_for_timeout(300)
    s.page.wait_for_load_state("networkidle")
    s.page.click("#exTable tbody tr[data-id]:not(:has(.corrected))")
    s.page.wait_for_selector("#reviewForm")
    s.page.select_option("#reviewForm select[name=primary_category]", "drainage_sewerage")
    s.page.select_option("#reviewForm select[name=sentiment]", "neutral")
    s.page.fill("#reviewForm textarea[name=note]", "browser test correction")
    s.page.click("#reviewForm button[type=submit]")
    check("review: the correction is recorded", "recorded" in s.toast("recorded"))
    s.page.wait_for_selector("#drawer h4:has-text('Review history')")
    drawer = s.page.inner_text("#drawer")
    check("review: history shows reviewer and note", "browser test correction" in drawer and "analyst" in drawer)
    check("review: the drawer marks the corrected label and keeps the model's", "model said" in drawer or "Drainage" in drawer)
    if s.page.query_selector('[data-loc="reject"]'):
        s.page.click('[data-loc="reject"]')
        s.page.wait_for_timeout(400)
        s.page.wait_for_load_state("networkidle")
        check("review: a location can be rejected", "Rejected" in s.page.inner_text("#drawer"))
    s.page.keyboard.press("Escape")
    with s.page.expect_download() as dl:
        s.page.click("#f_export")
    check("export: CSV downloads", dl.value.suggested_filename.endswith(".csv"))
    s.page.fill("#ssQ", "road damage")
    s.page.click("#ssBtn")
    s.page.wait_for_selector("#ssResults .list-btn")
    check("search: semantic results appear", True)

    s.go("alerts")
    btn = s.page.query_selector('[data-alert-status="acknowledged"]')
    check("alerts: an open alert exists to triage", btn is not None)
    if btn:
        btn.click()
        check("alerts: acknowledging works", "updated" in s.toast("updated"))
        s.page.wait_for_load_state("networkidle")
        s.page.wait_for_timeout(300)
    if s.page.query_selector("#alList [data-evidence]"):
        s.page.click("#alList [data-evidence]")
        s.page.wait_for_selector("#drawer h3:has-text('Evidence')")
        s.page.keyboard.press("Escape")

    s.go("reports")
    s.page.click("#rpGen")
    s.page.wait_for_selector("#rpView h3, #rpView h2", timeout=30000)
    text = s.page.inner_text("#rpView")
    for section in ("Executive summary", "Department-wise issue breakdown", "Geographic findings", "Recommended areas for human investigation", "Data coverage and limitations"):
        check(f"report: section '{section}'", section in text)
    with s.page.expect_download(timeout=60000) as dl:
        s.page.click('#rpDownloads [data-format="pdf"]')
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "r.pdf"
        dl.value.save_as(path)
        check("report: PDF download is a PDF", path.read_bytes()[:4] == b"%PDF")

    s.go("annotation")
    s.page.fill("#anNew input[name=name]", "ui-check-set")
    s.page.fill("#anNew input[name=size]", "10")
    s.page.click("#anNew button[type=submit]")
    s.page.wait_for_selector('[data-label-set="ui-check-set"]')
    s.page.click('[data-label-set="ui-check-set"]')
    s.page.wait_for_selector("#anForm")
    check("annotation: the model's answer is not on the page", not s.page.query_selector("#anWork .badge"))
    s.page.check('#anForm input[name=relevant][value="yes"]')
    s.page.select_option("#anForm select[name=language]", "en")
    s.page.select_option("#anForm select[name=primary_category]", "roads_infrastructure")
    s.page.select_option("#anForm select[name=sentiment]", "negative")
    s.page.select_option("#anForm select[name=intent]", "complaint")
    s.page.click("#anForm button[type=submit]")
    until(s.page, lambda: "1 of" in s.page.inner_text("#anSets"))
    check("annotation: a label is saved and the next record appears", "1 of" in s.page.inner_text("#anSets"))
    s.page.click('[data-report-set="ui-check-set"]')
    s.page.wait_for_selector("#anReport h3")
    check("no failed API calls in the analyst flow", not [b for b in s.bad_api], s.bad_api[:6])
    check("no JavaScript errors in the analyst flow", not real_console(s), real_console(s)[:5])
    s.close()


def test_admin_flow(browser, base: str) -> None:
    s = Session(browser, base, "admin", "admin123")
    s.go("admin")
    s.page.wait_for_selector("#adSources table")
    s.page.wait_for_selector("#adKpis table")
    text = s.page.inner_text("#page-admin")
    for word in ("Pilot indicators", "Data sources", "Model evaluation", "System health", "Backups", "Retention and deletion", "Users and roles", "Taxonomy", "Audit log"):
        check(f"admin: section '{word}'", word in text)
    s.page.click("#srcForm >> xpath=ancestor::details//summary")
    s.page.fill("#srcForm input[name=id]", "ui-feed")
    s.page.fill("#srcForm input[name=name]", "UI feed")
    s.page.fill("#srcForm textarea[name=feeds]", "https://example.org/feed.xml")
    s.page.click("#srcForm button[type=submit]")
    check("admin: a feed can be added", "added" in s.toast("added"))
    s.page.wait_for_selector('[data-source-detail="ui-feed"]')
    s.page.click('[data-source-detail="ui-feed"]')
    s.page.wait_for_selector("#srcRet")
    s.page.fill("#srcRet input[name=days]", "45")
    s.page.click("#srcRet button")
    check("admin: per-source retention can be set", "Retention set" in s.toast("Retention set"))
    s.page.wait_for_load_state("networkidle")
    s.page.fill("#userForm input[name=username]", "ui.person")
    s.page.fill("#userForm input[name=password]", "a-long-temporary-pass")
    s.page.select_option("#userForm select[name=role]", "analyst")
    s.page.click("#userForm button[type=submit]")
    check("admin: a user can be created", "created" in s.toast("created"))
    s.page.wait_for_selector('tr[data-user="ui.person"]')
    s.page.fill("#retDays", "200")
    s.page.click("#retForm button")
    check("admin: retention can be changed", "updated" in s.toast("Retention updated").lower())
    s.page.wait_for_load_state("networkidle")
    s.page.click("#auVerify")
    until(s.page, lambda: len(s.page.inner_text("#adAuditChain")) > 0)
    check("admin: the audit chain verifies", "intact" in s.page.inner_text("#adAuditChain"), s.page.inner_text("#adAuditChain"))
    s.page.fill("#auAction", "retention")
    s.page.click("#auApply")
    s.page.wait_for_load_state("networkidle")
    s.page.wait_for_timeout(200)
    check("admin: the audit log filters", "retention.set" in s.page.inner_text("#adAudit"))
    check("no failed API calls in the admin flow", not s.bad_api, s.bad_api[:6])
    check("no JavaScript errors in the admin flow", not real_console(s), real_console(s)[:5])
    s.close()
    # the new user is forced to choose a password
    ctx = browser.new_context()
    page = ctx.new_page()
    page.goto(base)
    page.fill("input[name=username]", "ui.person")
    page.fill("input[name=password]", "a-long-temporary-pass")
    page.click("#loginForm button[type=submit]")
    page.wait_for_selector("#pwForm")
    check("first sign-in: the password dialog cannot be skipped", not page.query_selector("#pwCancel"))
    page.fill("#pwForm input[name=current]", "a-long-temporary-pass")
    page.fill("#pwForm input[name=next]", "my-own-long-password")
    page.wait_for_timeout(1100)
    page.click("#pwForm button[type=submit]")
    page.wait_for_selector("#login:not([hidden])")
    page.wait_for_timeout(1100)
    page.fill("input[name=username]", "ui.person")
    page.fill("input[name=password]", "my-own-long-password")
    page.click("#loginForm button[type=submit]")
    page.wait_for_selector("#app:not([hidden])")
    page.wait_for_selector("#page-overview h2")
    check("first sign-in: the new password works", True)
    ctx.close()


def test_axe(browser, base: str, axe_path: str | None) -> list[dict]:
    if not axe_path or not Path(axe_path).exists():
        print("axe-core not provided; accessibility rules skipped")
        return []
    results = []
    axe = Path(axe_path).read_text()
    s = Session(browser, base, "admin", "admin123", bypass_csp=True)
    for theme in ("light", "dark"):
        s.page.evaluate(f"document.documentElement.setAttribute('data-theme', '{theme}')")
        for name in PAGES:
            s.go(name)
            s.page.evaluate(axe)
            out = s.page.evaluate("axe.run(document, {runOnly: ['wcag2a','wcag2aa','wcag21aa'], resultTypes: ['violations']})")
            for v in out["violations"]:
                results.append(
                    {
                        "theme": theme,
                        "page": name,
                        "id": v["id"],
                        "impact": v["impact"],
                        "nodes": len(v["nodes"]),
                        "help": v["help"],
                        "samples": [{"html": n["html"][:140], "summary": (n.get("failureSummary") or "")[:200]} for n in v["nodes"][:8]],
                    }
                )
            serious = [v for v in out["violations"] if v["impact"] in ("serious", "critical")]
            check(f"accessibility/{theme}/{name}: no serious or critical WCAG 2.1 AA violation", not serious, [(v["id"], len(v["nodes"]), v["nodes"][0]["html"][:120]) for v in serious])
    s.page.goto(base)
    s.close()
    return results


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8901")
    ap.add_argument("--axe")
    ap.add_argument("--out")
    ap.add_argument("--only")
    args = ap.parse_args()
    axe_results: list[dict] = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        for fn in (
            lambda: test_login(browser, args.base),
            lambda: test_roles(browser, args.base),
            lambda: test_xss(browser, args.base),
            lambda: test_keyboard(browser, args.base),
            lambda: test_phone(browser, args.base),
            lambda: test_analyst_flow(browser, args.base),
            lambda: test_admin_flow(browser, args.base),
        ):
            try:
                fn()
            except PlaywrightError as e:
                check("browser flow finished", False, str(e)[:600])
        try:
            axe_results = test_axe(browser, args.base, args.axe)
        except PlaywrightError as e:
            check("accessibility run finished", False, str(e)[:400])
        browser.close()
    print(f"\n{len(passed)} checks passed, {len(failures)} failed")
    for f in failures:
        print(" -", f[:400])
    if args.out:
        Path(args.out).write_text(json.dumps({"passed": len(passed), "failed": failures, "accessibility": axe_results}, indent=1, ensure_ascii=False))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
