# Branch consolidation: next steps

Date: 2026-12-07 (re-verified read-only at PR #3 head `76b0dab`; section 8 records the re-check). Follows `docs/BRANCH_CONSOLIDATION_REPORT.md`. Goal: `main` as the only permanent remote branch.

**Evidence labels used below:** **[repo]** = shown by files, Git or the GitHub API, which anyone can re-run; **[owner]** = can only be seen in the Render, Supabase or GitHub dashboards by someone with access. Nothing marked [owner] has been verified.

**Status in one paragraph.** Both legacy branches are now preserved as annotated tags (verified on GitHub). Neither branch has been
deleted yet. PR #3 (documentation) is ready but **not merged**. PR #2 is untouched. Nothing was deployed. The remote still has
**five branches** until the steps in section 6 are done.

## 1. PR #3 inspection

Read from the GitHub API and from `git diff` against `main` (`b9d108c`):

| Item | Evidence |
|---|---|
| Base / head | `main` <- `docs/branch-consolidation-report` |
| State | open, not a draft, `mergeable: true`, `mergeable_state: clean` |
| Files in the PR at the current head `76b0dab` (2 commits: `43ed316`, `76b0dab`) | **2 files**, both added under `docs/`: `BRANCH_CONSOLIDATION_REPORT.md` and `BRANCH_CONSOLIDATION_NEXT_STEPS.md` (this file; the head moves when this file is edited) |
| Application code, migrations, workflows, `render.yaml`, Dockerfile, frontend, `backend/` | **none touched** (`git diff --name-status origin/main origin/docs/branch-consolidation-report` lists only the report) |
| Checks on the PR head | `Pre-commit checker (tracked files)`: success; `Gitleaks (current tree and full history)`: success (each ran twice, once for the push and once for the pull request, both green); `Supabase Preview`: skipped (no Supabase directory changes) |

**Conclusion: PR #3 is documentation-only.**

## 2. Can merging PR #3 trigger a Render deployment?

**Answer: not provable from the repository, and the live Render settings are [owner]-only. Expected "no", but treat it as "possibly" until the Render dashboard confirms the
root directory.** The evidence:

| Evidence | What it says |
|---|---|
| `render.yaml` on `main` **[repo]**: `branch: main`, `rootDir: backend`, `dockerfilePath: ./Dockerfile`, `dockerContext: .`, `autoDeployTrigger: commit`; **no** `buildFilter`, **no** `dockerCommand` | The described service rebuilds only for files under `backend/`. The file says it "DESCRIBES the existing, live service". It is documentation: it does not configure the service. |
| `docs/RENDER.md` ("Deploying") | "A push to `main` that touches `backend/` builds and deploys automatically ... only changes outside `backend/` ... doesn't trigger a build." |
| `docs/RENDER.md` ("Adopting this Blueprint") | The live service was **created by hand** and is **not** Blueprint-managed. The file is documentation, it does not configure the service. The repository holds **no record** that the "Generate Blueprint" comparison (the step that would confirm `rootDir`, build filters and `dockerCommand` on the live service) was ever done. |
| Render's documentation (Monorepo Support) | If a **root directory** is set on a service, Render triggers an auto-deploy only when changed files are under that directory. |
| History of `main` | Every docs-only commit on `main` (for example `14feea9`, `9a0fe56`, `6bcf2f9`, `2c9934a`, `f66aaab`, `82a05f2`) carries `[skip render]` in its message, which suggests the previous maintainer was not relying on the root directory. |
| What PR #3 changes | Only `docs/*.md`: nothing under `backend/`. |
| Tags | Render deploys the branch linked to the service (`main`). Pushing tags does not deploy. (The **Secret scan** workflow has no tag filter, so a tag push may start it; it only scans. No such run was visible in the Actions list when this was written.) |

So **if** the live service has Root Directory = `backend` (what `render.yaml` and `RENDER.md` assert), merging PR #3 does **not** deploy.
**If** the Root Directory is empty, merging it **would** redeploy the same backend code (`backend/` is identical before and after PR #3):
no behaviour change, but a restart of production that nobody asked for.

How to remove the doubt (pick **one**; all are owner actions in Render):

| Option | Steps | Notes |
|---|---|---|
| **A. Confirm the setting, then merge normally** | Render -> `vocabist-api-staging` -> **Settings** -> **Build & Deploy**: read **Root Directory** (expect `backend`) and any **Build Filters** (Included/Ignored paths; none should include `docs/`) | Preferred: it also validates the assumption PR #2 relies on |
| **B. Add `[skip render]` to PR #3's merge commit** | On the merge screen, edit the commit message so its description line reads `docs: branch consolidation report [skip render]` | Render ignores the commit. This is **a deliberate exception** to the rule "no `[skip render]` in consolidation merges": that rule exists so the **PR #2** merge deploys. It is appropriate **only** for this docs-only PR; **never** for PR #2 |
| **C. Pause auto-deploy** | Settings -> **Build & Deploy** -> **Auto-Deploy** -> **Off** before merging; restore it afterwards | Strongest; remember to restore it (and keep it Off if you also want manual control of PR #2) |

After the merge, check **Render -> Deploys**: no new deploy should have started for the merge commit. If one did, it is the
same backend code: let it finish and run `GET /healthz`.

A related check for **PR #2** (not for PR #3): the Supabase GitHub integration is installed (the "Supabase Preview" check exists).
In Supabase -> Integrations -> GitHub, confirm its **Supabase directory path** is not `backend`, and that "Deploy to production"
would not treat `backend/migrations/*.sql` as migrations. (The files are named `023_*.sql`, not Supabase's timestamp format, so they
should be ignored, but the owner should confirm before PR #2 is merged.)

## 3. The two legacy branches (inspected)

| | `experiment/cloudflare-python-poc` | `conflict_011026_1230` |
|---|---|---|
| Tip | `62e14fe954f8da9911d5acbef8aefd9a938b455c` | `f740164648def1b0499a0c8258c2cea16deb0fb4` |
| Commits not in `main` | 1: `62e14fe` "Cloudflare Workers staging: direct bcrypt, runtime config, safe feature gates" (Sunil Jangid, 2026-12-04), based on `5779f85` | 4: `ac94d4c` Initial commit (2026-09-30), `6780804` baseline audit report, `1b2f4a3`, `f740164` "Auto-generated changes" (all `emergent-agent-e1`, 2026-10-01) |
| History | shares history with `main` | **unrelated** to `main` (root `ac94d4c`; main's root is `6bd5a9e`) |
| Content | 260 files, 4.0 MB: `backend/` (125), `frontend/` (108), `cloudflare-poc/` (13 files: Workers entry point, deploy and smoke scripts, `POC_RESULTS.md`), `docs`, `deploy` | 50 files, 1.3 MB: `frontend/` (37), `backend/` (3), `.emergent/` (2), `test_reports/`, `tests/`, `README.md`, `test_result.md` |
| Conflicts with `main` | `backend/server.py`, `backend/requirements.txt`, `backend/tests/test_passwords.py` | cannot be merged without `--allow-unrelated-histories` |
| Secret-pattern scan of the tip tree (counts only, nothing printed) | no API keys or tokens; **1 file with credential-bearing database lines: `backend/migrations/README.md`**: the same lines as in the known leaked-password commit `a4aa354` (matching SHA-256 fingerprints, values never printed; section 8.5) | none found |
| Tracked secret-like file names (`.env`, keys, keystores) | none | none |
| Verdict | unique, unapproved experimental work; keep as archive | unique legacy Emergent history; keep as archive; Vocabist must stay independent of Emergent, so it must never be merged |

**Consequence of archiving the Cloudflare branch:** the tag keeps the leaked database password reachable exactly as the branch did.
This is not new exposure (the branch is public), but it means: (1) **rotating the database password stays mandatory** (see
`docs/security/OWNER_EXECUTION_GUIDE.md`, P1), and (2) any future history clean-up must rewrite **this tag too**.

## 4. Archive tags (created and pushed)

Annotated tags, tagger `Vocabist Security`, created 2026-12-07, pushed with a normal (non-force) push. They are immutable archives:
**do not delete or move them.**

| Tag | Tag object | Points to (commit) | Source branch |
|---|---|---|---|
| `archive/cloudflare-python-poc-2026-12` | `7c3b62c2ac2e8118cfda3605b3bf6ea6c19b7ce2` | `62e14fe954f8da9911d5acbef8aefd9a938b455c` | `experiment/cloudflare-python-poc` |
| `archive/legacy-emergent-2026-12` | `f81bdeed3592ee9fc76dffea35e8c7835f3016cc` | `f740164648def1b0499a0c8258c2cea16deb0fb4` | `conflict_011026_1230` |

Verification performed
- Locally: `git cat-file -t` = `tag` (annotated) for both; `git rev-parse <tag>^{commit}` equals the branch tip SHA for both.
- On GitHub: `git ls-remote --tags origin` shows each tag and its peeled commit (`^{}`) equal to the tip above; the GitHub tags API returns `tag -> commit <tip>` for both.
- The branches were **not** modified or deleted.

Restore a branch from its tag if ever needed:
```bash
git fetch origin --tags
git switch -c experiment/cloudflare-python-poc archive/cloudflare-python-poc-2026-12
git switch -c conflict_011026_1230 archive/legacy-emergent-2026-12
```

## 5. Enable protection on `main` (owner, GitHub admin)

Current state (read-only API): **no ruleset and no classic protection** on `main`. The merge settings allow merge commits, squash and rebase.

### 5.1 Ruleset (recommended)
GitHub -> repository `vocabl/Vocabist` -> **Settings** -> **Rules** -> **Rulesets** -> **New ruleset** -> **New branch ruleset**.

| Field | Set to |
|---|---|
| Ruleset name | `Protect main` |
| Enforcement status | **Active** |
| Bypass list | **Add bypass** -> *Repository admin* (so you can recover from a mistake). Leave everyone else off |
| Target branches | **Add target** -> **Include default branch** |
| Restrict deletions | **on** |
| Block force pushes | **on** |
| Require a pull request before merging | **on**. *Required approvals*: **0** (you are the only maintainer and cannot approve your own PR; use 1 only when a second reviewer exists). *Allowed merge methods*: **Merge** only (untick Squash and Rebase) |
| Require status checks to pass | **on**. Add exactly: `Pre-commit checker (tracked files)` and `Gitleaks (current tree and full history)` |
| Require linear history | **off** (it forbids merge commits) |
| Require signed commits | off (not used here) |

**Why only those two status checks:** they are the only workflow checks that run on pull requests (`.github/workflows/secret-scan.yml`
triggers on `push` **and** `pull_request`; both succeeded on PR #2 and PR #3). `Frontend checks` (job `check`), `Backend tests`,
`Dependency audit`, `Android ...` (jobs `build`, `smoke`, and the others) run **only on push to `main`** after paths change, so if you
required them every pull request would wait forever for a check that never starts. (A later improvement is to add a `pull_request`
trigger to those workflows; that is a code change and is not part of this task.) `Supabase Preview` is skipped on documentation PRs: do not require it.

When adding each check choose the source **GitHub Actions** and type the name exactly as written. Do not add legacy "commit statuses" (there are none). Both names have run on PR #2 and PR #3 and passed **[repo]**. Click **Create**. A status check name can only be chosen after it has run once; both have.

### 5.2 Repository settings
Current state **[repo, GitHub API]**: `allow_merge_commit: true`, **`allow_squash_merge: true`, `allow_rebase_merge: true`** (not disabled), `delete_branch_on_merge: false`, merge-commit title = GitHub default (`Merge pull request #N from ...`), merge-commit body = the PR title. Merge commits are therefore supported, but squash and rebase are **still enabled** until the owner changes them.

Settings -> **General** -> *Pull Requests*:
- untick **Allow squash merging** and **Allow rebase merging** (keep **Allow merge commits**);
- tick **Automatically delete head branches** *after* the consolidation below is finished (it removes a PR's branch when it is merged).

### 5.3 Verify
```bash
gh api repos/vocabl/Vocabist/branches/main --jq '{protected}'                     # expect {"protected":true}
gh api repos/vocabl/Vocabist/rulesets --jq '.[] | {name, enforcement}'            # expect Protect main / active
```
Then open any test PR; the merge button must require the two checks; a direct `git push origin main` must be rejected.

Protection does **not** block PR #2 or PR #3: both pass the two required checks. Render still deploys `main` on merge (merge-commit deploys are unaffected).
(If you prefer classic rules: Settings -> **Branches** -> **Add branch protection rule** -> pattern `main` -> same options.)

## 6. Final merge plan for PR #3 (and the clean-up that follows)

| # | Action | Who | Condition / expected result |
|---|---|---|---|
| 1 | Re-read the PR #3 file list | owner | 2 files, both under `docs/` (section 1) |
| 2 | Choose and complete a Render safeguard: **A**, **B** or **C** (section 2) | owner | A: Root Directory read and is `backend`; B: you will add `[skip render]`; C: Auto-Deploy Off |
| 3 | (Optional but recommended) enable protection (section 5) | owner | ruleset active; checks selectable |
| 4 | Merge PR #3 with **Create a merge commit**. Do not squash | owner | `main` advances to a merge commit titled `Merge pull request #3 from vocabl/docs/branch-consolidation-report`. PR #2 stays mergeable: a simulated merge of PR #3 into `main` followed by PR #2 (and the reverse order) is conflict-free **[repo]** |
| 5 | Check **Render -> Deploys**: no deploy started for that commit (or it started and `GET /healthz` is fine) | owner | no behaviour change |
| 6 | Delete the branch `docs/branch-consolidation-report` (button on the merged PR) | owner | merged and verified, so safe |
| 7 | **Delete the two legacy branches** `experiment/cloudflare-python-poc` and `conflict_011026_1230`: `git push origin --delete experiment/cloudflare-python-poc conflict_011026_1230` (or the GitHub branches page). Only after confirming both archive tags still exist (section 4) | owner (not done yet) | the work stays reachable from the two tags |
| 8 | Finish C1-C7 of `docs/security/OWNER_EXECUTION_GUIDE.md`, then merge **PR #2** (merge commit, **no** `[skip render]`; this deploys) | owner | PR #2 is untouched and still a draft today |
| 9 | Delete `security/remediation-2026-12` after PR #2 is merged and verified | owner | |
| 10 | Update `docs/BRANCH_CONSOLIDATION_REPORT.md` with the final inventory (via a PR once protection is on) | engineer | `main` only |

**Final expected state:** remote branches: **`main`** only. Tags: the two archive tags (tags are not branches). Open PRs: none.

## 7. State at the time of the first write-up (superseded by section 10)

| Item | State |
|---|---|
| Remote branches | `main` (`b9d108c`), `security/remediation-2026-12` (`522235b`), `experiment/cloudflare-python-poc` (`62e14fe`), `conflict_011026_1230` (`f740164`), `docs/branch-consolidation-report` (PR #3) |
| Remote tags | `archive/cloudflare-python-poc-2026-12`, `archive/legacy-emergent-2026-12` |
| PR #2 | open, **draft**, not merged, head `522235b` (unchanged) |
| PR #3 | open, not merged |
| `main` | `b9d108cb060c7fddfda57170875047c5f01ebeb6`, unprotected |
| Deleted in this step | nothing (no branch, no tag) |
| Not done in this step | merge, deployment, production setting, application code change, force-push, history rewrite |

## 8. Re-verification record (read-only, 2026-12-07)

Everything in this section was re-run against GitHub and the Git objects; nothing was changed.

### 8.1 Archive tags **[repo]**
`git ls-remote --tags origin` still lists exactly two tags, each annotated (`tag` object, peeled `^{}` commit shown):

| Tag | Tag object | Peeled commit | Equals the branch tip? |
|---|---|---|---|
| `archive/cloudflare-python-poc-2026-12` | `7c3b62c2ac2e8118cfda3605b3bf6ea6c19b7ce2` | `62e14fe954f8da9911d5acbef8aefd9a938b455c` | **yes**, `experiment/cloudflare-python-poc` is still at that commit |
| `archive/legacy-emergent-2026-12` | `f81bdeed3592ee9fc76dffea35e8c7835f3016cc` | `f740164648def1b0499a0c8258c2cea16deb0fb4` | **yes**, `conflict_011026_1230` is still at that commit |

### 8.2 PR status **[repo]**
| PR | State | Draft | Merged | Head | Mergeable |
|---|---|---|---|---|---|
| #2 | open | **yes** | no | `522235b7aa62c6c2d16c63944656f0b50b5e3d3b` (unchanged since it was last edited) | clean |
| #3 | open | no | no | `76b0dab` at the time of this check | clean |

PR #3 files: `docs/BRANCH_CONSOLIDATION_NEXT_STEPS.md`, `docs/BRANCH_CONSOLIDATION_REPORT.md` only (added): **documentation-only**.

### 8.3 Render assumptions: repository evidence vs owner-only
| | **[repo]** (what the files say) | **[owner]** (must be read in the Render dashboard; not verified) |
|---|---|---|
| Service | `render.yaml`: name `vocabist-api-staging`, Docker runtime, region Singapore, branch `main` | actual service name, branch, region |
| Root Directory | `rootDir: backend`; `docs/RENDER.md`: "Only changes under `backend/` trigger a build" | the Root Directory field in Settings -> Build & Deploy |
| Dockerfile / context | `dockerfilePath: ./Dockerfile`, `dockerContext: .` (relative to `backend/`) | the Dockerfile Path and Docker Build Context Directory fields |
| Build filters | **none** in `render.yaml` or `docs/RENDER.md` | whether Included/Ignored Paths exist |
| Auto-deploy | `autoDeployTrigger: commit` | the Auto-Deploy field (On Commit / After CI Checks Pass / Off) |
| Start command | none (`dockerCommand` absent): the Dockerfile `CMD` | whether a Docker Command override exists |
| Blueprint link | `docs/RENDER.md`: the live service was created by hand and is **not** Blueprint-managed; no record that "Generate Blueprint" was compared | whether it is linked now |

Conclusion: the repository **asserts** Root Directory `backend` and no build filter; it cannot prove the live service matches.

### 8.4 Branch-protection instructions vs the workflows **[repo]**
| Workflow (file) | Runs on | Check name(s) shown on GitHub | Usable as a required check on PRs? |
|---|---|---|---|
| Secret scan (`secret-scan.yml`) | `push`, **`pull_request`**, manual, weekly | `Pre-commit checker (tracked files)`, `Gitleaks (current tree and full history)` | **Yes** (these are the two to require) |
| Frontend checks, Backend tests, Dependency audit, Android APK, Android emulator smoke | `push` to `main` (path filters), manual (Dependency audit also weekly) | `check`, `build`, `smoke`, ... | **No**: they never start on a PR |
| npm lockfile refresh | manual only | n/a | No |
| (Supabase integration) | PR | `Supabase Preview` | No (skipped on docs PRs) |

On PR #3's head both required checks are present and **completed/success**, twice each (the `push` run and the `pull_request` run). The instructions in section 5 match this exactly; no correction was needed except the added current-settings facts in 5.2.

### 8.5 Is the known database credential still in history and in the archive tags? **[repo]** (values not shown)
- It was introduced by `a4aa354` (2026-10-01, in `backend/migrations/README.md`: 2 credential-bearing URL lines and 1 password line) and removed from the working tree by `79706a4` (2026-12-06). **It is still in history.**
- Commits that contain `a4aa354` in their ancestry: `main`, `security/remediation-2026-12`, `docs/branch-consolidation-report`, `experiment/cloudflare-python-poc` and the tag `archive/cloudflare-python-poc-2026-12`.
- **The Cloudflare branch and its archive tag still carry it in their current files**: their `backend/migrations/README.md` has the same 2 URL lines and 1 password line as `a4aa354` (identical SHA-256 fingerprints of the matched lines). `main`, PR #2 and PR #3 no longer carry it in their current files (only a placeholder).
- `conflict_011026_1230` and the tag `archive/legacy-emergent-2026-12` (unrelated history) do **not** contain it.
- Other "password =" matches in `main` are test fixtures and scanner examples, not this credential.
- **Consequence:** deleting a branch removes nothing from the tag; the credential stays public until it is **rotated**. A future history clean-up must rewrite `main`, PR #2's branch, and the tag `archive/cloudflare-python-poc-2026-12`. Rotation (`docs/security/OWNER_EXECUTION_GUIDE.md`, P1) is the only real fix.

## 9. Exact owner instructions

Do these in order. Nothing here has been done for you.

### 9.1 Check Render Root Directory and build filters **[owner]** (Render account)
1. Render Dashboard -> **vocabist-api-staging** -> **Settings** -> **Build & Deploy**.
2. Read and write down: **Root Directory**, **Dockerfile Path**, **Docker Build Context Directory**, **Auto-Deploy**, **Branch**, and the **Build Filters** (Included Paths / Ignored Paths) and **Docker Command** if shown.
3. Compare with the table in 8.3. Decision:

| Root Directory | Build filters | Meaning for a docs-only merge |
|---|---|---|
| `backend` | none, or none that match `docs/` | **no deploy** (Render builds only for changes under the root directory). Merge normally (option A) |
| `backend` | an Included Path that matches `docs/**`, or an Ignored Path list that does not cover docs | may deploy: use option B or C |
| empty / `.` | any | **will deploy** on any push to `main`: use option B or C, and review before PR #2 |
4. Screenshot the page (values only, no secrets). **STOP** if anything differs from `render.yaml`: do not merge PR #3 until you choose option B or C below.

### 9.2 Enable protection on `main` **[owner]** (GitHub repository admin)
Follow section 5.1 exactly (ruleset `Protect main`, require a pull request with 0 approvals, merge method **Merge** only, restrict deletions, block force pushes, require the two Secret scan checks, add yourself to the bypass list). Then section 5.2 (untick Squash and Rebase). Verify with the two commands in 5.3.
(Protection can be enabled before or after PR #3; enabling it first makes the merge below the first protected merge.)

### 9.3 Merge PR #3 safely **[owner]**
1. Open https://github.com/vocabl/Vocabist/pull/3 . Confirm: **Files changed = 2 files, both under `docs/`**; both checks green; "This branch has no conflicts".
2. Choose the Render safeguard from 9.1: A (nothing more), **B** (see step 4), or **C** (Auto-Deploy Off).
3. Click the green button's arrow and select **Create a merge commit** (not Squash, not Rebase).
4. On the confirmation screen the commit message is editable. Default: title `Merge pull request #3 from vocabl/docs/branch-consolidation-report`, description `docs: branch consolidation report`. **Only for option B**, change the description to `docs: branch consolidation report [skip render]`. For any other option leave it.
5. **Confirm merge.**
6. Check: GitHub -> `main` shows the new merge commit; **Render -> Deploys**: no new deploy (option A/B/C) or, if one started, `GET /healthz` is fine and the backend code is identical. If you used option C, set Auto-Deploy back (or leave it Off until PR #2).
7. Click **Delete branch** on the merged PR #3 page (`docs/branch-consolidation-report`).

### 9.4 Delete the two legacy branches after you confirm **[owner]** (anyone with push rights)
Only after 8.1 is still true (re-run the check) and you agree the work is preserved:
```bash
git fetch origin --tags --prune
# 1. Confirm each tag still points at the branch tip (the two pairs must be equal):
git rev-parse origin/experiment/cloudflare-python-poc  archive/cloudflare-python-poc-2026-12^{commit}
git rev-parse origin/conflict_011026_1230              archive/legacy-emergent-2026-12^{commit}
# 2. Delete (normal delete, no force):
git push origin --delete experiment/cloudflare-python-poc conflict_011026_1230
# 3. Confirm the tags remain:
git ls-remote --tags origin 'archive/*'
```
(GitHub alternative: Code -> Branches -> trash icon on each.) **Never delete the two `archive/*` tags.** Restore commands are in section 4. Remember the Cloudflare tag still carries the leaked password (8.5): rotate it.

### 9.5 Merge PR #2 only after C1-C7 pass **[owner]**
1. Complete **C1-C7** with evidence in `docs/security/OWNER_EXECUTION_GUIDE.md` (stage A to C: link base URL, admin pin, migration 023 applied and verified, temporary rate limits, email capacity, CORS, backup). C8 before public launch.
2. Also confirm the Supabase GitHub integration's directory path is not `backend` (section 2).
3. Mark PR #2 **Ready for review** (only then), choose **Create a merge commit**, leave the message **without** `[skip render]` (the default message does not contain it; the PR title does not either). This **deploys**; follow stage D of the guide immediately.
4. After merge and verification delete `security/remediation-2026-12`.
5. Expected final state: remote branches: **`main` only**; tags: the two `archive/*` tags.

## 10. State at the time of this re-check

| Item | State **[repo]** |
|---|---|
| Remote branches (5) | `main` `b9d108c`; `security/remediation-2026-12` `522235b`; `experiment/cloudflare-python-poc` `62e14fe`; `conflict_011026_1230` `f740164`; `docs/branch-consolidation-report` (PR #3 head) |
| Remote tags (2) | `archive/cloudflare-python-poc-2026-12`, `archive/legacy-emergent-2026-12` |
| Branch protection on `main` | **none** |
| Merge methods | merge commit, squash and rebase all enabled |
| Deleted / merged / deployed in this re-check | nothing |
