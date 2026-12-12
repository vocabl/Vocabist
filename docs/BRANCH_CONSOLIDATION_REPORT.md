# Branch consolidation report

Date: 2026-12-07. Repository: `vocabl/Vocabist` (public). Goal: `main` as the only permanent branch.

**Result: partly done, and deliberately so.** Two fully merged branches were deleted. Three branches remain
for reasons that need an owner decision, plus this report's own branch. **The repository does not have one branch yet**
(remote inventory in section 6). `main` was not changed: it is still `b9d108c`.

> **Update (same day):** the two legacy branches are now also preserved as annotated tags
> (`archive/cloudflare-python-poc-2026-12`, `archive/legacy-emergent-2026-12`), still **not deleted**.
> Protection instructions, the PR #3 merge plan and the Render analysis are in `docs/BRANCH_CONSOLIDATION_NEXT_STEPS.md`.

## 1. Inventory (before any action)

Sources: `git branch -a -vv`, GitHub branches API, GitHub pull-requests API (state=all). No tags were found referencing branches.

| Branch | Latest commit | Author, date |
|---|---|---|
| `main` (default) | `b9d108c` chore(app): resolve ESLint warnings in new code | 2026-12 |
| `backup/main-5779f85` | `5779f85` Phase 6: practice integrity, account deletion, privacy pages, data isolation | Sunil Jangid, 2026-12-04 |
| `fix/android-startup-render-api` | `45f44c9` Secret scan: CI self-test with runtime synthetic secrets | Kiro Agent, 2026-12-06 |
| `experiment/cloudflare-python-poc` | `62e14fe` Cloudflare Workers staging: direct bcrypt, runtime config, safe feature gates | Sunil Jangid, 2026-12-04 |
| `conflict_011026_1230` | `f740164` Auto-generated changes | emergent-agent-e1, 2026-10-01 |
| `security/remediation-2026-12` | `522235b` docs(security): add owner production execution guide | Vocabist Security, 2026-12-07 |

Local clone: `main`, `security/remediation-2026-12`. Open and draft PRs: **#2 only** (draft). No closed PRs exist.

## 2. Analysis per branch

| Branch | Commits not in `main` | Behind `main` | Unique work? | Conflicts with `main`? | Safe to merge? | Class |
|---|---|---|---|---|---|---|
| `backup/main-5779f85` | **0** (tip is an ancestor of `main`) | 69 | **No** | none | n/a (already contained) | already merged / obsolete backup |
| `fix/android-startup-render-api` | **0** (tip is an ancestor of `main`) | 52 | **No** | none | n/a (already contained) | already merged |
| `experiment/cloudflare-python-poc` | 1 (`62e14fe`: 24 files, `cloudflare-poc/` plus 11 backend files) | 69 | **Yes**: a Cloudflare Workers proof of concept | **Yes**: `backend/server.py`, `backend/requirements.txt`, `backend/tests/test_passwords.py` | **No** | experimental, not approved, conflicting |
| `conflict_011026_1230` | 4 (all Emergent-agent commits, 2026-09-30/10-01) | 140 | **Yes**: a separate history | **Unrelated histories** (root `ac94d4c`, `main`'s root is `6bd5a9e`), 509 files differ | **No** | obsolete / abandoned, contains a `.emergent` directory |
| `security/remediation-2026-12` (PR #2) | 7 (`fe633b5` .. `522235b`) | 0 | **Yes**: the security remediation | none (tree-level merge check is clean) | code yes, **release no** (blockers C1-C7) | **restricted: do not touch** |

Notes
- `backup/main-5779f85` and `fix/android-startup-render-api` hold no commit that `main` lacks (`git merge-base --is-ancestor` true; `git rev-list main..branch` = 0; no open PR from either).
- `conflict_011026_1230` is a different repository history created by the Emergent platform on 2026-09-30. Merging it is not possible without `--allow-unrelated-histories`, would bring in 413 files' worth of differences and Emergent artifacts, and the project requires independence from Emergent. It also holds old test reports and an early frontend. It is **preserved untouched**.
- `experiment/cloudflare-python-poc` was written against `main` at `5779f85`. Since then `main` (and PR #2) rewrote `server.py`, `passwords.py` and tests. Cloudflare is documented as a proof of concept only; hosting is Render. The idea of "direct bcrypt" it carries is already in `main` (`backend/passwords.py`). It is **preserved untouched**.

## 3. What was merged

**Nothing was merged into `main`.** Reasons, in order:
1. Every branch whose work is approved and mergeable is already in `main` (the two deleted ones).
2. `security/remediation-2026-12` (PR #2) is explicitly excluded until the owner verifies C1-C7. It was **not merged, not edited, still a draft**.
3. The remaining two branches are not approved and either conflict (`experiment/...`) or cannot be merged at all (`conflict_...`).
4. Merging anything that touches `backend/` into `main` starts a production deploy on Render (auto-deploy on commit); no such merge was authorised.

## 4. What was deleted

Remote branches only (no local branch existed for them). Each deletion was preceded by the checks above; deleting a branch removes the
pointer, not the commits: both tips remain reachable from `main`.

| Branch | Tip at deletion | Check before deleting | Restore if ever needed |
|---|---|---|---|
| `backup/main-5779f85` | `5779f85557a9ca4317fd64ce3e604705107cf9cd` | ancestor of `main`: yes; ahead of `main`: 0; open PRs: 0 | `git branch backup/main-5779f85 5779f85 && git push origin backup/main-5779f85` |
| `fix/android-startup-render-api` | `45f44c9ba3e3aff1b6245ea5ec6636a4500da710` | ancestor of `main`: yes; ahead of `main`: 0; open PRs: 0 | `git branch fix/android-startup-render-api 45f44c9 && git push origin fix/android-startup-render-api` |

After deletion `git merge-base --is-ancestor` still succeeds for both SHAs against `origin/main`, and `main` is unchanged (`b9d108c`).
Plain `git push origin --delete` was used; no force-push, no history rewrite, no reset.

Side effect on documentation: `docs/SECURITY_INCIDENT_2026-12_DB_PASSWORD.md` lists these two branches among the refs holding the leaked
database password. They are gone, so a future history clean-up has fewer refs to rewrite; the password is still in `main`'s history
(commit `a4aa354`), so **rotation is still required**.

## 5. What remains and why

| Branch | Why it remains | Owner decision needed |
|---|---|---|
| `main` | default, permanent | enable branch protection (section 7) |
| `security/remediation-2026-12` | PR #2, draft, blockers C1-C7 (see `docs/security/OWNER_EXECUTION_GUIDE.md`) | complete C1-C7, then merge by merge commit |
| `experiment/cloudflare-python-poc` | unique, unapproved, conflicting work | archive or rebuild after PR #2 |
| `conflict_011026_1230` | unique Emergent-era history, unrelated to `main` | archive, then delete |
| `docs/branch-consolidation-report` | holds this report (work is never committed directly to the default branch) | merge its PR (docs only), then delete the branch |

### Merge plan (dependency-safe order), not executed

1. **Owner:** complete C1-C7 and the pre-deploy steps in `docs/security/OWNER_EXECUTION_GUIDE.md` (migration 023 first).
2. **Merge PR #2** with **"Create a merge commit"** (not squash). The PR's commits carry `[skip render]` in their titles; a merge commit message ("Merge pull request #2 ...") does not, so the deploy runs. Confirm in Render -> Deploys, or deploy manually.
3. **Then** merge `docs/branch-consolidation-report` (docs only; the Render service builds from `backend/` only per `render.yaml`, which should not trigger a build; confirm in the dashboard, because the live service was created by hand).
4. **`experiment/cloudflare-python-poc`:** do not merge. After PR #2 `server.py` and `passwords.py` have changed much more. If Cloudflare hosting is ever wanted, start a new branch from `main` and port the `cloudflare-poc/` directory; otherwise tag the tip (`git tag archive/cloudflare-python-poc 62e14fe && git push origin archive/cloudflare-python-poc`) and delete the branch after the owner agrees.
5. **`conflict_011026_1230`:** tag then delete only with owner approval (`git tag archive/emergent-conflict-2026-10-01 f740164 && git push origin archive/emergent-conflict-2026-10-01`). The tag preserves the work without keeping a branch.
6. Delete merged branches after step 2 and 3 (`security/remediation-2026-12`, `docs/branch-consolidation-report`).

## 6. Remote inventory after this work (GitHub API, not assumed)

| Remote branch | Tip |
|---|---|
| `main` | `b9d108c` |
| `security/remediation-2026-12` | `522235b` |
| `experiment/cloudflare-python-poc` | `62e14fe` |
| `conflict_011026_1230` | `f740164` |
| `docs/branch-consolidation-report` | this report (see the PR) |

So there are **five** remote branches, not one. Open PRs: #2 (draft, untouched) and the report PR.

## 7. Branch protection and default branch

- Default branch: `main` (confirmed by the API).
- **`main` is not protected** (`protected: false` for every branch). I did not change repository settings (not authorised in this task and it needs an admin). To protect it: GitHub -> Settings -> Branches -> *Add branch ruleset* (or classic protection rule) for `main`: block force-pushes and deletion, require a pull request before merging, require the status checks `Frontend checks` and `Backend tests`. Recommended because Render deploys `main` on every commit.

## 8. Verification of `main` (clean checkout of `origin/main` = `b9d108c`)

`main` was not modified, so these results are the state of `main` after the (branch-only) clean-up.

| Check | Result |
|---|---|
| Backend hermetic suite | **731 passed, 130 skipped** (the skips are the PostgreSQL tests below; legacy live-HTTP suites excluded as in CI) |
| Backend compile | `compileall` ok |
| PostgreSQL suite (local PostgreSQL 16 + pgvector, migrations 001-022) | **119 passed**, 2 `perf` deselected as in CI |
| Frontend `tsc --noEmit` / ESLint / `npm test` | **clean / clean / 168 of 168 passed** |
| Expo production bundle (`expo export --platform android`) | **built** (Hermes bundle 5.2 MB) |
| Security: scanner self-tests, repository secret scan, `pip-audit` (50 pinned packages), `npm audit` | **OK, clean, no known vulnerabilities, 0 vulnerabilities** |
| Docker image build | **not run** (no Docker in the sandbox) |
| "Security remediation" tests | not part of `main`; they live in PR #2 (last full run on its code: 890 backend / 132 PostgreSQL / 168 frontend, see `docs/security/SECURITY_REGRESSION_TEST_REPORT.md`; not re-run now because the PR is untouched and only documentation changed since) |

## 9. Safety statements

- No force-push, no reset of `main`, no history rewrite. `main` is `b9d108c`, identical to before.
- No branch with unique work was deleted. The two deleted branches had 0 commits not in `main`.
- PR #2: not merged, not edited, still a draft.
- No deployment, no production SQL, no credential or environment change, no secret committed. The only repository change in this task is this report on its own branch.

## 10. Final main commit hash

`main` = **`b9d108cb060c7fddfda57170875047c5f01ebeb6`** (unchanged).

## 11. No unique work lost

| Item | Still reachable from |
|---|---|
| `backup/main-5779f85` tip `5779f85` | `main` history |
| `fix/android-startup-render-api` tip `45f44c9` | `main` history |
| `experiment/cloudflare-python-poc` `62e14fe` | its own branch |
| `conflict_011026_1230` `f740164` (4 commits) | its own branch |
| PR #2 commits `fe633b5` .. `522235b` | its own branch |
