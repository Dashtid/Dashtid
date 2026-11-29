"""Offline tests for oss_section.py: no network, fixed pull requests.

python -m unittest discover -s scripts -p "test_*.py"
"""

from __future__ import annotations

import http.client
import io
import json
import tempfile
import textwrap
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from typing import Self
from unittest import mock

import oss_section as oss
from oss_section import PullRequest, Repo, SectionError

AUTHOR = "someone"
ALPHA = Repo(
    "org/alpha",
    "alpha",
    what="Hardened the parser ({#1}); bounded the reader ({#2})",
    open="bounding the cache at [alpha]({pr:3})",
)
BETA = Repo("org/beta", "beta", what="One fix ({#10})")
GAMMA = Repo("org/gamma", "gamma", open="checks at [gamma]({open-prs:7,8})")
REPOS = [ALPHA, BETA, GAMMA]
GAMMA_LIST = "https://github.com/org/gamma/pulls?q=is%3Apr+is%3Aopen+author%3Asomeone"


def merged(
    slug: str, number: int, title: str = "t", when: str = "2026-01-01"
) -> PullRequest:
    return PullRequest(slug, number, title, merged_at=f"{when}T00:00:00Z")


def opened(slug: str, number: int, title: str = "open one") -> PullRequest:
    return PullRequest(slug, number, title)


MERGED = [merged("org/alpha", 1), merged("org/alpha", 2), merged("org/beta", 10)]
OPEN = [opened("org/alpha", 3), opened("org/gamma", 7), opened("org/gamma", 8)]


def page(section: str) -> str:
    return f"# Title\n\n{oss.START}\n\n{section}\n\n{oss.END}\n\nAfter.\n"


def row(text: str, name: str) -> str:
    return next(line for line in text.splitlines() if line.startswith(f"| [{name}]"))


def sentence(text: str) -> str:
    return " ".join(text.split("\n\n")[2].split())


class RenderTest(unittest.TestCase):
    def test_headline_table_and_sentence(self) -> None:
        out = oss.render(AUTHOR, REPOS, MERGED, OPEN)
        self.assertEqual((out.merged, out.projects, out.open), (3, 2, 3))
        lines = out.text.splitlines()
        self.assertEqual(
            lines[0], "**3 merged pull requests into 2 open-source projects:**"
        )
        self.assertEqual(
            row(out.text, "alpha"),
            "| [alpha](https://github.com/org/alpha) | 2 | Hardened the parser "
            "([#1](https://github.com/org/alpha/pull/1)); bounded the reader "
            "([#2](https://github.com/org/alpha/pull/2)) |",
        )
        self.assertEqual(
            sentence(out.text),
            "Open PRs: bounding the cache at [alpha](https://github.com/org/alpha/pull/3) "
            f"and checks at [gamma]({GAMMA_LIST}).",
        )
        self.assertEqual(out.notes, [])

    def test_rows_sort_by_count_then_listed_order(self) -> None:
        more = [*MERGED, merged("org/beta", 11), merged("org/beta", 12)]
        out = oss.render(AUTHOR, REPOS, more, [])
        rows = [line for line in out.text.splitlines() if line.startswith("| [")]
        self.assertTrue(rows[0].startswith("| [beta]"))
        self.assertTrue(rows[1].startswith("| [alpha]"))

    def test_ties_keep_the_listed_order(self) -> None:
        out = oss.render(AUTHOR, [BETA, ALPHA], [*MERGED, merged("org/beta", 11)], [])
        rows = [line for line in out.text.splitlines() if line.startswith("| [")]
        self.assertTrue(rows[0].startswith("| [beta]"))

    def test_an_undescribed_merge_is_added_as_a_bare_link(self) -> None:
        extra = merged("org/beta", 11, "fix(io): a title", "2026-02-01")
        out = oss.render(AUTHOR, REPOS, [*MERGED, extra], [])
        self.assertEqual(
            row(out.text, "beta"),
            "| [beta](https://github.com/org/beta) | 2 | One fix "
            "([#10](https://github.com/org/beta/pull/10)); also "
            "[#11](https://github.com/org/beta/pull/11) |",
        )
        self.assertTrue(any("org/beta" in note for note in out.notes))

    def test_no_text_from_github_reaches_the_page(self) -> None:
        title = "Add <img src=x>, *bold*, __init__.py and http://example.invalid"
        out = oss.render(
            AUTHOR,
            REPOS,
            [*MERGED, merged("org/beta", 11, title), merged("org/gamma", 5, title)],
            [opened("org/beta", 20, title), opened("org/beta", 21, title)],
        )
        for fragment in ("img", "bold", "__init__", "example.invalid", "Add "):
            self.assertNotIn(fragment, out.text)

    def test_repo_without_what_lists_links(self) -> None:
        extra = [merged("org/gamma", 5, "Add a check"), merged("org/gamma", 6)]
        out = oss.render(AUTHOR, REPOS, [*MERGED, *extra], [])
        self.assertEqual(
            row(out.text, "gamma"),
            "| [gamma](https://github.com/org/gamma) | 2 | "
            "[#5](https://github.com/org/gamma/pull/5), "
            "[#6](https://github.com/org/gamma/pull/6) |",
        )

    def test_what_naming_an_unmerged_pull_request_fails(self) -> None:
        with self.assertRaises(SectionError):
            oss.render(
                AUTHOR, REPOS, [merged("org/alpha", 1), merged("org/beta", 10)], []
            )

    def test_stale_open_text_falls_back_to_a_plain_link(self) -> None:
        out = oss.render(AUTHOR, REPOS, MERGED, [opened("org/alpha", 4)])
        self.assertEqual(
            sentence(out.text),
            "Open PRs: [alpha](https://github.com/org/alpha/pull/4).",
        )
        self.assertTrue(any("no longer matches" in note for note in out.notes))

    def test_open_text_with_an_extra_open_pull_request(self) -> None:
        out = oss.render(
            AUTHOR, REPOS, MERGED, [opened("org/alpha", 3), opened("org/alpha", 9)]
        )
        self.assertEqual(
            sentence(out.text),
            "Open PRs: bounding the cache at [alpha](https://github.com/org/alpha/pull/3), "
            "plus [alpha](https://github.com/org/alpha/pull/9).",
        )

    def test_a_list_text_needs_exactly_the_open_set(self) -> None:
        more = [opened("org/gamma", 7), opened("org/gamma", 8), opened("org/gamma", 9)]
        out = oss.render(AUTHOR, REPOS, MERGED, more)
        self.assertEqual(sentence(out.text), f"Open PRs: [gamma]({GAMMA_LIST}).")
        self.assertTrue(any("org/gamma" in note for note in out.notes))
        fewer = oss.render(AUTHOR, REPOS, MERGED, [opened("org/gamma", 7)])
        self.assertEqual(
            sentence(fewer.text),
            "Open PRs: [gamma](https://github.com/org/gamma/pull/7).",
        )
        other = oss.render(AUTHOR, REPOS, MERGED, [opened("org/gamma", 40)])
        self.assertNotIn("checks at", other.text)

    def test_several_plain_open_pull_requests_link_the_list(self) -> None:
        out = oss.render(
            AUTHOR, REPOS, MERGED, [opened("org/beta", 20), opened("org/beta", 21)]
        )
        self.assertIn(
            "[beta](https://github.com/org/beta/pulls?q=is%3Apr+is%3Aopen"
            "+author%3Asomeone)",
            out.text,
        )

    def test_no_open_pull_requests_means_no_sentence(self) -> None:
        out = oss.render(AUTHOR, REPOS, MERGED, [])
        self.assertNotIn("Open PRs", out.text)
        self.assertEqual(len(out.text.split("\n\n")), 2)

    def test_unlisted_repositories_are_counted_not_shown(self) -> None:
        stray_merged, stray_open = merged("elsewhere/x", 1), opened("elsewhere/x", 2)
        out = oss.render(AUTHOR, REPOS, [*MERGED, stray_merged], [*OPEN, stray_open])
        self.assertNotIn("elsewhere", out.text)
        self.assertEqual(out.unlisted, [stray_merged])
        self.assertEqual(out.unlisted_open, [stray_open])
        self.assertEqual((out.merged, out.open), (3, 3))

    def test_listed_slugs_match_without_case(self) -> None:
        out = oss.render(AUTHOR, REPOS, [*MERGED[:2], merged("Org/Beta", 10)], [])
        self.assertEqual(out.projects, 2)

    def test_singular_headline(self) -> None:
        out = oss.render(AUTHOR, [BETA], [merged("org/beta", 10)], [])
        self.assertTrue(
            out.text.startswith("**1 merged pull request into 1 open-source project:**")
        )

    def test_nothing_merged_fails(self) -> None:
        with self.assertRaises(SectionError):
            oss.render(AUTHOR, [GAMMA], [], [])


class WrapTest(unittest.TestCase):
    def test_no_wrapped_line_starts_a_block(self) -> None:
        link = "[c](https://github.com/org/c/pulls?q=" + "x" * 60 + ")"
        risky = 0
        for pad in range(30):
            text = "Open PRs: " + "w" * pad + " " + ("word " * 14) + "- " + link + "."
            naive = textwrap.wrap(
                text, width=oss.WIDTH, break_long_words=False, break_on_hyphens=False
            )
            risky += any(oss.BLOCK_START.match(line) for line in naive[1:])
            for line in oss.wrap(text).splitlines()[1:]:
                self.assertIsNone(oss.BLOCK_START.match(line), line)
        self.assertGreater(risky, 0, "the cases never produced a line that needs care")

    def test_block_starts_are_recognised(self) -> None:
        for line in [
            "-",
            "- x",
            "==",
            "***",
            "___",
            "_ _ _",
            "** *",
            "-- -",
            "__ __",
            "```",
            "~~~",
            "<b>",
            "# h",
            "> q",
            "1. x",
        ]:
            self.assertIsNotNone(oss.BLOCK_START.match(line), line)
        for line in ["word", "[a](b)", "x - y", "2026 was"]:
            self.assertIsNone(oss.BLOCK_START.match(line), line)


class SearchTest(unittest.TestCase):
    def fake(self, *bodies: dict) -> list[str]:
        """Serve the given JSON bodies in order; return the URLs that were asked for."""

        asked: list[str] = []
        pages = iter(bodies)

        class Response(io.BytesIO):
            def __enter__(self) -> Self:
                return self

            def __exit__(self, *_: object) -> None:
                self.close()

        def urlopen(request: urllib.request.Request, timeout: float) -> Response:
            asked.append(request.full_url)
            return Response(json.dumps(next(pages)).encode())

        patcher = mock.patch.object(oss.urllib.request, "urlopen", urlopen)
        patcher.start()
        self.addCleanup(patcher.stop)
        return asked

    def fail_with(self, error: BaseException) -> None:
        def urlopen(request: urllib.request.Request, timeout: float) -> None:
            raise error

        patcher = mock.patch.object(oss.urllib.request, "urlopen", urlopen)
        patcher.start()
        self.addCleanup(patcher.stop)

    @staticmethod
    def item(slug: str, number: int, merged_at: str | None = None) -> dict:
        return {
            "number": number,
            "title": f"pr {number}",
            "html_url": f"https://github.com/{slug}/pull/{number}",
            "repository_url": f"{oss.REPOS_PREFIX}{slug}",
            "pull_request": {"merged_at": merged_at},
        }

    @staticmethod
    def body(total: int, items: list[dict], incomplete: bool = False) -> dict:
        return {"total_count": total, "incomplete_results": incomplete, "items": items}

    def test_reads_every_page_in_a_stable_order(self) -> None:
        first = [self.item("org/a", n, "2026-01-01T00:00:00Z") for n in range(100)]
        asked = self.fake(
            self.body(101, first), self.body(101, [self.item("org/a", 100)])
        )
        found = oss.search("author:x is:pr", token=None)
        self.assertEqual(len(found), 101)
        self.assertEqual(
            found[0], PullRequest("org/a", 0, "pr 0", "2026-01-01T00:00:00Z")
        )
        self.assertEqual(len(asked), 2)
        self.assertIn("page=2", asked[1])
        self.assertIn("sort=created", asked[0])
        self.assertIn("order=asc", asked[0])

    def test_incomplete_or_short_results_fail(self) -> None:
        self.fake(self.body(1, [], incomplete=True))
        with self.assertRaises(SectionError):
            oss.search("q", token=None)
        self.fake(self.body(2, [self.item("o/a", 1)]))
        with self.assertRaises(SectionError):
            oss.search("q", token=None)

    def test_a_body_that_is_not_json_fails(self) -> None:
        class Response(io.BytesIO):
            def __enter__(self) -> Self:
                return self

            def __exit__(self, *_: object) -> None:
                self.close()

        def urlopen(request: urllib.request.Request, timeout: float) -> Response:
            return Response(b"<html>")

        with (
            mock.patch.object(oss.urllib.request, "urlopen", urlopen),
            self.assertRaises(SectionError),
        ):
            oss.search("q", token=None)

    def test_a_result_returned_twice_fails(self) -> None:
        self.fake(self.body(2, [self.item("o/a", 1), self.item("O/A", 1)]))
        with self.assertRaises(SectionError):
            oss.search("q", token=None)

    def test_an_unreadable_result_fails_without_naming_it(self) -> None:
        odd = {"number": 5, "html_url": "https://github.com/hidden/repo/pull/5"}
        self.fake(self.body(1, [odd]))
        with self.assertRaises(SectionError) as caught:
            oss.search("q", token=None)
        self.assertNotIn("hidden", str(caught.exception))

    def test_network_failures_are_section_errors(self) -> None:
        for error in (
            urllib.error.URLError("no route"),
            http.client.RemoteDisconnected("closed"),
            ConnectionResetError("reset"),
            TimeoutError("slow"),
            http.client.IncompleteRead(b""),
            http.client.BadStatusLine("x"),
        ):
            with self.subTest(error=type(error).__name__):
                self.fail_with(error)
                with self.assertRaises(SectionError):
                    oss.search("q", token=None)

    def test_main_exits_2_when_the_search_fails(self) -> None:
        self.fail_with(http.client.RemoteDisconnected("closed"))
        with mock.patch("sys.stderr", new_callable=io.StringIO) as err:
            self.assertEqual(oss.main(["--check"]), 2)
        self.assertIn("search failed", err.getvalue())


class PageTest(unittest.TestCase):
    def test_splice_replaces_only_the_section(self) -> None:
        self.assertEqual(oss.splice(page("old text"), "new text"), page("new text"))

    def test_missing_or_doubled_markers_fail(self) -> None:
        with self.assertRaises(SectionError):
            oss.splice("no markers here\n", "x")
        with self.assertRaises(SectionError):
            oss.splice(page("a") + oss.START, "x")
        with self.assertRaises(SectionError):
            oss.splice(f"{oss.END}\n{oss.START}\n", "x")

    def test_guard_refuses_to_drop_a_merge_already_shown(self) -> None:
        shown = page(oss.render(AUTHOR, REPOS, MERGED, []).text)
        oss.guard_shrink(shown, REPOS, MERGED)
        with self.assertRaises(SectionError):
            oss.guard_shrink(shown, REPOS, MERGED[1:])

    def test_guard_ignores_a_repository_taken_off_the_list(self) -> None:
        shown = page(oss.render(AUTHOR, REPOS, MERGED, []).text)
        oss.guard_shrink(shown, [ALPHA, GAMMA], MERGED[:2])

    def test_guard_reads_the_address_not_the_label(self) -> None:
        shown = page(
            "| [alpha](https://github.com/org/alpha) | 1 | "
            "x ([#41](https://github.com/org/alpha/pull/1)) |"
        )
        oss.guard_shrink(shown, REPOS, MERGED)
        with self.assertRaises(SectionError):
            oss.guard_shrink(shown, REPOS, MERGED[1:])

    def test_write_on_its_own_output_changes_nothing(self) -> None:
        text = oss.render(AUTHOR, REPOS, MERGED, OPEN).text
        once = oss.splice(page("old"), text)
        self.assertEqual(oss.splice(once, text), once)


class ConfigTest(unittest.TestCase):
    def load(self, text: str) -> tuple[str, list[Repo]]:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "oss.toml"
            path.write_text(text, encoding="utf-8")
            return oss.load_config(path)

    def test_valid_config(self) -> None:
        author, repos = self.load(
            'author = "someone"\n[[repo]]\nslug = "org/alpha"\nname = "alpha"\n'
            'what = "x ({#1})"\nopen = "y at [alpha]({open-prs:2,3})"\n'
        )
        self.assertEqual(author, "someone")
        self.assertEqual(
            repos,
            [Repo("org/alpha", "alpha", "x ({#1})", "y at [alpha]({open-prs:2,3})")],
        )

    def test_bad_configs_fail(self) -> None:
        head = 'author = "someone"\n[[repo]]\nslug = "org/a"\nname = "a"\n'
        bad = [
            '[[repo]]\nslug = "org/alpha"\nname = "alpha"\n',
            'author = "someone"\n[[repo]]\nslug = "no-slash"\nname = "x"\n',
            head + '[[repo]]\nslug = "ORG/A"\nname = "b"\n',
            head + 'what = "see {open-prs:1}"\n',
            head + 'what = "a {#x} typo"\n',
            head + 'what = "a | pipe"\n',
            head + 'notes = "unknown key"\n',
            head + 'open = "names nothing at [a]({open-prs})"\n',
            head + 'open = "no placeholder at all"\n',
            head + 'what = "see [#9](https://github.com/org/a/pull/9) ({#1})"\n',
            head + 'what = "a label that disagrees ([#2]({pr:1}))"\n',
            'author = "someone"\n',
        ]
        for text in bad:
            with self.subTest(text=text), self.assertRaises(SectionError):
                self.load(text)

    def test_the_real_config_loads(self) -> None:
        author, repos = oss.load_config(oss.CONFIG)
        self.assertTrue(author)
        self.assertTrue(repos)


if __name__ == "__main__":
    unittest.main()
