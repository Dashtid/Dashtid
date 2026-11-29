"""Write the open-source section of README.md from GitHub's record.

The part of README.md between the two oss markers is generated. Its pull requests
come from GitHub's search API, and only the repositories listed in oss.toml can
appear: a pull request anywhere else, merged or open, is counted in the run log,
never named or published. Putting a repository on the page is a deliberate edit of
oss.toml. The words on the page come from oss.toml alone; GitHub supplies only the
numbers, the links and which pull requests are merged or open.

    python scripts/oss_section.py             print the section
    python scripts/oss_section.py --check     exit 1 if README.md differs from it
    python scripts/oss_section.py --write     rewrite the section in README.md
    python scripts/oss_section.py --unlisted  name the pull requests left out

--unlisted belongs in a terminal, not in CI: a public repository's run log is
public. GH_TOKEN or GITHUB_TOKEN, when set, authenticates the two searches a run
makes; without a token they still fit the anonymous rate limit.

Exit 2 means nothing was written because the page cannot be made true: a search
failed or came back incomplete, oss.toml names a merged pull request GitHub does
not return, or a merged pull request already on the page would disappear.
"""

from __future__ import annotations

import argparse
import http.client
import json
import os
import re
import sys
import textwrap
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
PER_PAGE = 100
WIDTH = 90

PLACEHOLDER = re.compile(
    r"\{(?:#(?P<link>\d+)|pr:(?P<url>\d+)|open-prs:(?P<list>\d+(?:,\d+)*))\}"
)
# The guard reads the number from the address a link points to, not from its label.
PAGE_LINK = re.compile(r"\[#\d+\]\(https://github\.com/([^/\s]+/[^/\s]+)/pull/(\d+)\)")
# Pull requests are named through placeholders only: no written-out address, and no
# hand-made "[#n](" label that could disagree with the address it points to.
HAND_LINK = re.compile(r"github\.com/[^/\s]+/[^/\s]+/pull/|\[#\d+\]\(")
# A wrapped line that starts like this would turn the paragraph into a list, a
# heading (a line of - or = under text is a setext underline), a quote, a code
# fence, a thematic break (spaced or not) or an HTML block.
BLOCK_START = re.compile(
    r"^(?:[-*+](?:\s|$)|[-=*_]+\s*$|(?:-\s*){3,}$|(?:\*\s*){3,}$|(?:_\s*){3,}$"
    r"|`{3,}|~{3,}|<|#|>|\d+[.)](?:\s|$))"
)


class SectionError(Exception):
    """The section cannot be written truthfully, so nothing is changed."""


@dataclass(frozen=True)
class PullRequest:
    slug: str
    number: int
    title: str
    merged_at: str = ""

    @property
    def url(self) -> str:
        return f"https://github.com/{self.slug}/pull/{self.number}"


@dataclass(frozen=True)
class Repo:
    slug: str
    name: str
    what: str = ""
    open: str = ""

    @property
    def key(self) -> str:
        return self.slug.lower()

    @property
    def url(self) -> str:
        return f"https://github.com/{self.slug}"


@dataclass
class Rendered:
    text: str
    merged: int
    projects: int
    open: int
    unlisted: list[PullRequest] = field(default_factory=list)
    unlisted_open: list[PullRequest] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def plural(count: int, word: str, many: str | None = None) -> str:
    return f"{count} {word if count == 1 else (many or word + 's')}"


def named(text: str) -> set[int]:
    """Every pull request number a text of oss.toml names."""

    numbers: set[int] = set()
    for match in PLACEHOLDER.finditer(text):
        if match["list"]:
            numbers.update(int(n) for n in match["list"].split(","))
        else:
            numbers.add(int(match["link"] or match["url"]))
    return numbers


def uses_list(text: str) -> bool:
    return any(match["list"] for match in PLACEHOLDER.finditer(text))


def load_config(path: Path) -> tuple[str, list[Repo]]:
    """Read oss.toml and refuse anything the renderer could misread."""

    with path.open("rb") as handle:
        data = tomllib.load(handle)
    author = data.get("author")
    if not isinstance(author, str) or not re.fullmatch(r"[\w-]+", author):
        raise SectionError(f"{path.name}: `author` must be a GitHub login")
    repos = []
    seen: set[str] = set()
    for entry in data.get("repo", []):
        slug, name = entry.get("slug", ""), entry.get("name", "")
        if not re.fullmatch(r"[\w.-]+/[\w.-]+", slug) or not name:
            raise SectionError(
                f"{path.name}: each repo needs a slug owner/name and a name"
            )
        unknown = set(entry) - {"slug", "name", "what", "open"}
        if unknown:
            raise SectionError(f"{path.name}: {slug}: unknown keys {sorted(unknown)}")
        repo = Repo(slug, name, entry.get("what", ""), entry.get("open", ""))
        if repo.key in seen:
            raise SectionError(f"{path.name}: {slug} is listed twice")
        if "|" in repo.what or "|" in repo.name:
            raise SectionError(f"{path.name}: {slug}: a | would break the table")
        if uses_list(repo.what):
            raise SectionError(
                f"{path.name}: {slug}: {{open-prs:...}} belongs in `open`"
            )
        if repo.open and not named(repo.open):
            raise SectionError(
                f"{path.name}: {slug}: an `open` text must name the pull requests it "
                "describes, with {pr:n}, {#n} or {open-prs:n,m}"
            )
        for text in (repo.what, repo.open):
            stray = PLACEHOLDER.sub("", text)
            if "{" in stray or "}" in stray:
                raise SectionError(
                    f"{path.name}: {slug}: unknown placeholder in {text!r}"
                )
            if HAND_LINK.search(text):
                raise SectionError(
                    f"{path.name}: {slug}: name a pull request with a placeholder, "
                    "not a written-out link or [#n] label"
                )
        seen.add(repo.key)
        repos.append(repo)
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
                    merged_at=item["pull_request"].get("merged_at") or "",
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


def fetch(
    author: str, token: str | None
) -> tuple[list[PullRequest], list[PullRequest]]:
    """The author's merged and open pull requests outside their own repositories."""

    base = f"author:{author} is:pr -user:{author}"
    return search(f"{base} is:merged", token), search(f"{base} is:open", token)


def open_list(repo: Repo, author: str) -> str:
    query = urllib.parse.quote_plus(f"is:pr is:open author:{author}")
    return f"{repo.url}/pulls?q={query}"


def expand(text: str, repo: Repo, author: str) -> str:
    """Replace the placeholders of oss.toml with links into the row's repository."""

    def one(match: re.Match[str]) -> str:
        if match["link"]:
            return f"[#{match['link']}]({repo.url}/pull/{match['link']})"
        if match["url"]:
            return f"{repo.url}/pull/{match['url']}"
        return open_list(repo, author)

    return PLACEHOLDER.sub(one, " ".join(text.split()))


def join_and(parts: list[str]) -> str:
    if len(parts) <= 2:
        return " and ".join(parts)
    return ", ".join(parts[:-1]) + " and " + parts[-1]


def wrap(text: str) -> str:
    """Hand-wrap a paragraph the way the page is wrapped, never starting a block."""

    for width in range(WIDTH, WIDTH - 20, -1):
        lines = textwrap.wrap(
            text, width=width, break_long_words=False, break_on_hyphens=False
        )
        if not any(BLOCK_START.match(line) for line in lines[1:]):
            return "\n".join(lines)
    return " ".join(text.split())


def render(
    author: str,
    repos: list[Repo],
    merged: list[PullRequest],
    open_prs: list[PullRequest],
) -> Rendered:
    """The section's text from the listed repositories and the fetched pull requests."""

    listed = {repo.key: repo for repo in repos}
    by_repo: dict[str, list[PullRequest]] = {key: [] for key in listed}
    open_by_repo: dict[str, list[PullRequest]] = {key: [] for key in listed}
    unlisted, unlisted_open = [], []
    for pr in merged:
        if pr.slug.lower() in listed:
            by_repo[pr.slug.lower()].append(pr)
        else:
            unlisted.append(pr)
    for pr in open_prs:
        if pr.slug.lower() in listed:
            open_by_repo[pr.slug.lower()].append(pr)
        else:
            unlisted_open.append(pr)
    notes: list[str] = []

    rows = []
    for index, repo in enumerate(repos):
        prs = sorted(by_repo[repo.key], key=lambda pr: (pr.merged_at, pr.number))
        missing = sorted(named(repo.what) - {pr.number for pr in prs})
        if missing:
            shown = ", ".join(f"#{n}" for n in missing)
            raise SectionError(
                f"oss.toml: {repo.slug} names {shown}, which GitHub does not return as "
                "merged; was the repository renamed, or the number mistyped?"
            )
        if not prs:
            continue
        # A merge oss.toml does not describe yet gets its link and nothing else: the
        # title is the upstream maintainers' text, and the page publishes none of theirs.
        extra = [pr for pr in prs if pr.number not in named(repo.what)]
        links = ", ".join(f"[#{pr.number}]({pr.url})" for pr in extra)
        if repo.what:
            text = expand(repo.what, repo, author) + (
                f"; also {links}" if extra else ""
            )
        else:
            text = links
        if extra:
            notes.append(
                f"{repo.slug}: {plural(len(extra), 'merged pull request')} shown as a bare "
                "link; describe it in oss.toml"
            )
        rows.append(
            (-len(prs), index, f"| [{repo.name}]({repo.url}) | {len(prs)} | {text} |")
        )
    if not rows:
        raise SectionError("no merged pull request in any listed repository")
    rows.sort()

    described: list[str] = []
    plain: list[str] = []
    for repo in repos:
        prs = sorted(open_by_repo[repo.key], key=lambda pr: pr.number)
        if not prs:
            continue
        numbers = {pr.number for pr in prs}
        wanted = named(repo.open)
        # A link to the repository's list shows every open pull request there, so a
        # text with one must describe exactly the open set, not just a part of it.
        fits = wanted == numbers if uses_list(repo.open) else wanted <= numbers
        if repo.open and fits:
            described.append(expand(repo.open, repo, author))
            rest = [pr for pr in prs if pr.number not in wanted]
        else:
            if repo.open:
                notes.append(
                    f"{repo.slug}: the `open` text no longer matches its open pull "
                    "requests, so the sentence links the repository plainly"
                )
            rest = prs
        if len(rest) == 1:
            plain.append(f"[{repo.name}]({rest[0].url})")
        elif rest:
            plain.append(f"[{repo.name}]({open_list(repo, author)})")

    merged_count = sum(-count for count, _, _ in rows)
    headline = (
        f"**{plural(merged_count, 'merged pull request')} into "
        f"{plural(len(rows), 'open-source project')}:**"
    )
    table = ["| Project | Merged | What |", "|---|---|---|"] + [row[2] for row in rows]
    blocks = [headline, "\n".join(table)]
    if described and plain:
        blocks.append(
            wrap(f"Open PRs: {', '.join(described)}, plus {join_and(plain)}.")
        )
    elif described or plain:
        blocks.append(wrap(f"Open PRs: {join_and(described or plain)}."))
    return Rendered(
        text="\n\n".join(blocks),
        merged=merged_count,
        projects=len(rows),
        open=sum(len(prs) for prs in open_by_repo.values()),
        unlisted=unlisted,
        unlisted_open=unlisted_open,
        notes=notes,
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


def guard_shrink(page: str, repos: list[Repo], merged: list[PullRequest]) -> None:
    """Refuse to drop a merged pull request that the page already shows.

    A merge cannot be undone, so a listed repository's merged pull request that GitHub
    stops returning means a failed search or a renamed repository, not news.
    """

    start, end = section_bounds(page)
    listed = {repo.key for repo in repos}
    have = {(pr.slug.lower(), pr.number) for pr in merged}
    for line in page[start:end].splitlines():
        if not line.startswith("| ["):
            continue
        for slug, number in PAGE_LINK.findall(line):
            key = (slug.lower(), int(number))
            if key[0] in listed and key not in have:
                raise SectionError(
                    f"the page shows merged {slug}#{number}, which GitHub no longer "
                    "returns; nothing written. If the repository was renamed, give "
                    "oss.toml its new slug; if the pull request really went, delete "
                    "its row between the markers and run --write again"
                )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--check", action="store_true", help="exit 1 if README.md differs"
    )
    mode.add_argument("--write", action="store_true", help="rewrite the section")
    mode.add_argument("--unlisted", action="store_true", help="name what is left out")
    args = parser.parse_args(argv)

    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or None
    try:
        author, repos = load_config(CONFIG)
        merged, open_prs = fetch(author, token)
        rendered = render(author, repos, merged, open_prs)
        page = README.read_text(encoding="utf-8")
        guard_shrink(page, repos, merged)
        updated = splice(page, rendered.text)
    except SectionError as error:
        print(f"[-] {error}", file=sys.stderr)
        return 2

    if args.unlisted:
        for label, prs in (
            ("merged", rendered.unlisted),
            ("open", rendered.unlisted_open),
        ):
            for pr in sorted(prs, key=lambda pr: (pr.slug.lower(), pr.number)):
                print(f"{label:6}  {pr.slug}#{pr.number}  {pr.title}")
        left_out = len(rendered.unlisted) + len(rendered.unlisted_open)
        print(f"[i] {plural(left_out, 'pull request')} left out")
        return 0
    if not (args.check or args.write):
        print(rendered.text)
        return 0

    listed = plural(rendered.projects, "listed repository", "listed repositories")
    print(
        f"[i] {plural(rendered.merged, 'merged pull request')} in {listed}, "
        f"{rendered.open} open; elsewhere {len(rendered.unlisted)} merged and "
        f"{len(rendered.unlisted_open)} open, not shown"
    )
    for note in rendered.notes:
        print(f"[i] {note}")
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
