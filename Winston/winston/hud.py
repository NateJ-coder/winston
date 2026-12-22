"""Winston's activity card, drawn as an image with its own transparency.

Two looks share the card:

* task: the task runner. A projection on glass: a faint tint, glowing lines, slowly turning rings
  around the step progress, the task's call and a timestamped step log.
* notice: Winston talking. Spoken lines as subtitles, and his notifications while he is muted.
  A darker, readable glass card with corner brackets and his eyes.

Everything here is plain drawing (PIL). The renderer in screenui puts the image on screen with
per-pixel transparency; tests and previews use it without a screen.
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFilter, ImageFont

TASK_SIZE = (380, 248)          # logical pixels; multiplied by the monitor's scale
NOTICE_WIDTH = 330
NOTICE_HEIGHTS = (92, 240)      # shortest and tallest notice card
PAD = 14
SUPERSAMPLE = 3                 # curves are drawn larger and scaled down, so they stay smooth

GLASS = (8, 22, 32)
CYAN = (120, 222, 255)
IVORY = (245, 236, 220)
DIM = (150, 196, 214)
EARLIER = (196, 186, 170)
AMBER = (248, 196, 135)
GREEN = (130, 246, 196)
CORAL = (255, 128, 108)
HALO = (2, 8, 12)

PHASES = ("working", "waiting", "talking", "notice", "done", "stopped", "problem")
NOTICE_PHASES = {"talking", "notice"}
ACTIVE = {"working", "talking"}          # rings turn and the clock runs only while Winston is busy
COLOURS = {"working": CYAN, "talking": CYAN, "notice": CYAN, "waiting": AMBER, "done": GREEN,
           "stopped": AMBER, "problem": CORAL}
LABELS = {"working": "WORKING", "waiting": "WAITING FOR YOU", "talking": "SPEAKING", "notice": "NOTICE",
          "done": "DONE", "stopped": "STOPPED", "problem": "COULDN'T FINISH"}
HINTS = {"working": "ESC TWICE OR TAP MY HEAD TO STOP",
         "talking": "ESC TWICE OR TAP MY HEAD TO STOP",
         "waiting": "OPEN WINSTON'S WINDOW TO CARRY ON",
         "notice": "MUTED · SHOWN INSTEAD OF SPOKEN"}
CORE = {"done": "OK", "stopped": "STOP", "problem": "ERR", "waiting": "ASK"}
MARKS = {"OK": GREEN, ">>": CYAN, "XX": AMBER, "!!": CORAL, "==": GREEN, "??": AMBER, "**": IVORY, "..": DIM}
SPIN = (10.0, -24.0)            # degrees per second for the outer ticks and the dashed ring: slow on purpose

_FACES = {"label": ("bahnschrift.ttf", "SemiBold"), "strong": ("bahnschrift.ttf", "Bold"),
          "body": ("segoeui.ttf", None), "code": ("consola.ttf", None)}


MIC_SIZE = (96, 34)              # the microphone tag's smallest size
MIC_GLASS = 51                  # its glass is 20% opaque, so the screen behind stays readable


@dataclass(frozen=True)
class MicTag:
    """A word or two about the microphone for the renderer to flash. No text clears it at once."""

    text: str = ""
    painted: object = None       # an Event the renderer sets once the tag is off the screen


@dataclass(frozen=True)
class View:
    """What one frame of the card shows, taken from the overlay state."""

    phase: str
    lines: tuple = ()            # subtitles, oldest first
    title: str = ""
    call: str = ""               # the task as a call, e.g. doc_search(folder="work-documents")
    job: str = ""
    log: tuple = ()              # (seconds since start, mark, text)
    steps: int = 0
    expected: int = 0            # steps the last run of this task took; 0 when unknown
    started: float = 0.0
    ended: float = 0.0
    look: str = ""               # "task" or "notice"; taken from the phase when not given

    def __post_init__(self):
        if self.look not in ("task", "notice"):
            object.__setattr__(self, "look", "notice" if self.phase in NOTICE_PHASES else "task")

    @property
    def running(self) -> bool:
        return self.phase in ACTIVE and not self.ended

    def elapsed(self, now: float) -> float:
        return max(0.0, (self.ended or now) - self.started) if self.started else 0.0


def view_of(state) -> View:
    lines = tuple(line for line in (state.dialogue or "").split("\n\n") if line)
    return View(state.phase, lines, state.title, state.call, state.job, tuple(state.log), state.steps,
                state.expected, state.started, state.ended, state.look)


def progress(view: View) -> float | None:
    """Share of the task done, from finished steps against the last run. None when unknown."""
    if view.phase == "done":
        return 1.0
    if not view.expected:
        return None
    finished = max(0, view.steps - 1) if view.running else view.steps
    return min(finished / view.expected, 0.96)


def clock(seconds: float) -> str:
    minutes, rest = divmod(max(0.0, seconds), 60)
    return f"T+{int(minutes):02d}:{rest:04.1f}"


@lru_cache(maxsize=96)
def font(face: str, px: int):
    name, variation = _FACES[face]
    try:
        loaded = ImageFont.truetype(name, max(6, px))
        if variation:
            try:
                loaded.set_variation_by_name(variation)
            except (OSError, ValueError):
                pass
    except OSError:
        loaded = ImageFont.load_default(size=max(6, px))
    return loaded


def wrap(text: str, fnt, width: float, max_lines: int) -> list[str]:
    """Split text into lines no wider than `width`; the last kept line ends with … if cut."""
    lines, current = [], ""
    for word in text.split():
        trial = f"{current} {word}".strip()
        if not current or fnt.getlength(trial) <= width:
            current = trial
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    cut = len(lines) > max_lines
    lines = lines[:max_lines]
    for index, line in enumerate(lines):
        last = index == len(lines) - 1
        if fnt.getlength(line) > width or (cut and last):
            while line and fnt.getlength(line + "…") > width:
                line = line[:-1]
            lines[index] = line.rstrip() + "…"
    return lines


def _smooth_mask(size, draw_shape):
    """A shape's alpha mask, drawn large and scaled down so its edges are smooth."""
    big = Image.new("L", (size[0] * SUPERSAMPLE, size[1] * SUPERSAMPLE), 0)
    draw_shape(ImageDraw.Draw(big), SUPERSAMPLE)
    return big.resize(size, Image.Resampling.LANCZOS)


def _glow(layer, radius, strength=2):
    blurred = layer.filter(ImageFilter.GaussianBlur(radius))
    out = Image.new("RGBA", layer.size, (0, 0, 0, 0))
    for _ in range(strength):
        out.alpha_composite(blurred)
    out.alpha_composite(layer)
    return out


class _Canvas:
    """The layers of one card, in logical units scaled to the monitor."""

    def __init__(self, size, scale):
        self.s = scale
        self.size = (max(1, round(size[0] * scale)), max(1, round(size[1] * scale)))
        self.panel = Image.new("RGBA", self.size, (0, 0, 0, 0))
        self.lines = Image.new("RGBA", self.size, (0, 0, 0, 0))   # glowing projection lines
        self.shade = Image.new("RGBA", self.size, (0, 0, 0, 0))   # dark halos that keep text legible
        self.ink = Image.new("RGBA", self.size, (0, 0, 0, 0))
        self.line_pen = ImageDraw.Draw(self.lines)
        self.shade_pen = ImageDraw.Draw(self.shade)
        self.ink_pen = ImageDraw.Draw(self.ink)

    def px(self, value) -> int:
        return round(value * self.s)

    def glass(self, top_alpha, bottom_alpha, outline_alpha):
        width, height = self.size
        radius = self.px(12)
        mask = _smooth_mask(self.size, lambda d, k: d.rounded_rectangle(
            (0, 0, width * k - 1, height * k - 1), radius=radius * k, fill=255))
        ramp = Image.linear_gradient("L").resize((1, 256)).resize((width, height))
        alpha = ramp.point(lambda v: round(top_alpha + (bottom_alpha - top_alpha) * v / 255))
        tint = Image.new("RGBA", self.size, GLASS + (0,))
        tint.putalpha(Image.composite(alpha, Image.new("L", self.size, 0), mask))
        self.panel.alpha_composite(tint)
        lines = Image.new("RGBA", self.size, (0, 0, 0, 0))   # faint scan lines, like a projection
        scan = ImageDraw.Draw(lines)
        for y in range(self.px(6), height - self.px(6), max(2, self.px(3))):
            scan.line((self.px(6), y, width - self.px(6), y), fill=CYAN + (7,))
        self.panel.alpha_composite(lines)
        edge = _smooth_mask(self.size, lambda d, k: d.rounded_rectangle(
            (0, 0, width * k - 1, height * k - 1), radius=radius * k, outline=255, width=max(1, round(self.s * k))))
        ring = Image.new("RGBA", self.size, CYAN + (0,))
        ring.putalpha(edge.point(lambda v: v * outline_alpha // 255))
        self.lines.alpha_composite(ring)

    def plate(self, box, alpha):
        """A soft, darker patch of glass behind a block of text, so it reads over busy pages."""
        mask = Image.new("L", self.size, 0)
        x0, y0, x1, y1 = (self.px(v) for v in box)
        ImageDraw.Draw(mask).rounded_rectangle((x0, y0, x1, y1), radius=self.px(6), fill=alpha)
        tint = Image.new("RGBA", self.size, GLASS + (0,))
        tint.putalpha(mask.filter(ImageFilter.GaussianBlur(self.px(6))))
        self.panel.alpha_composite(tint)

    def brackets(self, arm, alpha):
        width, height = self.size
        a, w, o = self.px(arm), max(1, self.px(2)), self.px(3)
        fill = CYAN + (alpha,)
        for x, y, dx, dy in ((o, o, 1, 1), (width - o - 1, o, -1, 1),
                             (o, height - o - 1, 1, -1), (width - o - 1, height - o - 1, -1, -1)):
            self.line_pen.line((x, y, x + dx * a, y), fill=fill, width=w)
            self.line_pen.line((x, y, x, y + dy * a), fill=fill, width=w)

    def rule(self, y, accent=46, dashed=False):
        y, left, right = self.px(y), self.px(PAD), self.size[0] - self.px(PAD)
        if dashed:
            step, dash = self.px(10), self.px(6)
            for x in range(left, right, step):
                self.line_pen.line((x, y, min(x + dash, right), y), fill=CYAN + (70,), width=1)
            return
        self.line_pen.line((left, y, right, y), fill=CYAN + (80,), width=1)
        self.line_pen.line((left, y, left + self.px(accent), y), fill=CYAN + (230,), width=max(1, self.px(2)))
        self.line_pen.line((right, y - self.px(3), right, y + self.px(3)), fill=CYAN + (160,), width=1)

    def write(self, x, y, text, face, size, fill, tracking=0.0, alpha=255):
        """Write text with a soft dark halo behind it. Returns where the text ends."""
        fnt = font(face, self.px(size))
        x, y = self.px(x), self.px(y)
        halo = max(1, self.px(2))
        colour = fill[:3] + (alpha,)
        dark = HALO + (235,)
        if not tracking:
            self.shade_pen.text((x, y), text, font=fnt, fill=dark, stroke_width=halo, stroke_fill=dark)
            self.ink_pen.text((x, y), text, font=fnt, fill=colour)
            return x + fnt.getlength(text)
        for char in text:
            self.shade_pen.text((x, y), char, font=fnt, fill=dark, stroke_width=halo, stroke_fill=dark)
            self.ink_pen.text((x, y), char, font=fnt, fill=colour)
            x += fnt.getlength(char) + self.px(tracking)
        return x

    def finish(self):
        out = self.panel.copy()
        out.alpha_composite(self.shade.filter(ImageFilter.GaussianBlur(self.px(2))))
        out.alpha_composite(_glow(self.lines, self.px(3.5)))
        out.alpha_composite(self.ink)
        return out


# ---- the rings: drawn once per card, turned for each frame

def _ring(scale, radius, kind, colour):
    pad = round(8 * scale)
    r = round(radius * scale)
    size = 2 * (r + pad)
    big = Image.new("RGBA", (size * SUPERSAMPLE,) * 2, (0, 0, 0, 0))
    pen = ImageDraw.Draw(big)
    c, R, k = size * SUPERSAMPLE / 2, r * SUPERSAMPLE, scale * SUPERSAMPLE
    if kind == "ticks":
        pen.ellipse((c - R, c - R, c + R, c + R), outline=colour + (90,), width=max(1, round(k)))
        for angle in range(0, 360, 6):
            long = angle % 30 == 0
            inner = R - (7 if long else 3) * k
            a = math.radians(angle)
            pen.line((c + inner * math.cos(a), c + inner * math.sin(a), c + R * math.cos(a), c + R * math.sin(a)),
                     fill=colour + (220 if long else 120,), width=max(1, round((1.6 if long else 1) * k)))
    else:   # three dashed arcs, each with a bright cap
        for start in (0, 120, 240):
            pen.arc((c - R, c - R, c + R, c + R), start, start + 64, fill=colour + (210,), width=max(1, round(2 * k)))
            a = math.radians(start + 64)
            dot = 2.2 * k
            x, y = c + R * math.cos(a), c + R * math.sin(a)
            pen.ellipse((x - dot, y - dot, x + dot, y + dot), fill=colour + (255,))
    sprite = big.resize((size, size), Image.Resampling.LANCZOS)
    return _glow(sprite, max(1, 2.5 * scale))


def _core(scale, view, colour):
    """The progress ring at the centre: steps done against the last run, or one mark per step."""
    radius, width = 36, 5
    pad = round(8 * scale)
    r = round(radius * scale)
    size = 2 * (r + pad)
    big = Image.new("RGBA", (size * SUPERSAMPLE,) * 2, (0, 0, 0, 0))
    pen = ImageDraw.Draw(big)
    c, R, k = size * SUPERSAMPLE / 2, r * SUPERSAMPLE, scale * SUPERSAMPLE
    box = (c - R, c - R, c + R, c + R)
    band = max(1, round(width * k))
    pen.arc(box, 0, 360, fill=CYAN + (45,), width=band)
    share = progress(view)
    if share is not None:
        if share > 0:
            pen.arc(box, -90, -90 + 360 * share, fill=colour + (235,), width=band)
    else:
        done = view.steps - 1 if view.running else view.steps
        for n in range(min(max(view.steps, 0), 12)):
            start = -90 + n * 30
            fill = colour + (235 if n < done else 120,)
            pen.arc(box, start + 3, start + 27, fill=fill, width=band)
    inner = (radius - 9) * k
    pen.ellipse((c - inner, c - inner, c + inner, c + inner), outline=CYAN + (90,), width=max(1, round(k)))
    sprite = big.resize((size, size), Image.Resampling.LANCZOS)
    return _glow(sprite, max(1, 2.5 * scale))


def _eyes(scale, gaze, openness):
    """Winston's two eyes, looking towards the pointer. Small enough to draw every frame."""
    width, height = round(34 * scale), round(16 * scale)
    k = SUPERSAMPLE + 1
    big = Image.new("RGBA", (width * k, height * k), (0, 0, 0, 0))
    pen = ImageDraw.Draw(big)
    r = 6.5 * scale * k
    for index, cx in enumerate((8 * scale * k, 26 * scale * k)):
        cy = 8 * scale * k
        squash = max(0.12, openness)
        pen.ellipse((cx - r, cy - r * squash, cx + r, cy + r * squash), outline=CYAN + (235,), width=max(1, round(1.4 * scale * k)))
        if openness > 0.3:
            gx, gy = gaze[index] if gaze else (0.0, 0.0)
            px, py = cx + gx * 2.6 * scale * k, cy + gy * 2.2 * scale * k * squash
            p = 2.6 * scale * k
            pen.ellipse((px - p, py - p * squash, px + p, py + p * squash), fill=IVORY + (255,))
    return _glow(big.resize((width, height), Image.Resampling.LANCZOS), max(1, 1.6 * scale))


# ---- the two looks

def _task_static(view: View, scale: float):
    colour = COLOURS.get(view.phase, CYAN)
    width, height = TASK_SIZE
    cv = _Canvas(TASK_SIZE, scale)
    cv.glass(top_alpha=100, bottom_alpha=66, outline_alpha=45)
    cv.plate((8, 5, width - 8, 28), 55)                 # behind the header
    cv.plate((130, 38, width - 8, 154), 70)             # behind the title and current step
    cv.plate((8, 161, width - 8, height - 26), 80)      # behind the call and the step log
    cv.plate((PAD + 26, 68, PAD + 86, 128), 90)         # inside the rings, behind the step count
    cv.brackets(16, 220)
    end = cv.write(PAD + 2, 9, "WINSTON", "strong", 11, CYAN, tracking=2.2)
    cv.write(end / scale + 6, 9, "//  TASK RUNNER", "label", 11, DIM, tracking=1.4)
    cv.rule(31)

    cx, cy = PAD + 56, 98
    for angle in (0, 90, 180, 270):   # crosshair marks outside the rings
        a = math.radians(angle)
        x0, y0 = cx + 57 * math.cos(a), cy + 57 * math.sin(a)
        x1, y1 = cx + 63 * math.cos(a), cy + 63 * math.sin(a)
        cv.line_pen.line((cv.px(x0), cv.px(y0), cv.px(x1), cv.px(y1)), fill=CYAN + (170,), width=max(1, cv.px(1.4)))
    core = _core(scale, view, colour)
    cv.lines.alpha_composite(core, (cv.px(cx) - core.width // 2, cv.px(cy) - core.height // 2))
    if view.phase in CORE:
        big, small = CORE[view.phase], f"{view.steps} STEP{'S' if view.steps != 1 else ''}"
        big_colour = colour
    else:
        big = f"{view.steps}/{view.expected}" if view.expected else f"{view.steps:02d}"
        small, big_colour = "STEP", IVORY
    big_font, small_font = font("strong", cv.px(17)), font("label", cv.px(8))
    cv.write(cx - big_font.getlength(big) / scale / 2, cy - 13, big, "strong", 17, big_colour)
    cv.write(cx - (small_font.getlength(small) + cv.px(1.5) * (len(small) - 1)) / scale / 2, cy + 7,
             small, "label", 8, DIM, tracking=1.5)

    x = 136
    room = width - PAD - x
    cv.ink_pen.rectangle((cv.px(x), cv.px(46), cv.px(x + 6), cv.px(52)), fill=colour + (255,))
    cv.write(x + 12, 42, LABELS.get(view.phase, view.phase.upper()), "strong", 11, colour, tracking=1.8)
    y = 58
    title = view.title or (view.lines[0] if view.lines else "")
    for line in wrap(title.upper().rstrip("…."), font("label", cv.px(15.5)), cv.px(room), 2):
        cv.write(x, y, line, "label", 15.5, IVORY, tracking=0.5)
        y += 19
    latest = view.lines[-1] if view.lines and view.lines[-1] != title else ""
    y += 3
    for line in wrap(latest, font("body", cv.px(13.5)), cv.px(room), max(1, int((136 - y) // 17))):
        cv.write(x, y, line, "body", 13.5, IVORY, alpha=235)
        y += 17
    status = (f"STEP {view.steps}/{view.expected}" if view.expected else f"STEP {view.steps:02d}")
    if view.job:
        status += f"  ·  JOB {view.job}"
    cv.write(x, 140, status, "code", 10.5, DIM)

    cv.rule(158, dashed=True)
    code = font("code", cv.px(10.5))
    rows = [("> ", CYAN, line) for line in wrap(view.call, code, cv.px(width - 2 * PAD - 14), 1)] if view.call else []
    room_rows = 4 - len(rows)
    for seconds, mark, text in list(view.log)[-room_rows:] if room_rows > 0 else []:
        rows.append((f"+{seconds:04.1f}s {mark} ", MARKS.get(mark, DIM), text))
    y = 165
    for prefix, prefix_colour, text in rows:
        end = cv.write(PAD + 2, y, prefix, "code", 10.5, prefix_colour)
        line = wrap(text, code, cv.size[0] - cv.px(PAD) - end, 1)
        if line:
            cv.write(end / scale, y, line[0], "code", 10.5, IVORY, alpha=240 if prefix == "> " else 205)
        y += 13.5
    hint = HINTS.get(view.phase, "")
    if hint:
        cv.write(PAD + 2, height - 21, hint, "label", 9.5, DIM, tracking=1.3)
    image = cv.finish()
    rings = (_ring(scale, 52, "ticks", CYAN), _ring(scale, 45, "dashes", colour))
    if not view.running:
        # Finished or waiting: the rings stop where they were, a little dimmer, and are part of the still image.
        held = view.elapsed(view.ended or view.started)
        for sprite, speed in zip(rings, SPIN):
            turned = sprite.rotate(-speed * held, resample=Image.Resampling.BICUBIC)
            turned.putalpha(turned.getchannel("A").point(lambda v: v * 6 // 10))
            image.alpha_composite(turned, (cv.px(cx) - turned.width // 2, cv.px(cy) - turned.height // 2))
        rings = None
    return image, rings, (cv.px(cx), cv.px(cy))


def _notice_height(view: View, scale: float) -> tuple[int, list]:
    body = font("body", round(14 * scale))
    newest = font("body", round(14.5 * scale))
    room = round((NOTICE_WIDTH - 2 * PAD) * scale)
    blocks = []
    for index, text in enumerate(view.lines):
        last = index == len(view.lines) - 1
        blocks.append((last, wrap(text, newest if last else body, room, 6 if last else 3)))
    footer = 22 if HINTS.get(view.phase) else 8
    while True:
        height = 42 + sum(len(lines) * 19 + 5 for _, lines in blocks) + footer
        if height <= NOTICE_HEIGHTS[1] or len(blocks) <= 1:
            return max(NOTICE_HEIGHTS[0], min(height, NOTICE_HEIGHTS[1])), blocks
        blocks.pop(0)


def _notice_static(view: View, scale: float):
    colour = COLOURS.get(view.phase, CYAN)
    height, blocks = _notice_height(view, scale)
    cv = _Canvas((NOTICE_WIDTH, height), scale)
    cv.glass(top_alpha=170, bottom_alpha=150, outline_alpha=60)
    cv.brackets(12, 210)
    label = LABELS.get(view.phase, "NOTICE") + (f" · {view.title.upper()}" if view.title else "")
    end = cv.write(PAD + 42, 9, "WINSTON", "strong", 11, CYAN, tracking=2.0)
    label_room = cv.size[0] - end - cv.px(PAD + 44)
    shown = wrap(label, font("label", cv.px(11)), label_room, 1)
    if shown:
        cv.write(end / scale + 8, 9, shown[0], "label", 11, colour if view.phase != "notice" else DIM, tracking=1.2)
    stamp = time.strftime("%H:%M", time.localtime(view.started)) if view.started else ""
    code = font("code", cv.px(10.5))
    cv.write(NOTICE_WIDTH - PAD - code.getlength(stamp) / scale, 10, stamp, "code", 10.5, DIM)
    cv.rule(31)
    y = 40
    for last, lines in blocks:
        for line in lines:
            cv.write(PAD, y, line, "body", 14.5 if last else 14, IVORY if last else EARLIER, alpha=255 if last else 215)
            y += 19
        y += 5
    hint = HINTS.get(view.phase, "")
    if hint:
        cv.write(PAD, height - 19, hint, "label", 9.5, DIM, tracking=1.3)
    return cv.finish(), None, (cv.px(PAD), cv.px(8))


def mic_tag(text: str, scale: float = 1.0) -> Image.Image:
    """The microphone tag: white words on nearly clear glass, with a soft shadow so they read on white too."""
    fnt = font("body", round(15 * scale))
    width = max(round(MIC_SIZE[0] * scale), round(fnt.getlength(text) + 28 * scale))
    size = (width, round(MIC_SIZE[1] * scale))
    radius = 10 * scale
    out = Image.new("RGBA", size, GLASS + (0,))
    out.putalpha(_smooth_mask(size, lambda d, k: d.rounded_rectangle(
        (0, 0, size[0] * k - 1, size[1] * k - 1), radius=radius * k, fill=MIC_GLASS)))
    edge = Image.new("RGBA", size, (255, 255, 255, 0))
    edge.putalpha(_smooth_mask(size, lambda d, k: d.rounded_rectangle(
        (0, 0, size[0] * k - 1, size[1] * k - 1), radius=radius * k, outline=70, width=max(1, round(scale * k)))))
    out.alpha_composite(edge)
    middle = (size[0] / 2, size[1] / 2)
    shade = Image.new("RGBA", size, HALO + (0,))
    ImageDraw.Draw(shade).text(middle, text, font=fnt, fill=HALO + (210,), anchor="mm",
                               stroke_width=max(1, round(1.5 * scale)), stroke_fill=HALO + (210,))
    out.alpha_composite(shade.filter(ImageFilter.GaussianBlur(1.6 * scale)))
    ImageDraw.Draw(ink := Image.new("RGBA", size, (255, 255, 255, 0))).text(
        middle, text, font=fnt, fill=(255, 255, 255, 255), anchor="mm")
    out.alpha_composite(ink)
    return out


class Hud:
    """Draws frames of the card. Parts that only change with the card's content are drawn once."""

    def __init__(self, scale: float = 1.0):
        self.scale = scale
        self._key = None
        self._static = None

    def _parts(self, view: View):
        key = (view, self.scale)
        if key != self._key:
            maker = _notice_static if view.look == "notice" else _task_static
            self._static, self._key = maker(view, self.scale), key
        return self._static

    def size(self, view: View) -> tuple[int, int]:
        return self._parts(view)[0].size

    def eyes_at(self, view: View) -> tuple[int, int] | None:
        """Where the eyes sit in the card, so the renderer can work out where they should look."""
        return self._parts(view)[2] if view.look == "notice" else None

    def frame(self, view: View, now: float, gaze=None, openness: float = 1.0) -> Image.Image:
        static, rings, anchor = self._parts(view)
        out = static.copy()
        s = self.scale
        if view.look == "notice":
            eyes = _eyes(s, gaze, openness)
            out.alpha_composite(eyes, anchor)
            return out
        if rings:
            elapsed = view.elapsed(now)
            for sprite, speed in zip(rings, SPIN):
                turned = sprite.rotate(-speed * elapsed, resample=Image.Resampling.BICUBIC)
                out.alpha_composite(turned, (anchor[0] - turned.width // 2, anchor[1] - turned.height // 2))
        stamp = clock(view.elapsed(now))
        fnt = font("code", round(11 * s))
        layer = Image.new("RGBA", (round(fnt.getlength(stamp) + 8 * s), round(18 * s)), (0, 0, 0, 0))
        pen = ImageDraw.Draw(layer)
        pen.text((round(4 * s), round(2 * s)), stamp, font=fnt, fill=CYAN + (255,),
                 stroke_width=max(1, round(1.5 * s)), stroke_fill=HALO + (200,))
        out.alpha_composite(layer, (out.width - round((PAD + 8) * s) - layer.width, round(8 * s)))
        return out
