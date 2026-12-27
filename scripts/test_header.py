"""Offline checks on the header pictures and on how README.md picks one of them.

python -m unittest discover -s scripts -p "test_*.py"

Standard library only, so that the daily workflow can run them. Whether the files are what
header.py draws is a separate question: uv run scripts/header.py --check.
"""

from __future__ import annotations

import re
import unittest
from html.parser import HTMLParser
from pathlib import Path
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parent.parent
FILES = sorted((ROOT / "assets").glob("header-*.svg"))
SVG = "{http://www.w3.org/2000/svg}"
# Full addresses: github.com fills in a relative one, but the page that GitHub's API hands to
# the phone app keeps it as written, and the picture is then missing there.
PICTURES = "https://raw.githubusercontent.com/Dashtid/Dashtid/main/assets/"
# For a viewer that skips <picture>: drawn to read on a light page and on a dark one.
FALLBACK = ROOT / "assets" / "header-wide-any.svg"
THEMED = [path for path in FILES if path != FALLBACK]
MEDIA = re.compile(
    r"(?:\(min-width: (?P<width>\d+)px\) and )?"
    r"\(prefers-color-scheme: (?P<theme>light|dark)\)"
)


class Picture(HTMLParser):
    """The <source> and <img> elements of README.md, in order."""

    def __init__(self) -> None:
        super().__init__()
        self.sources: list[dict[str, str | None]] = []
        self.images: list[dict[str, str | None]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "source":
            self.sources.append(dict(attrs))
        elif tag == "img":
            self.images.append(dict(attrs))


class HeaderTest(unittest.TestCase):
    def setUp(self) -> None:
        self.picture = Picture()
        self.picture.feed((ROOT / "README.md").read_text(encoding="utf-8"))

    def test_the_page_uses_every_file_and_only_these(self) -> None:
        used = [source["srcset"] for source in self.picture.sources]
        self.assertCountEqual(used, [PICTURES + path.name for path in THEMED])
        self.assertEqual(len(self.picture.images), 1)
        self.assertEqual(self.picture.images[0]["src"], PICTURES + FALLBACK.name)
        self.assertTrue(FALLBACK.is_file())

    def test_each_theme_goes_from_wide_to_narrow(self) -> None:
        # A reader who fixed GitHub's theme gets the first source of that theme at every
        # width, so the first one has to be the picture that still reads when it shrinks.
        for theme in ("light", "dark"):
            with self.subTest(theme=theme):
                widths = []
                for source in self.picture.sources:
                    media = MEDIA.fullmatch(source["media"] or "")
                    self.assertIsNotNone(media, source["media"])
                    if media["theme"] == theme:
                        widths.append(int(media["width"] or 0))
                        self.assertIn(f"-{theme}.svg", source["srcset"] or "")
                self.assertEqual(widths, sorted(widths, reverse=True))
                self.assertEqual(widths[-1], 0)
                self.assertEqual(len(widths), len(THEMED) // 2)

    def test_the_files_hold_shapes_and_nothing_else(self) -> None:
        for path in FILES:
            with self.subTest(file=path.name):
                text = path.read_text(encoding="utf-8")
                root = ElementTree.fromstring(text)
                self.assertEqual(root.tag, f"{SVG}svg")
                self.assertEqual({child.tag for child in root}, {f"{SVG}path"})
                self.assertFalse([child for shape in root for child in shape])
                self.assertEqual(text.count("http"), 1, "only the xmlns address")
                self.assertNotRegex(text, r"\bon\w+=|url\(|<style|style=")

    def test_the_alternative_text_says_what_the_picture_says(self) -> None:
        alt = self.picture.images[0]["alt"]
        self.assertTrue(alt)
        for path in FILES:
            with self.subTest(file=path.name):
                root = ElementTree.parse(path).getroot()
                self.assertEqual(root.get("aria-label"), alt)


if __name__ == "__main__":
    unittest.main()
