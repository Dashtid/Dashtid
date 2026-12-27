# CLAIMS.md - verification ledger for README.md

Not rendered on the GitHub profile; only `README.md` is. Each claim on the profile page that a
command can check is listed here with that command and its result, so the check can be re-run.

The line between the two `oss` markers is generated: `scripts/oss_section.py` rebuilds it from
GitHub's record, and the `profile-oss` workflow runs it every day and commits the page whenever that
line changes. The rest of the text is written by hand. The headline is a picture, drawn by
`scripts/header.py`.

Every row was run on **2026-12-27**, when the page got its present form. Re-run a row after any edit
to the part of the page it covers. `gh` runs as the authenticated user `Dashtid`
(`gh api user --jq .login` -> `Dashtid`).

## Counting method

`gh search prs --author Dashtid --merged` also returns pull requests to Dashtid's own
repositories and stops at `--limit`, so it cannot measure the upstream count by itself: on
2026-11-29 its first 100 results held 15 of the 19. The generator asks the search API for
`is:pr is:merged author:Dashtid -user:Dashtid` instead, reads every page, and writes nothing when
GitHub marks a response incomplete or returns fewer merged pull requests than the page already
counts. Only the repositories listed in `oss.toml` count, each as one project once a pull request is
merged there; a merged pull request in any other repository is counted in the run log and never
named. The line links to the same search on GitHub's site, so a reader sees the count confirmed;
when a pull request is merged in a repository `oss.toml` does not list, that search shows one more
than the page.

## Ledger

| Part of the page | Claim | Verified by | Result |
|---|---|---|---|
| Headline | The seven files are what `scripts/header.py` draws | `uv run scripts/header.py --check`, which exits 1 when a file differs | 2026-12-27: exit 0, seven files current |
| Headline | Every width and theme has its picture, the wide one first, and the alternative text is the headline | `python -m unittest discover -s scripts -p "test_header.py"` | 2026-12-27: OK, 4 tests |
| Third paragraph | Security+ certified: CompTIA's certificate, not linked on the page | `curl -s -L https://www.credly.com/badges/450d4dcd-e24c-4906-98b9-2ebb792f9462/public_url`; `curl -s https://api.credly.com/v1/obi/v2/badge_assertions/450d4dcd-e24c-4906-98b9-2ebb792f9462` | 2026-12-27: `og:title` "CompTIA Security+ ce Certification was issued by CompTIA to David Dashti." The badge assertion: `issuedOn` 2026-01-04, `expires` 2029-01-04 |
| Last line, generated | The number of merged pull requests and of projects | `python scripts/oss_section.py --check`: it rebuilds the line from GitHub and exits 0 when the page matches, 1 when it differs, and 2 when the line cannot be made true. Cross-check: `gh api -X GET search/issues -f q='author:Dashtid is:pr is:merged -user:Dashtid' --jq '.total_count, .incomplete_results'` | 2026-12-27: exit 0, "22 merged pull requests in 12 listed repositories; elsewhere 0, not counted on the page". Cross-check: `22`, `false` |
| Last line, generated | The 22, by project, and the three tools named | The same search, `--jq '.items[].repository_url'`, counted | 2026-12-27: fo-dicom 4, fo-dicom.Codecs 3, DefectDojo 3, syft 2, grype 2, pydicom 2, cartography 1, presidio 1, stereoscope 1, purl2cpe 1, flameshot 1, flyctl 1 |
| Last line, generated | The thirteen repositories in `oss.toml` exist and are not archived | `gh api repos/<owner>/<repo> --jq '.full_name + " archived=" + (.archived\|tostring)'` for each | 2026-12-27: all 13 resolve under the name listed, with `archived=false`. bridgecrewio/checkov has no merged pull request yet and so is not one of the 12 projects |
| Last line, the link | It opens without signing in and shows the same count | `curl -s "https://github.com/search?q=is%3Apr+is%3Amerged+author%3ADashtid+-user%3ADashtid&type=pullrequests"`, then `grep -o '"result_count":[0-9]*'` | 2026-12-27: `200` with no redirect and without a session, `"result_count":22` |

## Not checked by command

- The first three paragraphs describe the current role, the employer and the degree.
