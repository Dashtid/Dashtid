"""Write the open-source line of README.md from GitHub's record.

The part of README.md between the two oss markers is generated: how many of the
author's pull requests were merged, into how many projects, and which security tools are
among them. The numbers come from GitHub's search API, and only the repositories listed
in oss.toml count: a merged pull request anywhere else is counted in the run log, never
named or published. Making a repository count is a deliberate edit of oss.toml, and so is
naming it. The line links to GitHub's search for the same pull requests.

    python scripts/oss_section.py             print the line
    python scripts/oss_section.py --check     exit 1 if README.md differs from it
    python scripts/oss_section.py --write     rewrite the line in README.md
    python scripts/oss_section.py --unlisted  name the merged pull requests left out

--unlisted belongs in a terminal, not in CI: a public repository's run log is
public. GH_TOKEN or GITHUB_TOKEN, when set, authenticates the search; without a token
it still fits the anonymous rate limit.

Exit 2 means nothing was written because the line cannot be made true: the search
failed or came back incomplete, or it holds fewer merged pull requests than the page
already counts.
"""

from __future__ import annotations

import argparse
import http.client
import json
import os
import re
import sys
import tomllib
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
README = ROOT / "README.md"
CONFIG = ROOT / "oss.toml"

START = (
    "<!-- oss:start: written by scripts/oss_section.py from oss.toml and GitHub; "
    "edit those, not this -->"
)
END = "<!-- oss:end -->"

API = "https://api.github.com/search/issues"
REPOS_PREFIX = "https://api.github.com/repos/"
SEARCH_PAGE = "https://github.com/search"
PER_PAGE = 100

# The number the page shows now, for the guard against a count that falls.
SHOWN = re.compile(r"\b(\d+) pull requests?\b")


class SectionError(Exception):
    """The line cannot be written truthfully, so nothing is changed."""


@dataclass(frozen=True)
class Repo:
    slug: str
    security_tool: str = ""  # its name in the line, or empty: counted, not named


@dataclass(frozen=True)
class PullRequest:
    slug: str
    number: int
    title: str = ""


@dataclass
class Rendered:
    text: str
    merged: int
    projects: int
    unlisted: list[PullRequest] = field(default_factory=list)


def plural(count: int, word: str, many: str | None = None) -> str:
    return f"{count} {word if count == 1 else (many or word + 's')}"


def merged_query(author: str) -> str:
    """GitHub's search for the author's merged pull requests outside their own work."""

    return f"is:pr is:merged author:{author} -user:{author}"


def load_config(path: Path) -> tuple[str, list[Repo]]:
    """The author and the listed repositories, or SectionError for a bad oss.toml."""

    with path.open("rb") as handle:
        data = tomllib.load(handle)
    author = data.get("author")
    if not isinstance(author, str) or not re.fullmatch(r"[\w-]+", author):
        raise SectionError(f"{path.name}: `author` must be a GitHub login")
    repos: list[Repo] = []
    seen: set[str] = set()
    for entry in data.get("repo", []):
        slug = entry.get("slug", "")
        if not re.fullmatch(r"[\w.-]+/[\w.-]+", slug):
            raise SectionError(f"{path.name}: each repo needs a slug, owner/name")
        unknown = set(entry) - {"slug", "security_tool"}
        if unknown:
            raise SectionError(f"{path.name}: {slug}: unknown keys {sorted(unknown)}")
        name = entry.get("security_tool", "")
        if "security_tool" in entry and not (
            isinstance(name, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 .+-]*", name)
        ):
            raise SectionError(
                f"{path.name}: {slug}: security_tool must be a plain name"
            )
        if slug.lower() in seen:
            raise SectionError(f"{path.name}: {slug} is listed twice")
        seen.add(slug.lower())
        repos.append(Repo(slug, name))
    if not repos:
        raise SectionError(f"{path.name}: no repositories listed")
    return author, repos


def search(query: str, token: str | None) -> list[PullRequest]:
    """Every result of one issue search, or SectionError if GitHub cut it short."""

    found: list[PullRequest] = []
    seen: set[tuple[str, int]] = set()
    page = 1
    while True:
        params = urllib.parse.urlencode(
            {
                "q": query,
                "sort": "created",
                "order": "asc",
                "per_page": PER_PAGE,
                "page": page,
            }
        )
        request = urllib.request.Request(f"{API}?{params}")
        request.add_header("Accept", "application/vnd.github+json")
        request.add_header("X-GitHub-Api-Version", "2022-11-28")
        request.add_header("User-Agent", "profile-oss-section")
        if token:
            request.add_header("Authorization", f"Bearer {token}")
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                body = json.load(response)
        except (OSError, http.client.HTTPException, ValueError) as error:
            raise SectionError(f"GitHub search failed for {query!r}: {error}") from None
        if body.get("incomplete_results"):
            raise SectionError(f"GitHub returned incomplete results for {query!r}")
        items = body.get("items", [])
        for item in items:
            # Never name the item here: it may sit in a repository oss.toml leaves out.
            try:
                repository = item["repository_url"]
                if "pull_request" not in item or not repository.startswith(
                    REPOS_PREFIX
                ):
                    raise ValueError
                pr = PullRequest(
                    slug=repository[len(REPOS_PREFIX) :],
                    number=int(item["number"]),
                    title=str(item.get("title", "")),
                )
            except (KeyError, TypeError, ValueError, AttributeError):
                raise SectionError(
                    f"{query!r}: result {len(found) + 1} is not a pull request this "
                    "script can read"
                ) from None
            key = (pr.slug.lower(), pr.number)
            if key in seen:
                raise SectionError(f"{query!r}: GitHub returned a result twice")
            seen.add(key)
            found.append(pr)
        total = int(body.get("total_count", 0))
        if len(found) >= total or len(items) < PER_PAGE:
            if len(found) != total:
                raise SectionError(
                    f"{query!r}: GitHub counted {total}, sent {len(found)}"
                )
            return found
        page += 1


def fetch(author: str, token: str | None) -> list[PullRequest]:
    """The author's merged pull requests outside their own repositories."""

    return search(merged_query(author), token)


def tools(names: list[str]) -> str:
    """The end of the line: the security tools among the projects, or nothing."""

    if not names:
        return ""
    noun = "tool" if len(names) == 1 else "tools"
    spoken = " and ".join(filter(None, [", ".join(names[:-1]), names[-1]]))
    return f", among them the SBOM and vulnerability {noun} {spoken}"


def render(author: str, repos: list[Repo], merged: list[PullRequest]) -> Rendered:
    """The line's text from the listed repositories and the merged pull requests."""

    listed = {repo.slug.lower() for repo in repos}
    counted = [pr for pr in merged if pr.slug.lower() in listed]
    if not counted:
        raise SectionError("no merged pull request in any listed repository")
    projects = {pr.slug.lower() for pr in counted}
    named = [
        repo.security_tool
        for repo in repos
        if repo.security_tool and repo.slug.lower() in projects
    ]
    params = urllib.parse.urlencode({"q": merged_query(author), "type": "pullrequests"})
    return Rendered(
        text=(
            f"[**{plural(len(counted), 'pull request')}**]"
            f"({SEARCH_PAGE}?{params}) merged into "
            f"{plural(len(projects), 'open-source project')}{tools(named)}."
        ),
        merged=len(counted),
        projects=len(projects),
        unlisted=[pr for pr in merged if pr.slug.lower() not in listed],
    )


def section_bounds(page: str) -> tuple[int, int]:
    """Where the generated text sits in README.md: just inside the two markers."""

    if page.count(START) != 1 or page.count(END) != 1:
        raise SectionError("README.md must hold each oss marker exactly once")
    start = page.index(START) + len(START)
    end = page.index(END)
    if end < start:
        raise SectionError("README.md has the oss end marker before the start marker")
    return start, end


def splice(page: str, section: str) -> str:
    start, end = section_bounds(page)
    return page[:start] + "\n\n" + section + "\n\n" + page[end:]


def guard_shrink(page: str, merged: int) -> None:
    """Refuse a count lower than the one on the page.

    A merge cannot be undone, so a count that falls means a failed search or a renamed
    repository, not news.
    """

    start, end = section_bounds(page)
    shown = SHOWN.search(page[start:end])
    if shown and int(shown[1]) > merged:
        raise SectionError(
            f"the page counts {shown[1]} merged pull requests and GitHub now returns "
            f"{merged} in the listed repositories; nothing written. If a repository was "
            "renamed, give oss.toml its new slug; if one was taken off the list on "
            "purpose, delete the line between the markers and run --write again"
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--check", action="store_true", help="exit 1 if README.md differs"
    )
    mode.add_argument("--write", action="store_true", help="rewrite the line")
    mode.add_argument("--unlisted", action="store_true", help="name what is left out")
    args = parser.parse_args(argv)

    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or None
    try:
        author, repos = load_config(CONFIG)
        rendered = render(author, repos, fetch(author, token))
        page = README.read_text(encoding="utf-8")
        guard_shrink(page, rendered.merged)
        updated = splice(page, rendered.text)
    except SectionError as error:
        print(f"[-] {error}", file=sys.stderr)
        return 2

    if args.unlisted:
        for pr in sorted(
            rendered.unlisted, key=lambda pr: (pr.slug.lower(), pr.number)
        ):
            print(f"{pr.slug}#{pr.number}  {pr.title}")
        print(f"[i] {plural(len(rendered.unlisted), 'merged pull request')} left out")
        return 0
    if not (args.check or args.write):
        print(rendered.text)
        return 0

    listed = plural(rendered.projects, "listed repository", "listed repositories")
    print(
        f"[i] {plural(rendered.merged, 'merged pull request')} in {listed}; "
        f"elsewhere {len(rendered.unlisted)}, not counted on the page"
    )
    if updated == page:
        print("[+] README.md already matches GitHub")
        return 0
    if args.check:
        print("[-] README.md differs from GitHub; run with --write", file=sys.stderr)
        return 1
    with README.open("w", encoding="utf-8", newline="") as handle:
        handle.write(updated)
    print("[+] README.md rewritten")
    return 0


if __name__ == "__main__":
    sys.exit(main())
