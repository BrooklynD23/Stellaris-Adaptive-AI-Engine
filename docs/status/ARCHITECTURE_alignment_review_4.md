# Architecture alignment review 4: X2 field kit (PR #4), and the merge of PR #4 and PR #5 with main

Date 2026-12-28. Reviewer: Opus standing in for `sae-adversary` (Fable needs usage credits, not available). Same
stand-in as the DEVDASH review of 2026-10-29. Read-only review of the combined tree `9d50899`. Game behaviour stays
UNVERIFIED.

**Verdict: ACCEPT WITH CHANGES.** Both conflict resolutions lose nothing. The kit keeps the no-touch rule.

| Axis | Rating | Evidence |
|---|---|---|
| Performance and memory | ON TARGET | The kit adds nothing to the runtime loop; doctor runs one tiny parse |
| Telemetry | AT RISK | The stale gate registry dropped the new memory and CPU evidence (item 1) |
| Adaptive engine | ON TARGET | X2 touches no engine path. PR #5's own follow-ups (SPRINTBOARD 2, 3) stay open |
| Learning from saves | AT RISK | M0-11 is the first full real-save proof; its largest-save evidence was not collected by the pipeline |

## Blocking items

| # | Kind | Item | Fixed in |
|---|---|---|---|
| 1 | SEMANTIC | `tools/game/gates.json` M0-11 and M0-12 disagree with `src/sae/m0/checks.py` (assumptions A-47..A-49, priority, evidence keys); two registry tests fail on the combined tree | PR #5 |
| 2 | SEMANTIC (privacy) | `sae m0 pack` run from WSL keeps the Windows user name in profile paths, and keeps part of an empire name that holds quotes | PR #4 |
| 3 | SEMANTIC | X2-G1..G3 wait on PR #4 forever; `X2.md` has an invalid `setup.ps1` flag, an incomplete file list, a refused `record` command and no headings | PR #4 |
| 4 | TEXT | Kit README download list; M0-12 core or stretch; A-id ranges; sprintboard state | PR #4 and #5 |

## Safety

No write to the game, `mod/` or user folder found; both tools refuse detected game folders. The kit never starts
Stellaris. uv is pinned by version and SHA-256; PyPI packages by version, without hashes; CPython to 3.12, not to a
patch. Saves, `game.log` and ini files are kept out of the zip by an allowlist.

## Open, not blocking

- Copy the kit's `git_sha` into `doctor.txt`; CI does not pass `--parser-version`, so that field is null.
- On Windows `rss_peak_bytes` is now peak commit; X3-G2 and the dashboard should label it so.
- An exported `SAE_PYTEST_TIMEOUT` is rejected by `SaeConfig` and may break config tests in the pre-commit hook.

## Not checked

Any real run of `setup.ps1` or the kit on Windows beyond the CI dry run, and anything in the game.
