# CLAIMS.md - verification ledger for README.md

Not rendered on the GitHub profile; only `README.md` is. Each claim on the profile page that a
command can check is listed here with that command and its result, so the check can be re-run.

The part of the **Open source** section between the two `oss` markers is generated:
`scripts/oss_section.py` rebuilds it from GitHub's record, and the `profile-oss` workflow runs it
every day and commits the page whenever that part changes. The heading above the markers and the
line below them are written by hand.

The open-source rows were run on **2026-12-27**, when the generated part became one line; the row
for the link below it on **2026-11-29**; the certification row on **2026-11-15**. Re-run a row after
any edit to the part of the page it covers. `gh` runs as the authenticated user `Dashtid`
(`gh api user --jq .login` -> `Dashtid`).

## Counting method

`gh search prs --author Dashtid --merged` also returns pull requests to Dashtid's own
repositories and stops at `--limit`, so it cannot measure the upstream count by itself: on
2026-11-29 its first 100 results held 15 of the 19. The generator asks the search API for
`author:Dashtid is:pr is:merged -user:Dashtid` instead, reads every page, and writes nothing when
GitHub marks a response incomplete or returns fewer merged pull requests than the page already
counts. Only the repositories listed in `oss.toml` count, each as one project once a pull request is
merged there; a merged pull request in any other repository is counted in the run log and never
named.

## Ledger

| README section | Claim | Verified by | Result |
|---|---|---|---|
| Open source, generated | The number of merged pull requests and of projects | `python scripts/oss_section.py --check`: it rebuilds the line from GitHub and exits 0 when the page matches, 1 when it differs, and 2 when the line cannot be made true. Cross-check: `gh api -X GET search/issues -f q='author:Dashtid is:pr is:merged -user:Dashtid' --jq '.total_count, .incomplete_results'` | 2026-12-27: exit 0, "21 merged pull requests in 11 listed repositories; elsewhere 1, not counted on the page". Cross-check: `22`, `false`: the 21 and the 1 elsewhere |
| Open source, generated | The 21, by project | The same search, `--jq '.items[].repository_url'`, counted | 2026-12-27: fo-dicom 4, fo-dicom.Codecs 3, DefectDojo 3, syft 2, grype 2, pydicom 2, cartography 1, presidio 1, stereoscope 1, purl2cpe 1, flameshot 1 |
| Open source | The twelve repositories in `oss.toml` exist and are not archived | `gh api repos/<owner>/<repo> --jq '.full_name + " archived=" + (.archived\|tostring)'` for each | 2026-12-27: all 12 resolve with `archived=false`: fo-dicom/fo-dicom, Efferent-Health/fo-dicom.Codecs, DefectDojo/django-DefectDojo, anchore/syft, anchore/grype, pydicom/pydicom, cartography-cncf/cartography, data-privacy-stack/presidio, anchore/stereoscope, scanoss/purl2cpe, flameshot-org/flameshot, and bridgecrewio/checkov, which has no merged pull request yet and so is not one of the 11 projects |
| Open source, last line | "All of my pull requests" opens without signing in | `curl -s -o /dev/null -w "%{http_code} %{redirect_url}" "https://github.com/search?q=is%3Apr+author%3ADashtid+archived%3Afalse&type=pullrequests"` | 2026-11-29: `200` with no redirect and without a session, and the page lists Dashtid's pull requests, flameshot #4967 among them (`curl -s` of the same address, `grep -o 'flameshot-org/flameshot/pull/4967'`) |
| Certifications | CompTIA Security+ (2026), linked to its badge | `curl -s -L https://www.credly.com/badges/450d4dcd-e24c-4906-98b9-2ebb792f9462/public_url`; `curl -s https://api.credly.com/v1/obi/v2/badge_assertions/450d4dcd-e24c-4906-98b9-2ebb792f9462` | `og:title`: "CompTIA Security+ ce Certification was issued by CompTIA to David Dashti." The badge assertion: `issuedOn` 2026-01-04, `expires` 2029-01-04 |

## Not checked by command

- Lines 3-8 describe the current role and its focus.
