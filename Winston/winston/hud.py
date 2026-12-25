"""Winston's on-screen cards, drawn as images.

One look for everything he shows over other programs, in Winston's own colours (desk/assets/winston-theme.css):

* task: what he is doing, the step he is on, and the result.
* notice: what he is saying, and his notifications. His picture is on it, so it's clear who is talking.
* status: one line while he waits for a selection or watches the screen.
* point: the screen dimmed, with a clear box around the one thing he needs and a sentence beside it.
* ask: something he can't do without an answer. The only card that takes a click.

Rules: the first words say what is happening. Plain sentences, nothing under 14 px, glass dark enough that the
words read over a white page, and nothing that turns, blinks or glows. A shape goes with every colour.

The glass: a sheet of night blue, a little see-through, lighter at the top than the bottom, with a thin rim that
catches the light along its upper edge, a faint grain, and a soft shadow underneath. Every card has `MARGIN`
clear pixels around it for that shadow, so an image is `MARGIN` wider on each side than the card it shows.

Everything here is plain drawing (PIL). screenui puts the image on screen; tests use it without one.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFilter, ImageFont

WIDTH = 376                     # logical pixels; multiplied by the monitor's scale
PAD = 18
RADIUS = 14
SUPERSAMPLE = 4                 # shapes are drawn larger and scaled down, so they stay smooth
AVATAR = (46, 58)

MARGIN = 14                     # clear room around a card, for its shadow

SURFACE = (26, 44, 62)          # night blue; the bottom of the glass
SURFACE_TOP = (38, 62, 86)      # the top, where the light is
SURFACE_ALPHA = 234             # 92%: a page shows through faintly, and ivory still reads 7:1 over white
SHEEN = (165, 205, 255)         # a cool light falling on the top left corner
SHEEN_ALPHA = 58
RIM = (255, 255, 255)           # the edge, brightest along the top
RIM_ALPHA = (150, 34)           # ... top, bottom
SHADOW = (3, 10, 18)
SHADOW_ALPHA = 118
GRAIN = 9                       # how far the grain lifts or lowers a pixel, out of 255
EDGE = (92, 118, 134)
TRACK = (62, 84, 99)
IVORY = (245, 236, 220)
SOFT = (201, 200, 192)          # second-level text; 9:1 on the surface
SKY = (158, 204, 228)
AMBER = (248, 196, 135)
GREEN = (164, 214, 152)
CORAL = (246, 168, 144)
SADDLE = (133, 84, 54)
HALO = (2, 8, 12)               # the microphone tag's shadow
GLASS = (8, 22, 32)             # and its glass
DIM = (6, 14, 20, 150)          # over everything he doesn't need just now
BOX_ROOM, BOX_LINE = 7, 4       # clear space around the thing, and the box's line

BOXES = {"amber": AMBER, "yellow": (255, 226, 80), "green": (120, 226, 120), "blue": (110, 200, 255), "pink": (255, 130, 190)}


@dataclass(frozen=True)
class Look:
    """How he likes the cards (preferences.py). `LOOK` is replaced whole when he changes something."""

    size: float = 1.0
    corner: str = "top_left"
    stays: float = 1.0
    mic: bool = True
    dim: int = DIM[3]
    box: tuple = AMBER


LOOK = Look()

PHASES = ("working", "waiting", "talking", "notice", "done", "stopped", "problem")
STATUS_PHASES = ("selecting", "watching")
NOTICE_PHASES = {"talking", "notice"}
ACTIVE = {"working", "talking", "watching"}          # Esc twice stops these
COLOURS = {"working": SKY, "talking": SKY, "notice": SKY, "waiting": AMBER, "done": GREEN, "stopped": IVORY,
           "problem": CORAL, "selecting": AMBER, "watching": AMBER, "ask": AMBER}
LABELS = {"working": "Working on it", "waiting": "I need you", "talking": "Winston", "notice": "Winston",
          "done": "Done", "stopped": "Stopped", "problem": "I couldn't finish"}
HINTS = {"working": "To stop me, press Esc twice or tap my head.", "talking": "To stop me, press Esc twice or tap my head.",
         "waiting": "Open Winston to carry on."}
STATUS = {"selecting": ("Drag around what you want me to see", "Press Esc to cancel"),
          "watching": ("I'm watching your screen", "To stop me, press Esc twice")}

_FACES = {"strong": "seguisb.ttf", "body": "segoeui.ttf"}

MIC_SIZE = (96, 34)             # the microphone tag's smallest size
MIC_GLASS = 51                  # its glass is 20% opaque, so the screen behind stays readable


@dataclass(frozen=True)
class MicTag:
    """A word or two about the microphone for the renderer to flash. No text clears it at once."""

    text: str = ""
    painted: object = None       # an Event the renderer sets once the tag is off the screen


@dataclass(frozen=True)
class Ask:
    """Something waiting for his answer. No title takes the one with this id away."""

    id: str
    title: str = ""
    label: str = "I need your OK"
    until: float = 0.0


@dataclass(frozen=True)
class View:
    """What one frame of a card shows, taken from the overlay state."""

    phase: str
    lines: tuple = ()            # what he said or did, oldest first
    title: str = ""
    steps: int = 0
    expected: int = 0            # steps the last run of this task took; 0 when unknown
    started: float = 0.0
    ended: float = 0.0
    look: str = ""               # "task", "notice" or "status"; taken from the phase when not given
    aside: str = ""              # a notification that arrived while he was working
    seconds: float = 0.0         # how long he will watch

    def __post_init__(self):
        if self.look not in ("task", "notice", "status"):
            object.__setattr__(self, "look", "notice" if self.phase in NOTICE_PHASES
                               else "status" if self.phase in STATUS_PHASES else "task")

    @property
    def running(self) -> bool:
        return self.phase in ACTIVE and not self.ended

    def left(self, now: float) -> int:
        """Whole seconds of watching still to go."""
        return max(0, math.ceil(self.started + self.seconds - now)) if self.phase == "watching" else 0


def view_of(state) -> View:
    lines = tuple(line for line in (state.dialogue or "").split("\n\n") if line)
    return View(state.phase, lines, state.title, state.steps, state.expected, state.started, state.ended,
                "" if state.phase in STATUS_PHASES else state.look, state.aside, state.watch_seconds)


def progress(view: View) -> float | None:
    """Share of the task done, from finished steps against the last run. None when unknown."""
    if view.phase == "done":
        return 1.0
    if not view.expected or view.steps > view.expected:
        return None
    finished = max(0, view.steps - 1) if view.running else view.steps
    return finished / view.expected


@lru_cache(maxsize=96)
def font(face: str, px: int):
    try:
        return ImageFont.truetype(_FACES[face], max(6, px))
    except OSError:
        return ImageFont.load_default(size=max(6, px))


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
            lines[index] = line.rstrip(" .,;") + "…"
    return lines


def _smooth_mask(size, draw_shape):
    """A shape's alpha mask, drawn large and scaled down so its edges are smooth."""
    big = Image.new("L", (size[0] * SUPERSAMPLE, size[1] * SUPERSAMPLE), 0)
    draw_shape(ImageDraw.Draw(big), SUPERSAMPLE)
    return big.resize(size, Image.Resampling.LANCZOS)


# ---- the parts of a card

def symbol(name: str, side: int, colour) -> Image.Image:
    """A small shape that says the state without its colour."""
    k = side * SUPERSAMPLE / 20      # drawn on a 20 x 20 grid
    big = Image.new("L", (side * SUPERSAMPLE,) * 2, 0)
    pen = ImageDraw.Draw(big)
    at = lambda *points: [value * k for value in points]
    line = lambda points, width=2.4: pen.line(at(*points), fill=255, width=round(width * k), joint="curve")
    if name == "done":
        pen.ellipse(at(1, 1, 19, 19), fill=255)
        pen.line(at(5.6, 10.4, 8.8, 13.6, 14.6, 7), fill=0, width=round(2.4 * k), joint="curve")
    elif name == "problem":
        pen.polygon(at(10, 1.5, 19.4, 18.2, 0.6, 18.2), fill=255)
        pen.line(at(10, 7.4, 10, 12.4), fill=0, width=round(2.2 * k))
        pen.ellipse(at(8.8, 14, 11.2, 16.4), fill=0)
    elif name in ("waiting", "ask"):
        pen.ellipse(at(1, 1, 19, 19), fill=255)
        pen.line(at(10, 5, 10, 11.2), fill=0, width=round(2.4 * k))
        pen.ellipse(at(8.7, 13, 11.3, 15.6), fill=0)
    elif name == "stopped":
        pen.rounded_rectangle(at(3, 3, 17, 17), radius=3 * k, fill=255)
    elif name == "watching":
        pen.ellipse(at(-1, 3.2, 21, 21.6), fill=255)
        eye = Image.new("L", big.size, 0)
        ImageDraw.Draw(eye).ellipse(at(-1, -1.6, 21, 16.8), fill=255)
        big = Image.composite(big, Image.new("L", big.size, 0), eye)
        pen = ImageDraw.Draw(big)
        pen.ellipse(at(6, 6, 14, 14), fill=0)
        pen.ellipse(at(8, 8, 12, 12), fill=255)
    elif name == "selecting":
        for x, y, dx, dy in ((2, 2, 1, 1), (18, 2, -1, 1), (2, 18, 1, -1), (18, 18, -1, -1)):
            line((x + 6 * dx, y, x, y, x, y + 6 * dy))
    else:                             # working: an open ring with its leading edge, held still
        pen.arc(at(2, 2, 18, 18), -90, 180, fill=255, width=round(2.8 * k))
    out = Image.new("RGBA", (side, side), colour + (0,))
    out.putalpha(big.resize((side, side), Image.Resampling.LANCZOS))
    return out


@lru_cache(maxsize=8)
def avatar(width: int, height: int) -> Image.Image | None:
    """Winston in his arch, as on every page of his window. None when the picture isn't there."""
    from . import paths
    try:
        with Image.open(paths.ui_dir() / "winston-avatar.png") as source:
            figure = source.convert("RGBA")
            face = Image.new("RGB", figure.size, (234, 216, 196))    # the sand behind him on every page
            face.paste(figure, mask=figure.getchannel("A"))
    except OSError:
        return None
    share = min(face.width / width, face.height / height)
    crop = face.crop((round((face.width - width * share) / 2), 0,
                      round((face.width + width * share) / 2), round(height * share)))
    out = crop.resize((width, height), Image.Resampling.LANCZOS).convert("RGBA")
    out.putalpha(_smooth_mask((width, height), lambda d, k: (
        d.rounded_rectangle((0, 0, width * k - 1, height * k - 1), radius=width * k // 2, fill=255),
        d.rounded_rectangle((0, height * k // 2, width * k - 1, height * k - 1), radius=6 * k, fill=255))))
    return out


def _vertical(size, top: int, bottom: int) -> Image.Image:
    """An "L" image running from `top` at the first row to `bottom` at the last."""
    return Image.linear_gradient("L").resize(size, Image.Resampling.BILINEAR).point(
        lambda v: round(top + (bottom - top) * v / 255))


def glass(size, scale: float = 1.0, radius: float = RADIUS) -> Image.Image:
    """An empty card: the glass, its rim, its grain and its shadow, with MARGIN clear around it. Pixel sizes."""
    m = round(MARGIN * scale)
    whole = (size[0] + 2 * m, size[1] + 2 * m)
    shape = lambda **how: _smooth_mask(size, lambda d, k: d.rounded_rectangle(
        (0, 0, size[0] * k - 1, size[1] * k - 1), radius=radius * scale * k, **how))
    body = shape(fill=255)

    # the shadow: the same shape, blurred and a little lower
    out = Image.new("RGBA", whole, SHADOW + (0,))
    shade = Image.new("L", whole, 0)
    shade.paste(body.point(lambda v: v * SHADOW_ALPHA // 255), (m, m + round(4 * scale)))
    out.putalpha(shade.filter(ImageFilter.GaussianBlur(7 * scale)))

    # the sheet: lighter at the top, with a cool light on the top left corner
    top, bottom = SURFACE_TOP, SURFACE
    sheet = Image.merge("RGB", [_vertical(size, top[i], bottom[i]) for i in range(3)])
    side = max(size) * 2
    light = Image.radial_gradient("L").resize((side, side), Image.Resampling.BILINEAR)
    light = light.crop((side // 4, side // 4, side // 4 + size[0], side // 4 + size[1])).point(lambda v: (255 - v) * SHEEN_ALPHA // 255)
    sheet.paste(Image.new("RGB", size, SHEEN), mask=light)
    grain = Image.effect_noise(size, 24)
    sheet.paste(Image.new("RGB", size, (255, 255, 255)), mask=grain.point(lambda v: max(0, v - 128) * GRAIN // 128))
    sheet.paste(Image.new("RGB", size, (0, 0, 0)), mask=grain.point(lambda v: max(0, 128 - v) * GRAIN // 128))
    card = sheet.convert("RGBA")
    card.putalpha(body.point(lambda v: v * SURFACE_ALPHA // 255))

    # the rim: a hairline of light, strongest along the top edge
    ring = shape(outline=255, width=max(1, round(scale * SUPERSAMPLE)))
    rim = Image.new("RGBA", size, RIM + (0,))
    rim.putalpha(Image.composite(_vertical(size, *RIM_ALPHA), Image.new("L", size, 0), ring))
    card.alpha_composite(rim)
    out.alpha_composite(card, (m, m))
    return out


class _Sheet:
    """A card being laid out from the top down, in logical units scaled to the monitor."""

    def __init__(self, scale: float, width: float = WIDTH, left: float = PAD):
        self.s, self.width, self.left, self.y = scale, width, left, 0.0
        self.jobs = []                # drawn once the height is known

    def px(self, value) -> int:
        return round(value * self.s)

    def room(self) -> int:
        return self.px(self.width) - self.px(self.left) - self.px(PAD)

    def text(self, text, face, size, colour, *, gap=0.0, leading=1.36, max_lines=1, x=None):
        fnt = font(face, self.px(size))
        lines = wrap(text, fnt, self.room(), max_lines)
        self.y += gap if lines else 0
        for line in lines:
            self.jobs.append(("text", self.px(self.left if x is None else x), self.px(self.y), line, fnt, colour))
            self.y += size * leading
        return lines

    def paste(self, image, x, y):
        self.jobs.append(("image", self.px(x), self.px(y), image))

    def finish(self, height: float) -> Image.Image:
        size = (self.px(self.width), self.px(height))
        out = glass(size, self.s)
        m = self.px(MARGIN)
        pen = ImageDraw.Draw(out)
        for job in self.jobs:
            if job[0] == "text":
                pen.text((job[1] + m, job[2] + m), job[3], font=job[4], fill=job[5] + (255,))
            elif job[0] == "image":
                out.alpha_composite(job[3], (job[1] + m, job[2] + m))
            else:
                x0, y0, x1, y1 = job[1]
                pen.rounded_rectangle((x0 + m, y0 + m, x1 + m, y1 + m), radius=job[2], fill=job[3] + (255,))
        return out

    def bar(self, share: float, colour, gap: float):
        self.y += gap
        x0, x1, y0 = self.px(self.left), self.px(self.width - PAD), self.px(self.y)
        y1 = y0 + max(3, self.px(5))
        self.jobs.append(("bar", (x0, y0, x1, y1), (y1 - y0) / 2, TRACK))
        if share > 0:
            self.jobs.append(("bar", (x0, y0, x0 + max(y1 - y0, round((x1 - x0) * share)), y1), (y1 - y0) / 2, colour))
        self.y += 5


def _task_card(view: View, scale: float) -> Image.Image:
    colour, sheet = COLOURS[view.phase], _Sheet(scale)
    sheet.paste(symbol(view.phase, sheet.px(18), colour), PAD, 17)
    label = font("strong", sheet.px(15))
    sheet.jobs.append(("text", sheet.px(PAD + 27), sheet.px(15), LABELS[view.phase], label, colour))
    share = progress(view)
    if view.phase == "working" and view.steps:
        count = f"Step {view.steps} of {view.expected}" if share is not None else f"Step {view.steps}"
        small = font("body", sheet.px(14.5))
        sheet.jobs.append(("text", sheet.px(WIDTH - PAD) - round(small.getlength(count)), sheet.px(15.5), count, small, SOFT))
    sheet.y = 42
    title = view.title or (view.lines[0] if view.lines else "")
    sheet.text(title.rstrip("…. "), "strong", 18, IVORY, max_lines=2, leading=1.32)
    latest = view.lines[-1] if view.lines else ""
    if latest.rstrip("…. ") != title.rstrip("…. "):
        sheet.text(latest, "body", 16, IVORY if view.phase != "working" else SOFT, gap=5,
                   max_lines=2 if view.phase == "working" else 6)
    if view.phase == "working" and share is not None:
        sheet.bar(share, colour, 12)
    if view.aside:
        sheet.text(view.aside, "body", 15, AMBER, gap=12, max_lines=2)
    sheet.text(HINTS.get(view.phase, ""), "body", 14, SOFT, gap=11)
    return sheet.finish(sheet.y + 15)


def _notice_card(view: View, scale: float) -> Image.Image:
    left = PAD + AVATAR[0] + 15
    sheet = _Sheet(scale, left=left)
    face = avatar(sheet.px(AVATAR[0]), sheet.px(AVATAR[1]))
    if face:
        sheet.paste(face, PAD, 17)
    sheet.y = 14
    sheet.text(view.title or LABELS["notice"], "strong", 15, COLOURS.get(view.phase, SKY))
    shown = view.lines[-3:]
    for index, line in enumerate(shown):
        last = index == len(shown) - 1
        sheet.text(line, "body", 16.5 if last else 15, IVORY if last else SOFT, gap=3 if index == 0 else 7,
                   max_lines=6 if last else 2)
    if view.phase == "talking":
        sheet.text(HINTS["talking"], "body", 14, SOFT, gap=10, max_lines=2)
    return sheet.finish(max(sheet.y + 15, AVATAR[1] + 34))


def _status_card(view: View, scale: float, left: int) -> Image.Image:
    title, hint = STATUS[view.phase]
    if view.phase == "watching":
        hint = (f"{left} second{'' if left == 1 else 's'} left. " if left else "Finishing. ") + hint + "."
    fonts = font("strong", round(16.5 * scale)), font("body", round(14.5 * scale))
    # The widest countdown decides the width, so the card never changes size as it counts.
    widest = max(fonts[0].getlength(title), fonts[1].getlength(hint), fonts[1].getlength("88 seconds left. " + STATUS[view.phase][1] + "."))
    text_left = PAD + 24 + 14
    sheet = _Sheet(scale, width=widest / scale + text_left + PAD + 2, left=text_left)
    sheet.paste(symbol(view.phase, sheet.px(24), COLOURS[view.phase]), PAD, 20)
    sheet.y = 11
    sheet.text(title, "strong", 16.5, IVORY)
    sheet.text(hint, "body", 14.5, SOFT)
    return sheet.finish(64)


def ask_card(ask: Ask, more: int = 0, scale: float = 1.0) -> tuple[Image.Image, tuple]:
    """Something waiting for him, and where "Later" is on it. A click anywhere else opens Winston."""
    left = PAD + AVATAR[0] + 15
    sheet = _Sheet(scale, left=left)
    face = avatar(sheet.px(AVATAR[0]), sheet.px(AVATAR[1]))
    if face:
        sheet.paste(face, PAD, 17)
    sheet.y = 14
    sheet.text(ask.label, "strong", 15, AMBER)
    sheet.text(ask.title, "strong", 18, IVORY, gap=2, max_lines=3, leading=1.32)
    if more:
        sheet.text(f"And {more} more after this.", "body", 15, SOFT, gap=4)
    fnt = font("strong", sheet.px(15.5))
    top = sheet.y + 12
    wide = fnt.getlength("Open Winston") + sheet.px(32)
    sheet.jobs.append(("bar", (sheet.px(left), sheet.px(top), sheet.px(left) + round(wide), sheet.px(top + 36)), 9 * scale, SADDLE))
    sheet.jobs.append(("text", sheet.px(left + 16), sheet.px(top + 7), "Open Winston", fnt, IVORY))
    later = sheet.px(left) + round(wide) + sheet.px(18)
    sheet.jobs.append(("text", later, sheet.px(top + 7), "Later", fnt, SOFT))
    room, m = sheet.px(12), sheet.px(MARGIN)
    return sheet.finish(top + 36 + 17), (later - room + m, sheet.px(top) - room + m, later + round(fnt.getlength("Later")) + room + m, sheet.px(top + 36) + room + m)


def beside(screen, box, size, gap) -> tuple:
    """Where the words go: under the box, or above, right or left of it; never over it. All in screen pixels."""
    width, height = size
    left, top, right, bottom = screen
    across = min(max(box[0], left + gap), right - gap - width)
    down = min(max(box[1], top + gap), bottom - gap - height)
    for x, y in ((across, box[3] + gap), (across, box[1] - gap - height), (box[2] + gap, down), (box[0] - gap - width, down)):
        if left <= x and top <= y and x + width <= right and y + height <= bottom:
            return x, y
    return right - gap - width, bottom - gap - height       # the thing fills the screen, so the words sit on its corner


def point_image(screen, target, text: str, scale: float = 1.0) -> Image.Image:
    """One monitor's worth: dimmed, except for `target`, which has a box around it and the words next to it."""
    left, top, right, bottom = screen
    size = (right - left, bottom - top)
    room, line, radius = round(BOX_ROOM * scale), max(2, round(BOX_LINE * scale)), round(10 * scale)
    box = (max(left, target[0] - room), max(top, target[1] - room), min(right, target[2] + room), min(bottom, target[3] + room))
    spot = (box[0] - left, box[1] - top, box[2] - left, box[3] - top)
    out = Image.new("RGBA", size, (*DIM[:3], LOOK.dim))
    wide, high = spot[2] - spot[0], spot[3] - spot[1]
    if wide > 0 and high > 0:                      # a target off this monitor gets the words, but no hole
        radius = min(radius, wide // 2, high // 2)
        hole = _smooth_mask((wide, high), lambda d, k: d.rounded_rectangle((0, 0, wide * k - 1, high * k - 1), radius=radius * k, fill=255))
        out.paste(Image.new("RGBA", (wide, high), (0, 0, 0, 0)), spot[:2], hole)
        ring = Image.new("RGBA", (wide, high), LOOK.box + (0,))
        ring.putalpha(_smooth_mask((wide, high), lambda d, k: d.rounded_rectangle(
            (0, 0, wide * k - 1, high * k - 1), radius=radius * k, outline=255, width=line * k)))
        out.alpha_composite(ring, spot[:2])

    sheet = _Sheet(scale, left=PAD + AVATAR[0] + 15)
    face = avatar(sheet.px(AVATAR[0]), sheet.px(AVATAR[1]))
    if face:
        sheet.paste(face, PAD, 17)
    sheet.y = 15
    sheet.text(text, "strong", 17, IVORY, max_lines=7, leading=1.36)
    sheet.text("This goes away when you click, or press Esc.", "body", 14, SOFT, gap=8, max_lines=2)
    card = sheet.finish(max(sheet.y + 15, AVATAR[1] + 34))
    x, y = beside(screen, box, card.size, round(2 * scale))
    out.alpha_composite(card, (max(0, x - left), max(0, y - top)))
    return out


def mic_tag(text: str, scale: float = 1.0) -> Image.Image:
    """The microphone tag: white words on nearly clear glass, with a soft shadow so they read on white too."""
    fnt = font("body", round(15 * scale))
    width = max(round(MIC_SIZE[0] * scale), round(fnt.getlength(text) + 28 * scale))
    size = (width, round(MIC_SIZE[1] * scale))
    radius = 10 * scale
    out = Image.new("RGBA", size, GLASS + (0,))
    out.putalpha(_smooth_mask(size, lambda d, k: d.rounded_rectangle(
        (0, 0, size[0] * k - 1, size[1] * k - 1), radius=radius * k, fill=MIC_GLASS)))
    edge = Image.new("RGBA", size, RIM + (0,))
    ring = _smooth_mask(size, lambda d, k: d.rounded_rectangle(
        (0, 0, size[0] * k - 1, size[1] * k - 1), radius=radius * k, outline=255, width=max(1, round(scale * k))))
    edge.putalpha(Image.composite(_vertical(size, 110, 30), Image.new("L", size, 0), ring))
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
    """Draws a card, and draws it again only when what it says has changed."""

    def __init__(self, scale: float = 1.0):
        self.scale = scale
        self._key = self._image = None

    def frame(self, view: View, now: float) -> Image.Image:
        key = (view, view.left(now))
        if key != self._key:
            self._image = (_status_card(view, self.scale, view.left(now)) if view.look == "status"
                           else (_notice_card if view.look == "notice" else _task_card)(view, self.scale))
            self._key = key
        return self._image
