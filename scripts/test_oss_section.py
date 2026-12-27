"""Offline tests for oss_section.py: no network, fixed pull requests.

python -m unittest discover -s scripts -p "test_*.py"
"""

from __future__ import annotations

import http.client
import io
import json
import tempfile
import unittest
import urllib.error
import urllib.request
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from typing import Self
from unittest import mock

import oss_section as oss
from oss_section import PullRequest, Repo, SectionError

REPOS = [
    Repo("org/alpha", "Alpha"),
    Repo("org/beta"),
    Repo("org/gamma", "Gamma"),
]
MERGED = [
    PullRequest("org/alpha", 1),
    PullRequest("org/alpha", 2),
    PullRequest("org/beta", 10),
]
LINK = (
    "https://github.com/search"
    "?q=is%3Apr+is%3Amerged+author%3Ax+-user%3Ax&type=pullrequests"
)
LINE = (
    f"[**3 pull requests**]({LINK}) merged into 2 open-source projects, "
    "among them the SBOM and vulnerability tool Alpha."
)


def page(section: str) -> str:
    return f"# Title\n\n{oss.START}\n\n{section}\n\n{oss.END}\n\nAfter.\n"


class RenderTest(unittest.TestCase):
    def test_the_line_counts_pull_requests_and_projects(self) -> None:
        out = oss.render("x", REPOS, MERGED)
        self.assertEqual(out.text, LINE)
        self.assertEqual((out.merged, out.projects), (3, 2))
        self.assertEqual(out.unlisted, [])

    def test_unlisted_repositories_are_kept_apart(self) -> None:
        stray = PullRequest("elsewhere/x", 1, "a title")
        out = oss.render("x", REPOS, [*MERGED, stray])
        self.assertEqual(out.text, LINE)
        self.assertEqual(out.unlisted, [stray])

    def test_listed_slugs_match_without_case(self) -> None:
        out = oss.render("x", REPOS, [*MERGED, PullRequest("Org/Beta", 11)])
        self.assertEqual((out.merged, out.projects), (4, 2))

    def test_singular_and_nothing_to_name(self) -> None:
        out = oss.render("x", REPOS, MERGED[2:])
        self.assertEqual(
            out.text, f"[**1 pull request**]({LINK}) merged into 1 open-source project."
        )

    def test_a_tool_is_named_once_a_pull_request_is_merged_there(self) -> None:
        repos = [*REPOS, Repo("org/delta", "Delta")]
        for extra, ending in (
            ([], "tool Alpha."),
            ([("org/gamma", 1)], "tools Alpha and Gamma."),
            ([("org/delta", 1), ("org/gamma", 1)], "tools Alpha, Gamma and Delta."),
        ):
            with self.subTest(ending=ending):
                merged = [*MERGED, *(PullRequest(*pr) for pr in extra)]
                text = oss.render("x", repos, merged).text
                self.assertTrue(
                    text.endswith(f", among them the SBOM and vulnerability {ending}"),
                    text,
                )

    def test_the_link_asks_github_the_question_the_count_came_from(self) -> None:
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(LINK).query)
        self.assertEqual(query["q"], [oss.merged_query("x")])

    def test_nothing_merged_fails(self) -> None:
        with self.assertRaises(SectionError):
            oss.render("x", REPOS, [PullRequest("elsewhere/x", 1)])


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
    def item(slug: str, number: int) -> dict:
        return {
            "number": number,
            "title": f"pr {number}",
            "html_url": f"https://github.com/{slug}/pull/{number}",
            "repository_url": f"{oss.REPOS_PREFIX}{slug}",
            "pull_request": {"merged_at": "2026-01-01T00:00:00Z"},
        }

    @staticmethod
    def body(total: int, items: list[dict], incomplete: bool = False) -> dict:
        return {"total_count": total, "incomplete_results": incomplete, "items": items}

    def test_reads_every_page_in_a_stable_order(self) -> None:
        first = [self.item("org/a", n) for n in range(100)]
        asked = self.fake(
            self.body(101, first), self.body(101, [self.item("org/a", 100)])
        )
        found = oss.search("author:x is:pr", token=None)
        self.assertEqual(len(found), 101)
        self.assertEqual(found[0], PullRequest("org/a", 0, "pr 0"))
        self.assertEqual(len(asked), 2)
        self.assertIn("page=2", asked[1])
        self.assertIn("sort=created", asked[0])
        self.assertIn("order=asc", asked[0])

    def test_asks_for_merged_pull_requests_outside_the_author_s_own(self) -> None:
        asked = self.fake(self.body(0, []))
        self.assertEqual(oss.fetch("someone", token=None), [])
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(asked[0]).query)["q"]
        self.assertEqual(query, ["is:pr is:merged author:someone -user:someone"])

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

    def test_guard_refuses_a_count_that_falls(self) -> None:
        oss.guard_shrink(page(LINE), 3)
        oss.guard_shrink(page(LINE), 4)
        with self.assertRaises(SectionError):
            oss.guard_shrink(page(LINE), 2)

    def test_guard_reads_only_between_the_markers(self) -> None:
        oss.guard_shrink(page("nothing yet") + "99 pull requests\n", 3)

    def test_write_on_its_own_output_changes_nothing(self) -> None:
        once = oss.splice(page("old"), LINE)
        self.assertEqual(oss.splice(once, LINE), once)


class MainTest(unittest.TestCase):
    def run_main(self, readme: str, merged: list[PullRequest], *argv: str):
        """Exit code, output and the README afterwards, for one run of main()."""

        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "README.md"
            target.write_text(readme, encoding="utf-8", newline="")
            out, err = io.StringIO(), io.StringIO()
            with (
                mock.patch.object(oss, "README", target),
                mock.patch.object(oss, "load_config", lambda path: ("x", REPOS)),
                mock.patch.object(oss, "fetch", lambda author, token: merged),
                redirect_stdout(out),
                redirect_stderr(err),
            ):
                code = oss.main(list(argv))
            return code, out.getvalue(), err.getvalue(), target.read_bytes().decode()

    def test_check_then_write_then_check(self) -> None:
        code, _, err, after = self.run_main(page("old"), MERGED, "--check")
        self.assertEqual((code, after), (1, page("old")))
        self.assertIn("differs", err)
        code, _, _, after = self.run_main(page("old"), MERGED, "--write")
        self.assertEqual((code, after), (0, page(LINE)))
        code, _, _, _ = self.run_main(page(LINE), MERGED, "--check")
        self.assertEqual(code, 0)

    def test_the_log_counts_what_is_left_out_and_never_names_it(self) -> None:
        stray = PullRequest("hidden/repo", 5, "a secret title")
        code, out, err, after = self.run_main(page(LINE), [*MERGED, stray], "--write")
        self.assertEqual((code, after), (0, page(LINE)))
        self.assertIn("elsewhere 1", out)
        for text in (out, err, after):
            self.assertNotIn("hidden", text)
            self.assertNotIn("secret", text)

    def test_a_falling_count_writes_nothing(self) -> None:
        code, _, err, after = self.run_main(page(LINE), MERGED[:2], "--write")
        self.assertEqual((code, after), (2, page(LINE)))
        self.assertIn("nothing written", err)

    def test_a_failed_search_exits_2(self) -> None:
        def refuse(author: str, token: str | None) -> list[PullRequest]:
            raise SectionError("GitHub search failed")

        with (
            mock.patch.object(oss, "fetch", refuse),
            redirect_stderr(io.StringIO()) as err,
        ):
            self.assertEqual(oss.main(["--check"]), 2)
        self.assertIn("search failed", err.getvalue())


class ConfigTest(unittest.TestCase):
    def load(self, text: str) -> tuple[str, list[Repo]]:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "oss.toml"
            path.write_text(text, encoding="utf-8")
            return oss.load_config(path)

    def test_valid_config(self) -> None:
        self.assertEqual(
            self.load(
                'author = "someone"\n'
                '[[repo]]\nslug = "org/alpha"\nsecurity_tool = "Alpha 2"\n'
                '[[repo]]\nslug = "org/beta"\n'
            ),
            ("someone", [Repo("org/alpha", "Alpha 2"), Repo("org/beta")]),
        )

    def test_bad_configs_fail(self) -> None:
        head = 'author = "someone"\n[[repo]]\nslug = "org/a"\n'
        bad = [
            '[[repo]]\nslug = "org/alpha"\n',
            'author = "someone"\n[[repo]]\nslug = "no-slash"\n',
            'author = "someone"\n[[repo]]\nname = "no slug"\n',
            head + '[[repo]]\nslug = "ORG/A"\n',
            head + 'notes = "unknown key"\n',
            head + 'security_tool = ""\n',
            head + "security_tool = 3\n",
            head + 'security_tool = "[x](https://example.org)"\n',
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
