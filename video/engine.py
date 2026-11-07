"""The film's virtual camera. The product is driven in a real browser, but the film's clock only advances when a frame is written, so
loading and model calls take no screen time and every move lands on the spoken word.

Each state of the page is captured once as a high-resolution "plate"; the camera, cursor, spotlight and labels are drawn over it per frame.
Output is a raw frame stream into ffmpeg. Nothing here touches the product's data; the shoot runs against a throwaway copy of the database."""

from __future__ import annotations

import json
import math
import subprocess
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps

W, H, FPS = 1920, 1080, 30
PAGE_W = 1600  # the browser's CSS width; at full width the camera shows all of it
DPR = 2
ROOT = Path(__file__).parent
FONT_DIR = ROOT / "fonts"
INK = (0x2A, 0x17, 0x0F)  # BGR of the graphics' dark navy
ACCENT = (0xD8, 0x4E, 0x1D)  # BGR of the product's accent blue


def font(size: int, weight: str = "SemiBold") -> ImageFont.FreeTypeFont:
    f = ImageFont.truetype(str(FONT_DIR / "Inter.ttf"), size)
    try:
        f.set_variation_by_name(weight)
    except (OSError, ValueError):
        pass
    return f


def ease(u: float) -> float:
    u = max(0.0, min(1.0, u))
    return u * u * u * (u * (6 * u - 15) + 10)  # quintic smootherstep: no visible start or stop


class Tween:
    """A value that moves from where it is to a target over time, from any moment, without a jump."""

    def __init__(self, value):
        self.a = self.b = np.array(value, dtype=float)
        self.t0, self.dur = 0.0, 0.0

    def at(self, t: float) -> np.ndarray:
        if self.dur <= 0 or t >= self.t0 + self.dur:
            return self.b
        return self.a + (self.b - self.a) * ease((t - self.t0) / self.dur)

    def go(self, value, t: float, dur: float) -> None:
        self.a = self.at(t).copy()
        self.b = np.array(value, dtype=float)
        self.t0, self.dur = t, max(dur, 1e-3)

    def busy(self, t: float) -> bool:
        return self.dur > 0 and t < self.t0 + self.dur


class Plate:
    """One captured state of the page, addressed in page coordinates (CSS pixels)."""

    def __init__(self, shot, x0: float = 0, y0: float = 0, scale: float = DPR):
        img = cv2.imdecode(np.frombuffer(shot, np.uint8), cv2.IMREAD_COLOR) if isinstance(shot, bytes) else shot
        self.img = cv2.GaussianBlur(img, (0, 0), 0.5)  # the camera samples it below full size; this keeps small text free of aliasing
        self.x0, self.y0, self.scale = x0, y0, scale
        self.w_css = img.shape[1] / scale
        self.h_css = img.shape[0] / scale

    def view(self, cam: np.ndarray) -> np.ndarray:
        x, y, w = cam
        k = W / w / self.scale
        m = np.float32([[k, 0, -(x - self.x0) * self.scale * k], [0, k, -(y - self.y0) * self.scale * k]])
        return cv2.warpAffine(self.img, m, (W, H), flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE)


def _rgba_over(frame: np.ndarray, sprite: np.ndarray, x: int, y: int, alpha: float = 1.0) -> None:
    """Sprite is RGBA from PIL; frame is BGR."""
    h, w = sprite.shape[:2]
    x0, y0 = max(x, 0), max(y, 0)
    x1, y1 = min(x + w, W), min(y + h, H)
    if x0 >= x1 or y0 >= y1 or alpha <= 0:
        return
    s = sprite[y0 - y : y1 - y, x0 - x : x1 - x]
    a = (s[..., 3:4].astype(np.float32) / 255.0) * alpha
    roi = frame[y0:y1, x0:x1].astype(np.float32)
    frame[y0:y1, x0:x1] = (roi * (1 - a) + s[..., 2::-1].astype(np.float32) * a).astype(np.uint8)


def _cursor_sprite(scale: float = 1.15) -> np.ndarray:
    ss = 4
    pts = [(0, 0), (0, 25), (6, 19.5), (10.4, 29.5), (14.6, 27.6), (10.2, 17.8), (18.2, 17.8)]
    size = (int(30 * ss * scale), int(38 * ss * scale))
    shadow = Image.new("L", size, 0)
    d = ImageDraw.Draw(shadow)
    off = 2.0
    d.polygon([((px + off + 2) * ss * scale, (py + off + 2) * ss * scale) for px, py in pts], fill=120)
    from PIL import ImageFilter

    shadow = shadow.filter(ImageFilter.GaussianBlur(2.2 * ss))
    img = Image.new("RGBA", size, (0, 0, 0, 0))
    img.paste((0, 0, 0, 255), (0, 0), shadow)
    d = ImageDraw.Draw(img)
    poly = [((px + 2) * ss * scale, (py + 2) * ss * scale) for px, py in pts]
    d.polygon(poly, fill=(255, 255, 255, 255))
    d.line(poly + [poly[0]], fill=(15, 23, 42, 255), width=int(1.5 * ss * scale), joint="curve")
    return np.array(img.resize((size[0] // ss, size[1] // ss), Image.LANCZOS))


def _pill(text: str, *, size: int = 27, weight: str = "SemiBold", fg=(255, 255, 255), bg=(15, 23, 42, 236), pad=(22, 13), radius: int = 14) -> np.ndarray:
    ss = 2
    f = font(size * ss, weight)
    box = f.getbbox(text)
    tw, th = box[2] - box[0], box[3] - box[1]
    w, h = tw + 2 * pad[0] * ss, th + 2 * pad[1] * ss
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((0, 0, w - 1, h - 1), radius=radius * ss, fill=bg)
    d.text((pad[0] * ss - box[0], pad[1] * ss - box[1]), text, font=f, fill=(*fg, 255))
    return np.array(img.resize((w // ss, h // ss), Image.LANCZOS))


def _lower_third(num: str, title: str, sub: str) -> np.ndarray:
    ss = 2
    fn, ft, fs = font(26 * ss, "Bold"), font(44 * ss, "Bold"), font(25 * ss, "Medium")
    bt, bs = ft.getbbox(title), fs.getbbox(sub)
    w = max(bt[2], bs[2]) + 148 * ss
    h = 124 * ss
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((0, 0, w - 1, h - 1), radius=18 * ss, fill=(15, 23, 42, 240))
    d.rounded_rectangle((24 * ss, 28 * ss, 88 * ss, 96 * ss), radius=14 * ss, fill=(29, 78, 216, 255))
    nb = fn.getbbox(num)
    d.text((56 * ss - (nb[2] + nb[0]) / 2, 62 * ss - (nb[3] + nb[1]) / 2), num, font=fn, fill=(255, 255, 255, 255))
    d.text((112 * ss, 16 * ss), title, font=ft, fill=(255, 255, 255, 255))
    d.text((112 * ss, 74 * ss), sub, font=fs, fill=(186, 200, 220, 255))
    return np.array(img.resize((w // ss, h // ss), Image.LANCZOS))


CURSOR = None


@dataclass
class Overlay:
    sprite: np.ndarray
    x: int
    y: int
    t_in: float
    t_out: float
    slide: tuple[int, int] = (0, 14)
    fade: float = 0.28


class Film:
    def __init__(self, out: Path, timeline: dict, words: dict, *, start_at: float = 0.0, only: set[str] | None = None):
        global CURSOR
        CURSOR = _cursor_sprite()
        self.timeline, self.words = timeline, words
        self.lines = {x["id"]: x for x in timeline["lines"]}
        self.scenes = {x["id"]: x for x in timeline["scenes"]}
        self.t = 0.0
        self.n = 0
        self.frame = np.full((H, W, 3), 12, np.uint8)
        self.plate: Plate | None = None
        self.prev_plate: Plate | None = None
        self.mix_t0, self.mix_dur = 0.0, 0.0
        self.cam = Tween([0, 0, PAGE_W])
        self.cursor = Tween([PAGE_W * 0.6, 500])
        self.cursor_on = Tween([0.0])
        self.spot_rect = Tween([0, 0, 10, 10])
        self.spot_on = Tween([0.0])
        self.overlays: list[Overlay] = []
        self.ripples: list[tuple[float, float, float]] = []
        self.fade_from: np.ndarray | None = None
        self.fade_t0, self.fade_dur = 0.0, 0.0
        self.events: list[dict] = []
        self.warnings: list[str] = []
        self.page = None
        out.parent.mkdir(parents=True, exist_ok=True)
        self.proc = subprocess.Popen(
            [
                "ffmpeg",
                "-y",
                "-hide_banner",
                "-loglevel",
                "error",
                "-f",
                "rawvideo",
                "-pix_fmt",
                "bgr24",
                "-s",
                f"{W}x{H}",
                "-r",
                str(FPS),
                "-i",
                "-",
                "-vf",
                "scale=in_range=full:out_range=tv:out_color_matrix=bt709:flags=lanczos+accurate_rnd,format=yuv420p",
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-crf",
                "13",
                "-threads",
                "4",
                "-colorspace",
                "bt709",
                "-color_primaries",
                "bt709",
                "-color_trc",
                "bt709",
                "-color_range",
                "tv",
                str(out),
            ],
            stdin=subprocess.PIPE,
        )

    # --- the clock ------------------------------------------------------------------------------------------------
    def _emit(self, img: np.ndarray) -> None:
        self.frame = img
        self.proc.stdin.write(img.tobytes())
        self.n += 1
        self.t = self.n / FPS

    def compose(self) -> np.ndarray:
        t = self.t
        cam = self.cam.at(t)
        if self.plate is None:
            img = self.frame.copy()
        else:
            img = self.plate.view(cam)
            if self.prev_plate is not None and t < self.mix_t0 + self.mix_dur:
                m = ease((t - self.mix_t0) / self.mix_dur)
                img = cv2.addWeighted(self.prev_plate.view(cam), 1 - m, img, m, 0)
        k = W / cam[2]
        # spotlight
        a = float(self.spot_on.at(t)[0])
        if a > 0.003:
            x, y, w, h = self.spot_rect.at(t)
            sx, sy, sw, sh = (x - cam[0]) * k, (y - cam[1]) * k, w * k, h * k

            def rounded(grow: int) -> np.ndarray:
                """A rounded rectangle at half size, grown by some half-pixels."""
                m = np.zeros((H // 2, W // 2), np.uint8)
                x0, y0, x1, y1 = int(sx / 2) - grow, int(sy / 2) - grow, int((sx + sw) / 2) + grow, int((sy + sh) / 2) + grow
                r = 9 + grow
                cv2.rectangle(m, (x0 + r, y0), (x1 - r, y1), 255, -1)
                cv2.rectangle(m, (x0, y0 + r), (x1, y1 - r), 255, -1)
                for cx, cy in ((x0 + r, y0 + r), (x1 - r, y0 + r), (x0 + r, y1 - r), (x1 - r, y1 - r)):
                    cv2.circle(m, (cx, cy), r, 255, -1, cv2.LINE_AA)
                return m

            hole = rounded(0)
            outer = rounded(2)
            mask = cv2.GaussianBlur(cv2.resize(hole, (W, H), interpolation=cv2.INTER_LINEAR), (0, 0), 1.0).astype(np.float32) / 255.0
            big = cv2.GaussianBlur(cv2.resize(outer, (W, H), interpolation=cv2.INTER_LINEAR), (0, 0), 1.0).astype(np.float32) / 255.0
            dim = 1 - (1 - mask) * 0.5 * a
            out = img.astype(np.float32) * dim[..., None] + np.array(INK, np.float32) * ((1 - dim)[..., None])
            ring = (np.clip(big - mask, 0, 1) * a)[..., None]
            img = (out * (1 - ring) + np.array(ACCENT, np.float32) * ring).astype(np.uint8)
        # click ripples, in page coordinates
        for rx, ry, r0 in self.ripples:
            u = (t - r0) / 0.42
            if 0 <= u <= 1:
                layer = img.copy()
                centre = (int((rx - cam[0]) * k), int((ry - cam[1]) * k))
                cv2.circle(layer, centre, int(10 + 30 * ease(u)), ACCENT, 3, cv2.LINE_AA)
                img = cv2.addWeighted(layer, 0.85 * (1 - u), img, 1 - 0.85 * (1 - u), 0)
        # labels
        for o in self.overlays:
            if o.t_in <= t <= o.t_out:
                u = min((t - o.t_in) / o.fade, (o.t_out - t) / o.fade, 1.0)
                e = ease(u)
                _rgba_over(img, o.sprite, int(o.x + o.slide[0] * (1 - e)), int(o.y + o.slide[1] * (1 - e)), e)
        # cursor
        c = float(self.cursor_on.at(t)[0])
        if c > 0.01:
            px, py = self.cursor.at(t)
            _rgba_over(img, CURSOR, int((px - cam[0]) * k) - 2, int((py - cam[1]) * k) - 2, c)
        # scene dissolve
        if self.fade_from is not None and t < self.fade_t0 + self.fade_dur:
            m = ease((t - self.fade_t0) / self.fade_dur)
            img = cv2.addWeighted(self.fade_from, 1 - m, img, m, 0)
        return img

    def to(self, t: float) -> None:
        """Runs the film forward to time t. Time only passes here."""
        if t < self.t - 1 / FPS:
            self.warnings.append(f"late by {self.t - t:.2f}s at {t:.2f}")
        still: np.ndarray | None = None
        while self.t < t:
            moving = (
                any(x.busy(self.t) for x in (self.cam, self.cursor, self.cursor_on, self.spot_rect, self.spot_on))
                or self.t < self.mix_t0 + self.mix_dur
                or self.t < self.fade_t0 + self.fade_dur
                or any(o.t_in - 1 / FPS <= self.t <= o.t_out + 1 / FPS for o in self.overlays)
                or any(0 <= self.t - r0 <= 0.5 for *_, r0 in self.ripples)
            )
            if moving or still is None:
                still = self.compose()
            self._emit(still)
            if moving:
                still = None

    def wait(self, secs: float) -> None:
        self.to(self.t + secs)

    def line(self, lid: str) -> dict:
        return self.lines[lid]

    def word_time(self, lid: str, needle: str, nth: int = 0) -> float:
        """The moment a spoken word starts, for lining up a visual beat."""
        import re

        nz = lambda s: re.sub(r"[^a-z0-9]", "", s.lower())  # noqa: E731
        want = [nz(p) for p in needle.split() if nz(p)]
        toks = [nz(w["w"]) for w in self.words[lid]]
        seen = 0
        for i in range(len(toks)):
            if all(i + k < len(toks) and toks[i + k].startswith(n) for k, n in enumerate(want)):
                if seen == nth:
                    return self.lines[lid]["start"] + self.words[lid][i]["s"]
                seen += 1
        self.warnings.append(f"word not found: {lid} {needle}")
        return self.lines[lid]["start"]

    def on(self, lid: str, word: str | None = None, offset: float = 0.0) -> None:
        """Hold until a line (or a word in it) is spoken."""
        self.to((self.word_time(lid, word) if word else self.lines[lid]["start"]) + offset)

    def end_of(self, lid: str, offset: float = 0.0) -> None:
        self.to(self.lines[lid]["end"] + offset)

    # --- browser --------------------------------------------------------------------------------------------------
    def settle(self, ms: int = 400) -> None:
        self.page.wait_for_load_state("networkidle")
        self.page.wait_for_timeout(ms)

    def capture(self, *, full: bool = True) -> Plate:
        pg = self.page
        pg.mouse.move(2, 2)  # the real pointer stays out of the picture
        pg.evaluate("window.scrollTo(0,0)")
        if not full:
            return Plate(pg.screenshot(type="jpeg", quality=96))
        height = int(pg.evaluate("document.documentElement.scrollHeight"))
        if height <= 3900:
            return Plate(pg.screenshot(full_page=True, type="jpeg", quality=96))
        return Plate(self._stitched(height))

    def _stitched(self, height: int) -> np.ndarray:
        """Software rendering wraps a surface past 8192 pixels, so a tall page is taken in sections with the page itself scrolled."""
        pg = self.page
        tile = 1800
        size = pg.viewport_size
        pg.evaluate(
            """()=>{const h=document.querySelector('.header');const t=document.querySelector('.toast');const was=[h&&h.style.position,t&&t.style.display];
                     if(h)h.style.position='static';if(t)t.style.display='none';window.__film_was=was;return 1}"""
        )
        pg.set_viewport_size({"width": PAGE_W, "height": tile})
        pg.wait_for_timeout(120)
        parts = []
        y = 0
        while y < height:
            pg.evaluate("v=>window.scrollTo(0,v)", y)
            pg.wait_for_timeout(60)
            actual = int(pg.evaluate("Math.round(window.scrollY)"))
            img = cv2.imdecode(np.frombuffer(pg.screenshot(type="jpeg", quality=96), np.uint8), cv2.IMREAD_COLOR)
            take = min(tile, height - actual)
            if actual < y:  # the last section stops early, at the bottom of the page
                img = img[(y - actual) * DPR :]
                take = height - y
            parts.append(img[: take * DPR])
            y += take
        pg.evaluate("window.scrollTo(0,0)")
        pg.evaluate(
            """()=>{const h=document.querySelector('.header');const t=document.querySelector('.toast');const was=window.__film_was||[];
                     if(h)h.style.position=was[0]||'';if(t)t.style.display=was[1]||''}"""
        )
        pg.set_viewport_size(size)
        pg.wait_for_timeout(80)
        return cv2.vconcat(parts)

    def fit_viewport(self, sel: str | None = None) -> None:
        """A drawer scrolls by itself. While one is open the browser is made tall enough to show all of it at once, so the camera can travel down it."""
        height = 900
        if sel:
            height = int(self.page.evaluate("s=>{const e=document.querySelector(s);return e?e.scrollHeight:900}", sel)) + 4
        self.page.set_viewport_size({"width": PAGE_W, "height": max(900, min(height, 7000))})
        self.page.wait_for_timeout(120)

    def replate(self, *, mix: float = 0.22, full: bool = True) -> None:
        new = self.capture(full=full)
        self.prev_plate, self.plate = self.plate, new
        self.mix_t0, self.mix_dur = self.t, mix if self.prev_plate is not None else 0.0

    def rect(self, sel: str) -> tuple[float, float, float, float]:
        loc = self.page.locator(sel).first
        loc.wait_for(state="visible", timeout=30000)
        return tuple(loc.evaluate("e=>{const r=e.getBoundingClientRect();return [r.x+scrollX,r.y+scrollY,r.width,r.height]}"))

    # --- the camera ------------------------------------------------------------------------------------------------
    def cam_home(self, dur: float = 0.0) -> None:
        self.cam.go([0, 0, PAGE_W], self.t, dur)

    def _clamp(self, x: float, y: float, w: float) -> list[float]:
        h = w * H / W
        limit_w = self.plate.w_css if self.plate else PAGE_W
        limit_h = self.plate.h_css if self.plate else PAGE_W * H / W
        return [max(0.0, min(x, limit_w - w)), max(0.0, min(y, max(0.0, limit_h - h))), w]

    def frame_rect(self, rect, *, width: float | None = None, dur: float = 1.1, top_pad: float = 60) -> None:
        """Moves the camera so that a page rectangle is in view: centred across, with a little air above it."""
        x, y, w, _h = rect
        vw = width or PAGE_W
        cx = x + w / 2
        self.cam.go(self._clamp(cx - vw / 2, y - top_pad, vw), self.t, dur)

    def look(self, sel: str, *, width: float | None = None, dur: float = 1.1, top_pad: float = 60) -> None:
        self.frame_rect(self.rect(sel), width=width, dur=dur, top_pad=top_pad)

    def scroll_to(self, y: float, dur: float = 1.2) -> None:
        cur = self.cam.at(self.t)
        self.cam.go(self._clamp(cur[0], y, cur[2]), self.t, dur)

    # --- attention -------------------------------------------------------------------------------------------------
    def spot(self, sel_or_rect, *, label: str | None = None, pad: float = 8, dur: float = 0.45, hold: float | None = None, side: str = "auto") -> None:
        rect = self.rect(sel_or_rect) if isinstance(sel_or_rect, str) else sel_or_rect
        x, y, w, h = rect
        target = [x - pad, y - pad, w + 2 * pad, h + 2 * pad]
        if float(self.spot_on.at(self.t)[0]) < 0.05:
            self.spot_rect.go(target, self.t, 0)
        else:
            self.spot_rect.go(target, self.t, dur)
        self.spot_on.go([1.0], self.t, dur)
        if label:
            self.callout(label, target, hold=hold or 3.0, side=side)

    def unspot(self, dur: float = 0.4) -> None:
        self.spot_on.go([0.0], self.t, dur)

    def callout(self, text: str, page_rect=None, *, hold: float = 3.0, side: str = "auto") -> None:
        """A short label beside the thing being talked about."""
        s = _pill(text)
        cam = self.cam.b  # where the camera is heading
        k = W / cam[2]
        if page_rect is None:
            x, y = (W - s.shape[1]) // 2, 96
        else:
            rx, ry, rw, rh = page_rect
            sx, sy, sw, sh = (rx - cam[0]) * k, (ry - cam[1]) * k, rw * k, rh * k
            below = sy + sh + 14
            above = sy - s.shape[0] - 14
            if side == "above" or (side == "auto" and below + s.shape[0] > H - 150):
                y = above
            else:
                y = below
            if y < 70:
                y = max(70, min(below, H - 150 - s.shape[0]))
            x = sx + sw / 2 - s.shape[1] / 2
            x = max(30, min(x, W - s.shape[1] - 30))
        self.overlays.append(Overlay(s, int(x), int(y), self.t + 0.15, self.t + 0.15 + hold))

    def chapter(self, num: str, title: str, sub: str, hold: float = 3.2, at: float | None = None) -> None:
        s = _lower_third(num, title, sub)
        t0 = self.t + 0.25 if at is None else at
        self.overlays.append(Overlay(s, 44, H - s.shape[0] - 150, t0, t0 + hold, slide=(-40, 0), fade=0.4))

    # --- the pointer -----------------------------------------------------------------------------------------------
    def show_cursor(self, at=None) -> None:
        if at is not None:
            self.cursor.go(at, self.t, 0)
        self.cursor_on.go([1.0], self.t, 0.25)

    def hide_cursor(self) -> None:
        self.cursor_on.go([0.0], self.t, 0.25)

    def move(self, sel_or_xy, dur: float = 0.7, block: bool = True) -> tuple[float, float]:
        if isinstance(sel_or_xy, str):
            x, y, w, h = self.rect(sel_or_xy)
            target = (x + w / 2, y + h / 2)
        else:
            target = sel_or_xy
        self.show_cursor()
        self.cursor.go(target, self.t, dur)
        if block:
            self.wait(dur + 0.08)
        return target

    def ripple(self, xy) -> None:
        self.ripples.append((xy[0], xy[1], self.t))
        self.events.append({"t": round(self.t, 3), "kind": "click"})

    def click(self, sel: str, *, move: float = 0.7, mix: float = 0.25, settle: int = 500, full: bool = True) -> None:
        xy = self.move(sel, move)
        self.ripple(xy)
        self.wait(0.12)
        self.page.locator(sel).first.click()
        self.settle(settle)
        self.replate(mix=mix, full=full)

    def select(self, sel: str, value: str, *, move: float = 0.6, settle: int = 500) -> None:
        xy = self.move(sel, move)
        self.ripple(xy)
        self.wait(0.12)
        self.page.select_option(sel, value)
        self.settle(settle)
        self.replate()

    def type(self, sel: str, text: str, *, per_char: float = 0.075, move: float = 0.6) -> None:
        xy = self.move(sel, move)
        self.ripple(xy)
        self.wait(0.1)
        self.page.locator(sel).first.click()
        self.replate(mix=0.0)
        for ch in text:
            self.page.keyboard.type(ch)
            self.page.wait_for_timeout(15)
            self.plate = self.capture()
            self.events.append({"t": round(self.t, 3), "kind": "key"})
            self.wait(per_char)

    # --- scene changes ---------------------------------------------------------------------------------------------
    def dissolve(self, dur: float = 0.5) -> None:
        self.fade_from = self.frame.copy()
        self.fade_t0, self.fade_dur = self.t, dur
        self.events.append({"t": round(self.t, 3), "kind": "whoosh"})

    def graphics(self, gpage, scene: str, t_end: float, *, quality: int = 96) -> None:
        """Renders an HTML motion-graphics scene frame by frame; its own clock is the time since this call began."""
        t0 = self.t
        gpage.evaluate("s=>window.film.start(s)", scene)
        while self.t < t_end:
            local = self.t - t0
            gpage.evaluate("t=>window.film.seek(t)", local)
            shot = gpage.screenshot(type="jpeg", quality=quality)
            img = cv2.imdecode(np.frombuffer(shot, np.uint8), cv2.IMREAD_COLOR)
            if self.fade_from is not None and self.t < self.fade_t0 + self.fade_dur:
                m = ease((self.t - self.fade_t0) / self.fade_dur)
                img = cv2.addWeighted(self.fade_from, 1 - m, img, m, 0)
            self._emit(img)

    def image_plate(self, path: Path, *, x: float = 0, y: float = 0, scale: float = DPR) -> Plate:
        return Plate(Path(path).read_bytes(), x, y, scale)

    def close(self, events_path: Path | None = None) -> None:
        self.proc.stdin.close()
        self.proc.wait()
        if events_path:
            events_path.write_text(json.dumps(self.events))
        for w in self.warnings:
            print("WARNING", w)
        print(f"frames {self.n}, {self.t:.2f} s")


__all__ = ["DPR", "FPS", "Film", "H", "PAGE_W", "Plate", "W", "ImageOps", "math"]
