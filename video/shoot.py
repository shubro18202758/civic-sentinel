"""Films the product: every shot below is the real dashboard on real pilot data, driven in a real browser against a throwaway copy of the database
(so reviews, acknowledgements and generated reports in the film never touch live data). Usage: shoot.py [--only scene,scene] [--out file] [--base URL]"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np
from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).parent))
from engine import DPR, FPS, PAGE_W, Film, Plate  # noqa: E402

ROOT = Path(__file__).parent
BUILD = ROOT / "build"
PASSWORDS = {"muni": "muni123", "analyst": "analyst123", "admin": "admin123", "dept_roads": "dept123"}
BASE = "http://127.0.0.1:8902"
WINDOW = "90"
FIGURES: dict = {}


def card(title: str) -> str:
    return f'.page.active .card:has(> h3:has-text("{title}"))'


def sign_in(f: Film, user: str, *, page_name: str | None = None) -> None:
    """Off camera: no frames are written while this runs."""
    pg = f.page
    pg.set_viewport_size({"width": PAGE_W, "height": 900})
    pg.goto(BASE)
    pg.evaluate("localStorage.removeItem('cs_token');localStorage.removeItem('cs_user')")
    pg.goto(BASE)
    pg.wait_for_selector("input[name=username]")
    pg.fill("input[name=username]", user)
    pg.fill("input[name=password]", PASSWORDS[user])
    pg.click("#loginForm button[type=submit]")
    pg.wait_for_selector("#app:not([hidden])")
    f.settle(300)
    pg.select_option("#days", WINDOW)
    f.settle(500)
    if page_name:
        open_page(f, page_name)


def open_page(f: Film, name: str, *, settle: int = 900) -> None:
    f.page.click(f'#nav button[data-page="{name}"]')
    f.page.wait_for_selector(f"#page-{name}.active")
    f.settle(settle)


def enter(f: Film, *, dissolve: float = 0.55) -> None:
    """The next shot: the plate as the page stands now, from the top."""
    f.spot_on.go([0.0], f.t, 0)
    f.hide_cursor()
    f.plate, f.prev_plate = f.capture(), None
    f.cam.go([0, 0, PAGE_W], f.t, 0)
    f.dissolve(dissolve)


# ---------------------------------------------------------------------------------------------------------- scenes
def overview(f: Film, s: dict) -> None:
    pg = f.page
    pg.set_viewport_size({"width": PAGE_W, "height": 900})
    pg.goto(BASE)
    pg.evaluate("localStorage.removeItem('cs_token');localStorage.removeItem('cs_user')")
    pg.goto(BASE)
    pg.wait_for_selector("input[name=username]")
    f.settle(200)
    enter(f, dissolve=0.6)
    f.cam.go([300, 110, 1000], f.t, 0)  # close on the sign-in card
    f.show_cursor(at=(1120, 600))
    f.wait(0.25)
    f.type("input[name=username]", "muni", per_char=0.08, move=0.45)
    f.type("input[name=password]", "muni123", per_char=0.05, move=0.3)
    xy = f.move("#loginForm button[type=submit]", 0.3)
    f.ripple(xy)
    pg.click("#loginForm button[type=submit]")
    pg.wait_for_selector("#app:not([hidden])")
    f.settle(300)
    pg.select_option("#days", WINDOW)
    f.settle(700)
    f.replate(mix=0.5)
    f.cam.go([0, 0, PAGE_W], f.t, 0.7)
    f.hide_cursor()
    shown = pg.locator(".kpis .kpi:nth-child(2) .v").inner_text().strip()
    if shown != str(FIGURES["reports"]):
        f.warnings.append(f"the narration says {FIGURES['reports']} reports, the dashboard shows {shown}")
    f.chapter("1", "Citywide overview", "The city at a glance", at=f.t + 0.3)
    f.on("v2")
    f.look(".kpis", width=1440, top_pad=48, dur=1.0)
    f.wait(0.5)
    f.on("v2", "posts", -0.4)
    f.spot(".kpis .kpi:nth-child(2)", label="Copies and reports of one incident count once", hold=3.4)
    f.end_of("v2", 0.1)
    f.unspot()
    y_first = f.rect(card("Sentiment"))[1]
    f.cam.go([0, y_first - 90, PAGE_W], f.t, 1.0)
    for word, title in (("sentiment", "Sentiment"), ("intent", "Intent"), ("services", "Top civic categories"), ("languages", "Language distribution")):
        f.on("v3", word, -0.1)
        f.spot(card(title), pad=4, dur=0.3)
    f.on("v3", "data", -0.2)
    f.unspot(0.25)
    summary = card("Top civic categories") + " details summary"
    xy = f.move(summary, 0.45)
    f.ripple(xy)
    pg.locator(summary).first.click()
    f.settle(120)
    f.replate(mix=0.25)
    f.hide_cursor()
    f.on("v4", "department", -0.1)
    f.look(card("Department-wise distribution"), top_pad=70, dur=0.9)
    f.wait(0.5)
    f.spot(card("Department-wise distribution"), pad=2, dur=0.3)
    f.on("v4", "reminder", -0.5)
    f.unspot(0.25)
    foot = ".footer"
    try:
        f.look(foot, top_pad=620, dur=0.9)
        f.wait(0.6)
        f.spot(foot, pad=6, dur=0.3)
    except Exception as e:  # noqa: BLE001
        f.warnings.append(f"no footer: {e}")
    f.to(s["end"] - 0.25)
    f.unspot(0.2)
    f.to(s["end"])


def explorer(f: Film, s: dict) -> None:
    pg = f.page
    sign_in(f, "analyst", page_name="explorer")
    enter(f)
    f.chapter("2", "Issue Explorer", "Every number, down to the post", at=f.t + 0.35)
    f.on("e1", "checked", -0.2)
    f.look("#exTable", top_pad=70, width=1500, dur=1.0)
    f.on("e2")
    f.cam_home(0.7)
    f.select("#f_category", "water_supply", move=0.5)
    f.select("#f_language", "gu", move=0.4)
    xy = f.move("#f_apply", 0.35)
    f.ripple(xy)
    pg.click("#f_apply")
    f.settle(350)
    f.replate(mix=0.25)
    f.hide_cursor()
    f.look("#exTable", top_pad=120, width=1400, dur=0.8)
    f.on("e2", "search", -0.2)
    f.look("#ssQ", top_pad=420, dur=0.7)
    f.wait(0.25)
    f.type("#ssQ", "severe water crisis", per_char=0.06, move=0.3)
    xy = f.move("#ssBtn", 0.25)
    f.ripple(xy)
    pg.click("#ssBtn")
    pg.wait_for_selector("#ssResults .list-btn", timeout=60000)
    f.settle(200)
    f.replate(mix=0.25)
    f.hide_cursor()
    f.look("#ssQ", top_pad=40, width=1440, dur=0.6)
    f.spot("#ssResults .list-btn >> nth=0", pad=4, dur=0.3)
    # e3: the record drawer
    f.on("e3")
    f.unspot(0.2)
    first = '#ssResults .list-btn[data-rec="4710"]'  # a Gujarati headline about the Aji and Nyari dams, in no words the query used
    xy = f.move(first, 0.4)
    f.ripple(xy)
    pg.locator(first).click()
    pg.wait_for_selector("#drawerWrap:not([hidden]) #reviewForm", timeout=30000)
    f.settle(200)
    f.fit_viewport("#drawer")
    f.replate(mix=0.3, full=False)
    f.hide_cursor()
    f.cam.go([PAGE_W - 880, 0, 880], f.t, 0.8)
    f.on("e3", "original", -0.1)
    f.spot("#drawer .fulltext", pad=4, dur=0.3)
    f.on("e3", "gist", -0.5)
    f.spot('#drawer p:has-text("Summary (English")', pad=4, dur=0.3)
    f.on("e3", "label", -0.3)
    y = f.rect('#drawer h4:has-text("Predictions")')[1]
    f.cam.go([PAGE_W - 880, max(0, y - 30), 880], f.t, 0.8)
    f.spot("#drawer dl.kv >> nth=0", pad=3, dur=0.4)
    f.on("e3", "place", -0.2)
    r = f.rect('#drawer h4:has-text("Locations")')
    f.cam.go([PAGE_W - 880, max(0, r[1] - 60), 880], f.t, 0.7)
    f.spot("#drawer .table-wrap >> nth=0", pad=3, dur=0.35)
    f.on("e3", "source", -0.3)
    f.cam.go([PAGE_W - 880, 0, 880], f.t, 0.6)
    f.spot('#drawer a:has-text("Open source evidence")', pad=5, dur=0.35)
    # e4: review
    f.on("e4", offset=-0.25)
    f.unspot(0.15)
    pg.click("#drawerClose")
    f.fit_viewport(None)
    pg.click("#f_queue")
    f.settle(250)
    pg.select_option("#f_category", "waste_management")  # a short queue, so that the record is in view
    pg.click("#f_apply")
    f.settle(350)
    f.replate(mix=0.3)
    f.cam.go([0, 0, PAGE_W], f.t, 0.3)
    row = '#exTable tbody tr[data-id="2"]'  # "Garbage collection or passenger transport? Viral video...": the model said neutral at 41%
    f.wait(0.25)
    xy = f.move(row, 0.4)
    f.ripple(xy)
    pg.locator(row).click()
    pg.wait_for_selector("#drawerWrap:not([hidden]) #reviewForm", timeout=30000)
    f.settle(200)
    f.fit_viewport("#drawer")
    f.replate(mix=0.3, full=False)
    f.hide_cursor()
    f.cam.go([PAGE_W - 880, 0, 880], f.t, 0.55)
    f.on("e4", "reason", -0.5)
    f.spot("#drawer .warn-note", pad=4, dur=0.3)
    f.on("e4", "analyst", -0.5)
    f.unspot(0.2)
    form = "#reviewForm"
    r = f.rect(form)
    f.cam.go([PAGE_W - 880, max(0, r[1] - 40), 880], f.t, 0.55)
    f.wait(0.5)
    f.page.select_option(f"{form} select[name=review_status]", "corrected")
    f.page.select_option(f"{form} select[name=sentiment]", "negative")
    f.page.fill(f"{form} textarea[name=note]", "The headline criticises the corporation")
    f.settle(50)
    f.replate(mix=0.2, full=False)
    f.wait(0.55)
    f.show_cursor(at=(PAGE_W - 300, r[1] + 160))
    xy = f.move(f"{form} button[type=submit]", 0.35)
    f.ripple(xy)
    f.wait(0.1)
    pg.click(f"{form} button[type=submit]")
    f.settle(600)
    pg.wait_for_selector("#drawerWrap:not([hidden]) #reviewForm", timeout=30000)
    f.page.wait_for_timeout(250)
    f.fit_viewport("#drawer")
    f.replate(mix=0.25, full=False)
    f.hide_cursor()
    y = f.rect('#drawer h4:has-text("Predictions")')[1]
    f.cam.go([PAGE_W - 880, max(0, y - 30), 880], f.t, 0.55)
    f.wait(0.5)
    if pg.locator('#drawer .kv dd:has-text("model said")').count():
        f.spot('#drawer .kv dd:has-text("model said") >> nth=0', label="The model's answer stays on the record", pad=4, dur=0.3, hold=2.0)
    f.to(s["end"] - 0.2)
    f.unspot(0.15)
    f.to(s["end"])
    pg.click("#drawerClose")
    f.fit_viewport(None)


def geo(f: Film, s: dict) -> None:
    open_page(f, "geo", settle=2200)
    enter(f)
    f.chapter("3", "Geographic Intelligence", "Named places, with their evidence", at=f.t + 0.35)
    f.on("g1", "places", -0.2)
    f.frame_rect(f.rect("#map"), width=1200, top_pad=70, dur=1.2)
    f.on("g1", "shows", -0.2)
    f.cam_home(0.8)
    f.wait(0.3)
    f.spot("#geoList", pad=4, dur=0.35)
    f.on("g2")
    f.spot("#geoCoverage", label="Located means a named place inside the city", dur=0.45, hold=3.0)
    f.on("g2", "points", -0.1)
    f.spot("#geoCaveat", pad=6, dur=0.4)
    f.to(s["end"] - 0.2)
    f.unspot(0.15)
    f.to(s["end"])


def trends(f: Film, s: dict) -> None:
    open_page(f, "trends", settle=800)
    enter(f)
    f.chapter("4", "Trends and emerging issues", "Against each service's own baseline", at=f.t + 0.35)
    f.on("t1", "baseline", -0.5)
    f.look(card("This week vs baseline"), top_pad=70, dur=1.0)
    f.wait(0.3)
    f.spot(card("This week vs baseline"), pad=2, dur=0.3)
    f.on("t1", "emerging", -0.4)
    f.unspot(0.2)
    f.look(card("Emerging topics"), top_pad=330, dur=0.9)
    f.wait(0.3)
    f.spot(card("Emerging topics"), pad=2, dur=0.3)
    f.to(s["end"] - 0.25)
    f.unspot(0.2)
    f.to(s["end"])


def alerts(f: Film, s: dict) -> None:
    pg = f.page
    sign_in(f, "muni", page_name="alerts")
    enter(f)
    f.chapter("5", "Alerts Center", "One situation, one alert", at=f.t + 0.35)
    f.on("a1", "seven", -0.2)
    f.look("#alRulesCard", top_pad=60, dur=1.0)
    f.wait(0.2)
    f.on("a2")
    f.cam_home(0.8)
    first = "#page-alerts .list-item >> nth=0"
    f.wait(0.5)
    r = f.rect(first)
    f.frame_rect(r, width=1440, top_pad=40, dur=0.7)
    f.on("a2", "condition", -0.2)
    f.spot(first, pad=4, dur=0.3)
    f.on("a3")
    f.unspot(0.2)
    note = f"{first} >> .alNote"
    f.type(note, "Checking with the ward office", per_char=0.03, move=0.3)
    ack = f'{first} >> [data-alert-status="acknowledged"]'
    xy = f.move(ack, 0.3)
    f.ripple(xy)
    pg.locator(ack).click()
    f.settle(250)
    f.replate(mix=0.25)
    f.hide_cursor()
    f.callout("Acknowledged, and the note is kept on the alert", (r[0], r[1], r[2], 20), hold=1.6, side="below")
    f.on("a3", "thresholds", -0.2)
    f.look("#alRulesCard", top_pad=60, dur=0.8)
    f.on("a3", "webhook", -0.4)
    f.look(card("Delivery"), top_pad=420, dur=0.7)
    f.wait(0.25)
    f.spot(card("Delivery"), pad=2, dur=0.3)
    f.to(s["end"] - 0.2)
    f.unspot(0.15)
    f.to(s["end"])


def departments(f: Film, s: dict) -> None:
    pg = f.page
    pg.select_option("#days", "30")  # grounded summaries are written for the 7 and 30 day windows
    f.settle(400)
    open_page(f, "departments", settle=900)
    enter(f)
    f.chapter("6", "Department analytics", "Each service, its own view", at=f.t + 0.35)
    grounded = "#page-departments .card:has(.summary .cite)"
    has_grounded = pg.locator(grounded).count() > 0
    target = grounded if has_grounded else "#page-departments .card >> nth=1"
    f.on("d1", "recurring", -0.4)
    f.look(target + " >> nth=0", top_pad=50, dur=0.9)
    f.on("d2")
    if has_grounded:
        summ = f"{grounded} >> nth=0 >> .summary"
        r = f.rect(summ)
        f.frame_rect(r, width=1440, top_pad=120, dur=0.7)
        f.wait(0.3)
        f.spot(summ, label="Every claim cites its records", pad=4, dur=0.3, hold=2.4)
    f.on("d2", "little", -0.4)
    thin = '#page-departments .card:has(h4 .badge:has-text("insufficient sample")) .summary >> nth=0'
    if pg.locator(thin).count():
        f.look(thin, top_pad=240, dur=0.6)
        f.wait(0.15)
        f.spot(thin, pad=3, dur=0.25)
    # d3: the same page through a department's eyes
    f.on("d3", offset=-0.2)
    sign_in(f, "dept_roads")
    enter(f, dissolve=0.4)
    f.on("d3", "only", -0.5)
    f.spot(".kpis", label="Roads & Buildings only, in every query", pad=4, dur=0.3, hold=1.5)
    f.to(s["end"] - 0.2)
    f.unspot(0.15)
    f.to(s["end"])


def gujarati_spot(pdf: Path, pages: int) -> tuple[int, float]:
    """The page and height (0 to 1) of the first Gujarati word in the report, from pdftotext's word boxes."""
    xml = subprocess.run(["pdftotext", "-bbox", "-l", str(pages), str(pdf), "-"], capture_output=True, text=True, check=True).stdout
    for i, page in enumerate(xml.split("<page ")[1:]):
        height = float(re.search(r'height="([\d.]+)"', page).group(1))
        for m in re.finditer(r'yMin="([\d.]+)"[^>]*>([^<]+)<', page):
            if any("\u0a80" <= c <= "\u0aff" for c in m.group(2)):
                return i, float(m.group(1)) / height
    return min(1, pages - 1), 0.3


def pdf_plate(pdf: Path) -> tuple[bytes, float]:
    """Page one and a page with Gujarati text, on a dark desk. Also returns where the Gujarati is, as a page y."""
    out = BUILD / "pdf"
    out.mkdir(exist_ok=True)
    for old in out.glob("*.png"):
        old.unlink()
    subprocess.run(["pdftoppm", "-r", "150", "-png", "-f", "1", "-l", "8", str(pdf), str(out / "p")], check=True)
    pages = sorted(out.glob("p*.png"))
    gu, where = gujarati_spot(pdf, len(pages))
    if gu == 0:
        gu = min(1, len(pages) - 1)
    desk = np.full((1800, 3200, 3), (0x2A, 0x1C, 0x13), np.uint8)
    top, h = 80, 1640
    for idx, x in ((0, 400), (gu, 1720)):
        img = cv2.imread(str(pages[idx]))
        img = cv2.resize(img, (int(img.shape[1] * h / img.shape[0]), h), interpolation=cv2.INTER_AREA)
        cv2.rectangle(desk, (x + 14, top + 14), (x + img.shape[1] + 14, top + h + 14), (0x18, 0x10, 0x0A), -1)
        desk[top : top + h, x : x + img.shape[1]] = img
    return cv2.imencode(".jpg", desk, [cv2.IMWRITE_JPEG_QUALITY, 96])[1].tobytes(), (top + h * where) / DPR


def reports(f: Film, s: dict) -> None:
    pg = f.page
    open_page_as = "reports"
    sign_in(f, "muni", page_name=open_page_as)
    enter(f)
    f.chapter("7", "Reports", "On schedule, or for any period", at=f.t + 0.35)
    f.on("r1", "any", -0.3)
    xy = f.move("#rpGen", 0.45)
    f.ripple(xy)
    pg.click("#rpGen")
    pg.wait_for_selector("#rpDownloads:not([hidden])", timeout=300000)
    f.settle(400)
    f.replate(mix=0.3)
    f.hide_cursor()
    f.on("r2")
    head = '#rpView h3:has-text("Executive summary")'
    r = f.rect(head)
    f.frame_rect(r, top_pad=60, width=1440, dur=0.8)
    f.wait(0.3)
    next_h = pg.locator("#rpView h3 >> nth=1")
    bottom = next_h.evaluate("e=>e.getBoundingClientRect().y+scrollY")
    f.spot((r[0], r[1], f.rect("#rpView")[2], bottom - r[1] - 6), label="Numbers checked against the statistics", pad=6, dur=0.3, hold=3.0)
    f.on("r3", offset=-0.2)
    f.unspot(0.15)
    with pg.expect_download(timeout=120000) as dl:
        pg.click('#rpDownloads [data-format="pdf"]')
    pdf = BUILD / "report.pdf"
    dl.value.save_as(pdf)
    plate_bytes, gu_y = pdf_plate(pdf)
    f.prev_plate, f.plate = f.plate, Plate(plate_bytes)
    f.mix_t0, f.mix_dur = f.t, 0.0
    f.cam.go([0, 0, PAGE_W], f.t, 0)
    f.dissolve(0.45)
    f.wait(1.2)
    f.cam.go([PAGE_W * 0.5, max(0, gu_y - 150), PAGE_W * 0.5], f.t, 2.4)
    f.to(s["end"])


def admin(f: Film, s: dict) -> None:
    pg = f.page
    sign_in(f, "admin", page_name="admin")
    f.settle(800)
    enter(f)
    f.chapter("8", "Administration", "What a public body must answer for", at=f.t + 0.35)
    f.on("m1", "source", -0.4)
    f.look("#adSources", top_pad=70, dur=0.9)
    f.wait(0.2)
    f.spot("#adSources", pad=3, dur=0.3)
    f.on("m1", "five", -0.4)
    f.unspot(0.2)
    f.look("#adUsers", top_pad=70, dur=0.8)
    f.wait(0.25)
    f.spot("#adUsers", pad=3, dur=0.3)
    f.on("m2")
    f.unspot(0.15)
    r = f.rect("#adRetention")
    f.frame_rect(r, width=PAGE_W, top_pad=120, dur=0.6)
    f.wait(0.3)
    f.spot("#adRetention", pad=4, dur=0.25)
    f.on("m2", "audit", -0.4)
    f.unspot(0.15)
    f.look("#auVerify", top_pad=70, dur=0.5)
    xy = f.move("#auVerify", 0.4)
    f.ripple(xy)
    pg.click("#auVerify")
    pg.wait_for_selector("#adAuditChain .ok-note", timeout=30000)
    f.settle(100)
    f.replate(mix=0.2)
    f.hide_cursor()
    f.spot("#adAuditChain", pad=6, dur=0.25)
    f.on("m3", offset=-0.15)
    f.unspot(0.15)
    f.look("#adBackups", top_pad=120, dur=0.55)
    xy = f.move("#bkDrill", 0.4)
    f.ripple(xy)
    pg.click("#bkDrill")
    pg.wait_for_selector('.toast:has-text("Restore drill")', timeout=180000)
    pg.wait_for_timeout(600)
    pg.wait_for_timeout(300)
    f.settle(100)
    f.replate(mix=0.25)
    f.hide_cursor()
    f.spot("#adBackups", pad=4, dur=0.25)
    f.to(s["end"] - 0.15)
    f.unspot(0.12)
    f.to(s["end"])


def annotation(f: Film, s: dict) -> None:
    pg = f.page
    open_page(f, "annotation", settle=300)
    pg.fill("#anNew input >> nth=0", "rmc-pilot-1")
    pg.fill("#anNew input >> nth=1", "60")
    pg.fill("#anNew input >> nth=2", "First evaluation of record")
    pg.click("#anNew button[type=submit]")
    f.settle(800)
    pg.locator("#anSets [data-label-set]").first.click()
    pg.wait_for_selector("#anForm", timeout=30000)
    f.settle(200)
    for _ in range(25):  # off camera: past stray records in the sample, to a short Gujarati post
        text = pg.locator(".annot-text").inner_text()
        if any("\u0a80" <= c <= "\u0aff" for c in text) and len(text) < 170:
            break
        pg.check("#anForm input[name=relevant][value=no]")
        pg.select_option("#anForm select[name=language]", "en")
        pg.click("#anForm button[type=submit]")
        f.settle(250)
    f.page.evaluate("document.querySelectorAll('.toast').forEach(t=>t.remove())")
    enter(f, dissolve=0.45)
    r = f.rect("#anWork")
    f.frame_rect(r, width=1440, top_pad=20, dur=0.7)
    f.wait(0.6)
    f.spot("#anWork h3 >> nth=0", label="The model's answers are hidden on purpose", pad=5, dur=0.3, hold=2.0)
    f.wait(1.5)
    f.unspot(0.2)
    f.wait(0.15)
    radio = "#anForm input[name=relevant][value=yes]"
    xy = f.move(radio, 0.35)
    f.ripple(xy)
    pg.check(radio)
    f.settle(60)
    f.replate(mix=0.12)
    f.wait(0.2)
    f.select("#anForm select[name=language]", "gu", move=0.35, settle=60)
    f.to(s["end"] - 0.15)
    f.unspot(0.12)
    f.to(s["end"])


FUNCS = {"overview": overview, "explorer": explorer, "geo": geo, "trends": trends, "alerts": alerts, "departments": departments, "reports": reports, "admin": admin, "annotation": annotation}


def main() -> None:
    global BASE, FIGURES
    FIGURES = json.loads((BUILD / "figures.json").read_text())
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="")
    ap.add_argument("--out", default=str(BUILD / "film.mp4"))
    ap.add_argument("--base", default=BASE)
    args = ap.parse_args()
    BASE = args.base
    tl = json.loads((BUILD / "timeline.json").read_text())
    words = json.loads((BUILD / "words.json").read_text())
    data = json.loads((BUILD / "graphics_data.json").read_text())
    only = set(filter(None, args.only.split(",")))
    with sync_playwright() as pw:
        browser = pw.chromium.launch(args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--hide-scrollbars", "--force-color-profile=srgb"])
        ctx = browser.new_context(viewport={"width": PAGE_W, "height": 900}, device_scale_factor=DPR, reduced_motion="reduce", color_scheme="light", accept_downloads=True)
        page = ctx.new_page()
        gctx = browser.new_context(viewport={"width": 1920, "height": 1080}, device_scale_factor=1, reduced_motion="reduce")
        gpage = gctx.new_page()
        gpage.add_init_script(f"window.DATA={json.dumps(data)};window.TL={json.dumps(tl)};window.WORDS={json.dumps(words)};")
        gpage.goto(f"file://{ROOT}/graphics/index.html")
        gpage.evaluate("document.fonts.ready.then(()=>1)")
        f = Film(Path(args.out), tl, words)
        f.page = page
        logged_in_needed = bool(only) and "overview" not in only
        for sc in tl["scenes"]:
            if only and sc["id"] not in only:
                continue
            if only:  # a preview of some scenes: the clock jumps to the scene, so its timings still hold
                f.n = int(round(sc["start"] * FPS))
                f.t = f.n / FPS
                if logged_in_needed and sc["id"] in ("geo", "trends", "departments", "annotation"):
                    sign_in(f, {"geo": "analyst", "trends": "analyst", "departments": "muni", "annotation": "admin"}[sc["id"]])
            print(f"scene {sc['id']} at {f.t:.2f}", flush=True)
            if sc["kind"] == "graphics":
                if sc["id"] != "open":
                    f.dissolve(0.5)
                f.graphics(gpage, sc["id"], sc["end"])
            else:
                FUNCS[sc["id"]](f, sc)
            print(f"  ended {f.t:.2f} (planned {sc['end']:.2f})", flush=True)
        f.close(Path(args.out).with_suffix(".events.json"))
        browser.close()


if __name__ == "__main__":
    main()
