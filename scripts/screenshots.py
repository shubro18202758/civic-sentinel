"""Regenerates docs/screenshot-*.png from a running dashboard (Playwright + Chromium). Map tiles load only if the machine can reach the tile server.
Run: python scripts/screenshots.py --base http://127.0.0.1:8900 --user admin --password admin123 [--days 30]"""

from __future__ import annotations

import argparse
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
PAGES = {
    "overview": "screenshot-overview.png",
    "explorer": "screenshot-explorer.png",
    "geo": "screenshot-geo.png",
    "trends": "screenshot-trends.png",
    "departments": "screenshot-departments.png",
    "alerts": "screenshot-alerts.png",
    "reports": "screenshot-reports.png",
    "annotation": "screenshot-annotation.png",
    "admin": "screenshot-admin.png",
}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8900")
    ap.add_argument("--user", default="admin")
    ap.add_argument("--password", default="admin123")
    ap.add_argument("--days", default="30")
    args = ap.parse_args()
    with sync_playwright() as pw:
        browser = pw.chromium.launch(args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        ctx = browser.new_context(viewport={"width": 1440, "height": 1000})
        page = ctx.new_page()
        page.goto(args.base)
        page.fill("input[name=username]", args.user)
        page.fill("input[name=password]", args.password)
        page.click("#loginForm button[type=submit]")
        page.wait_for_selector("#app:not([hidden])")
        page.select_option("#days", args.days)
        page.wait_for_load_state("networkidle")
        for name, filename in PAGES.items():
            page.click(f'#nav button[data-page="{name}"]')
            page.wait_for_selector(f"#page-{name}.active")
            page.wait_for_load_state("networkidle")
            page.wait_for_timeout(1500 if name in ("geo", "overview", "trends") else 500)
            if name == "reports" and page.query_selector("[data-report]"):
                page.click("[data-report]")
                page.wait_for_load_state("networkidle")
                page.wait_for_timeout(400)
            page.screenshot(path=str(ROOT / "docs" / filename), full_page=name not in ("explorer", "reports", "admin"))
            print("wrote", filename, flush=True)
        page.click('#nav button[data-page="explorer"]')
        page.wait_for_load_state("networkidle")
        page.click("#exTable tbody tr[data-id]")
        page.wait_for_selector("#drawer .fulltext")
        page.wait_for_load_state("networkidle")
        page.wait_for_timeout(400)
        page.screenshot(path=str(ROOT / "docs" / "screenshot-record.png"))
        print("wrote screenshot-record.png", flush=True)
        browser.close()


if __name__ == "__main__":
    main()
