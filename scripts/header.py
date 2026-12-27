# /// script
# requires-python = ">=3.11"
# dependencies = ["brotli==1.2.1", "fonttools==4.69.1", "uharfbuzz==0.57.0"]
# ///
"""Draw the heading of README.md: one line of type and the rule under it, as SVG files.

    uv run scripts/header.py            write the files in assets/
    uv run scripts/header.py --check    exit 1 if a file differs from what this draws

A picture in a README cannot load a font, so every letter is drawn as a shape, in Geist,
the typeface of dashti.se (assets/fonts: @fontsource-variable/geist 5.3.1, SIL Open Font
License). The rule stands in for the hairline GitHub puts under a heading. It takes one
step up right after the last letter and ends in a square point, like the dot on an i.

There are three sizes, each drawn at the width GitHub gives a profile README: 846 px in a
window of 1280 px or more, 590 px in one of 960 or 1024 px, and 308 px on a phone of
390 px. Each comes in a light and a dark version, in GitHub's own colours. README.md picks
one with <picture>; the wide sources come first there, because GitHub's script drops the
width from every media query when a reader has fixed the theme, and the first source of
that theme then wins at every width.

A seventh file, header-wide-any.svg, is for a viewer that skips <picture> and shows only its
<img>: its grey and its blue read on a white page and on a dark one.
"""

from __future__ import annotations

import argparse
import io
import math
import sys
from dataclasses import dataclass
from pathlib import Path

import uharfbuzz as hb
from fontTools.ttLib import TTFont

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
FONT = ASSETS / "fonts" / "geist-latin-wght-normal.woff2"

TITLE = "Product security for medical software"


@dataclass(frozen=True)
class Theme:
    ink: str
    rule: str
    accent: str
    weight: int  # light letters on a dark page look heavier than they are


THEMES = {
    "light": Theme(ink="#1f2328", rule="#d1d9e0", accent="#0969da", weight=600),
    "dark": Theme(ink="#f0f6fc", rule="#3d444d", accent="#4493f8", weight=570),
    "any": Theme(ink="#717b86", rule="#848d97", accent="#1f6feb", weight=600),
}


@dataclass(frozen=True)
class Art:
    width: int
    height: int
    size: float  # of the type, in px
    lines: tuple[str, ...]
    baselines: tuple[float, ...]


ARTS = {
    "wide": Art(846, 60, 36, (TITLE,), (34,)),
    "medium": Art(590, 54, 30, (TITLE,), (29,)),
    "phone": Art(308, 86, 28, ("Product security", "for medical software"), (27, 60)),
}

FILES = [(size, theme) for size in ARTS for theme in ("light", "dark")]
FILES.append(("wide", "any"))

STEP = 8  # up and along, so the rule rises at 45 degrees
GAP = 7.5  # from the last letter to the step; the half puts the slope on pixel centres
POINT = 5  # the side of the square


def number(value: float) -> str:
    text = f"{value:.2f}".rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


class Face:
    """A variable font, and text set in it as path data."""

    def __init__(self, path: Path) -> None:
        font = TTFont(str(path))
        font.flavor = None  # HarfBuzz reads the plain font, not the compressed one
        raw = io.BytesIO()
        font.save(raw)
        self.face = hb.Face(raw.getvalue())
        self.known = font.getBestCmap()

    def outline(
        self, text: str, size: float, weight: int, x: float, y: float
    ) -> tuple[str, float]:
        """One line of text on the baseline y, and where its last letter ends.

        The box of the first letter starts at x.
        """

        missing = sorted({char for char in text if ord(char) not in self.known})
        if missing:
            raise ValueError(f"not in the font: {missing}")
        font = hb.Font(self.face)
        font.set_variations({"wght": weight})
        buffer = hb.Buffer()
        buffer.add_str(text)
        buffer.guess_segment_properties()
        hb.shape(font, buffer, {"kern": True, "liga": False})
        scale = size / self.face.upem
        tracking = -0.025 * size
        out: list[str] = []
        right = x
        glyphs = zip(buffer.glyph_infos, buffer.glyph_positions, strict=True)
        for glyph, position in glyphs:
            font.draw_glyph(glyph.codepoint, pen(out, x, y, scale), None)
            if ink := font.get_glyph_extents(glyph.codepoint):
                right = x + (ink.x_bearing + ink.width) * scale
            x += position.x_advance * scale + tracking
        return "".join(out), right


def pen(out: list[str], x: float, y: float, scale: float) -> hb.DrawFuncs:
    """A HarfBuzz pen that writes SVG path commands into out."""

    def command(letter: str, values: tuple[float, ...]) -> None:
        pairs = zip(values[::2], values[1::2], strict=True)
        points = (f"{number(x + a * scale)} {number(y - b * scale)}" for a, b in pairs)
        out.append(letter + " ".join(points))

    funcs = hb.DrawFuncs()
    funcs.set_move_to_func(lambda *v: command("M", v[:2]))
    funcs.set_line_to_func(lambda *v: command("L", v[:2]))
    funcs.set_quadratic_to_func(lambda *v: command("Q", v[:4]))
    funcs.set_cubic_to_func(lambda *v: command("C", v[:6]))
    funcs.set_close_path_func(lambda *_: out.append("Z"))
    return funcs


def draw(face: Face, art: Art, theme: Theme) -> str:
    """One file: the heading and the rule under it."""

    letters, right = "", 0.0
    for line, baseline in zip(art.lines, art.baselines, strict=True):
        path, right = face.outline(
            line, art.size, theme.weight, -art.size / 24, baseline
        )
        letters += path
    low = art.height - 1.5  # on half a pixel, so that a 1 px line stays sharp
    high = low - STEP
    step = math.floor(right) + GAP
    end = art.width - POINT
    rule = f"M0 {number(low)}H{number(step)}L{number(step + STEP)} {number(high)}H{end}"
    point = f"M{end} {number(high - POINT / 2)}h{POINT}v{POINT}h-{POINT}z"
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{art.width}" '
        f'height="{art.height}" viewBox="0 0 {art.width} {art.height}" role="img" '
        f'aria-label="{TITLE}">'
        f'<path fill="{theme.ink}" d="{letters}"/>'
        f'<path fill="none" stroke="{theme.rule}" d="{rule}"/>'
        f'<path fill="{theme.accent}" d="{point}"/></svg>\n'
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="exit 1 on a difference")
    args = parser.parse_args(argv)
    face = Face(FONT)
    stale = 0
    for size, theme in FILES:
        target = ASSETS / f"header-{size}-{theme}.svg"
        text = draw(face, ARTS[size], THEMES[theme])
        if target.exists() and target.read_text(encoding="utf-8") == text:
            print(f"[+] {target.name} is current")
        elif args.check:
            print(f"[-] {target.name} differs from this script", file=sys.stderr)
            stale = 1
        else:
            target.write_text(text, encoding="utf-8", newline="")
            print(f"[+] {target.name} written, {len(text)} bytes")
    return stale


if __name__ == "__main__":
    sys.exit(main())
