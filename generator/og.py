"""Draw the link-preview images (Open Graph) and the favicon PNGs with Pillow.

LinkedIn, X and most chat apps only show a preview picture if og:image points
at a real PNG or JPEG, so these are generated at build time from the same text
as the pages. Change your name or a project title in site.json and the preview
images follow on the next build.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

FONT_DIR = Path(__file__).parent / "fonts"

WIDTH, HEIGHT = 1200, 630
LEFT = 84
RIGHT = WIDTH - 84

PAPER = "#FBFBF9"
INK = "#1D1B16"
MUTED = "#5F5B52"
RULE = "#D9D6CC"
GREEN = "#1F6A43"
OCHRE = "#A8772A"


def _font(name: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONT_DIR / name), size)


def _wrap(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont, width: int) -> list[str]:
    lines: list[str] = []
    line = ""
    for word in text.split():
        trial = f"{line} {word}".strip()
        if draw.textlength(trial, font=font) <= width or not line:
            line = trial
        else:
            lines.append(line)
            line = word
    if line:
        lines.append(line)
    return lines


def _fit(draw, text, font_name, sizes, width, max_lines):
    """Largest size from `sizes` at which the text fits in max_lines."""
    for size in sizes:
        font = _font(font_name, size)
        lines = _wrap(draw, text, font, width)
        if len(lines) <= max_lines:
            return font, lines
    return font, lines[:max_lines]


def _mark(draw: ImageDraw.ImageDraw, x: float, y: float, size: float, colour: str, weight: int) -> None:
    """The site mark: a W drawn as one line, like a peak in a spectrum."""
    pts = [(0.0, 0.18), (0.24, 0.84), (0.5, 0.36), (0.76, 0.84), (1.0, 0.18)]
    draw.line([(x + px * size, y + py * size) for px, py in pts], fill=colour, width=weight, joint="curve")
    r = weight / 2
    for px, py in (pts[0], pts[-1]):
        cx, cy = x + px * size, y + py * size
        draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=colour)


def render_og(path: Path, title: str, subtitle: str, kicker: str, footer: str) -> None:
    """Write a 1200x630 PNG.

    title     the large line (your name, or a project title)
    subtitle  one or two sentences under it
    kicker    small line above the title (empty on the home page)
    footer    small line at the bottom, usually the domain
    """
    scale = 2  # draw at 2x and downsample for smoother type
    img = Image.new("RGB", (WIDTH * scale, HEIGHT * scale), PAPER)
    draw = ImageDraw.Draw(img)

    def s(n: float) -> int:
        return int(round(n * scale))

    draw.rectangle([0, 0, s(14), s(HEIGHT)], fill=GREEN)

    text_width = s(RIGHT - LEFT)
    title_font, title_lines = _fit(draw, title, "Besley-SemiBold.ttf",
                                   [s(n) for n in (92, 82, 72, 64, 56)], text_width, 2)
    sub_font, sub_lines = _fit(draw, subtitle, "LibreFranklin-Regular.ttf",
                               [s(n) for n in (40, 36, 32)], text_width, 3)
    small = _font("LibreFranklin-SemiBold.ttf", s(26))
    small_regular = _font("LibreFranklin-Regular.ttf", s(26))

    # Lay the text out on baselines so the gaps stay even at any font size.
    title_size, sub_size = title_font.size, sub_font.size
    title_step = int(title_size * 1.08)
    sub_step = int(sub_size * 1.38)
    title_block = int(title_size * 0.76) + (len(title_lines) - 1) * title_step + int(title_size * 0.26)
    sub_block = int(sub_size * 0.74) + (len(sub_lines) - 1) * sub_step + int(sub_size * 0.24)
    gap = s(30)
    kicker_block = s(58) if kicker else 0
    block = kicker_block + title_block + gap + sub_block

    top = s(64)
    bottom = s(HEIGHT - 122)
    y = top + max(0, (bottom - top - block) // 2)

    if kicker:
        draw.text((s(LEFT), y + s(24)), kicker, font=small, fill=GREEN, anchor="ls")
        y += kicker_block
    baseline = y + int(title_size * 0.76)
    for line in title_lines:
        draw.text((s(LEFT), baseline), line, font=title_font, fill=INK, anchor="ls")
        baseline += title_step
    y += title_block + gap
    baseline = y + int(sub_size * 0.74)
    for line in sub_lines:
        draw.text((s(LEFT), baseline), line, font=sub_font, fill=MUTED, anchor="ls")
        baseline += sub_step

    rule_y = s(HEIGHT - 104)
    draw.line([(s(LEFT), rule_y), (s(RIGHT), rule_y)], fill=RULE, width=s(2))
    _mark(draw, s(LEFT), rule_y + s(26), s(40), GREEN, s(5))
    draw.text((s(LEFT + 58), rule_y + s(30)), footer, font=small_regular, fill=MUTED)

    img = img.resize((WIDTH, HEIGHT), Image.LANCZOS)
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path, "PNG", optimize=True)


def render_icon(path: Path, size: int) -> None:
    """Square app icon: the W mark on the accent green."""
    scale = 4
    big = size * scale
    img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle([0, 0, big - 1, big - 1], radius=int(big * 0.19), fill=GREEN)
    pad = big * 0.2
    _mark(draw, pad, pad * 0.96, big - 2 * pad, "#FBFBF9", max(2, int(big * 0.085)))
    img = img.resize((size, size), Image.LANCZOS)
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path, "PNG", optimize=True)
