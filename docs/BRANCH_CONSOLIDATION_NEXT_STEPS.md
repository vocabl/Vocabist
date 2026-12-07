# Branch consolidation: next steps

Date: 2026-12-07. Follows `docs/BRANCH_CONSOLIDATION_REPORT.md`. Goal: `main` as the only permanent remote branch.

**Status in one paragraph.** Both legacy branches are now preserved as annotated tags (verified on GitHub). Neither branch has been
deleted yet. PR #3 (documentation) is ready but **not merged**. PR #2 is untouched. Nothing was deployed. The remote still has
**five branches** until the steps in section 6 are done.

## 1. PR #3 inspection

Read from the GitHub API and from `git diff` against `main` (`b9d108c`):

| Item | Evidence |
|---|---|
| Base / head | `main` <- `docs/branch-consolidation-report` |
| State | open, not a draft, `mergeable: true`, `mergeable_state: clean` |
| Files in the PR when inspected (`43ed316`) | **1 file**: `docs/BRANCH_CONSOLIDATION_REPORT.md` (added, +134/-0) |
| Files after this document is added | **2 files**, both added under `docs/`: `BRANCH_CONSOLIDATION_REPORT.md` (plus a short addendum) and `BRANCH_CONSOLIDATION_NEXT_STEPS.md` |
| Application code, migrations, workflows, `render.yaml`, Dockerfile, frontend, `backend/` | **none touched** (`git diff --name-status origin/main origin/docs/branch-consolidation-report` lists only the report) |
| Checks on the PR head | `Pre-commit checker (tracked files)`: success; `Gitleaks (current tree and full history)`: success; `Supabase Preview`: skipped (no Supabase directory changes) |

**Conclusion: PR #3 is documentation-only.**

## 2. Can merging PR #3 trigger a Render deployment?

**Answer: not provable from the repository. Expected "no", but treat it as "possibly" until the Render dashboard confirms the
root directory.** The evidence:

| Evidence | What it says |
|---|---|
| `render.yaml` (`rootDir: backend`, `autoDeployTrigger: commit`) | The described service rebuilds only when files under `backend/` change. The file says it "DESCRIBES the existing, live service". |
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
| Secret-pattern scan of the tip tree (counts only, nothing printed) | no API keys or tokens; **1 file with a credential-bearing database URL: `backend/migrations/README.md`**, the already-known leaked database password (SEC-01) | none found |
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

Click **Create**. A status check name can only be chosen after it has run once; both have.

### 5.2 Repository settings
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
| 4 | Merge PR #3 with **Create a merge commit**. Do not squash | owner | `main` advances to a merge commit; PR #2's branch stays valid (it only needs to be merged with a clean tree: `main` gains docs files only) |
| 5 | Check **Render -> Deploys**: no deploy started for that commit (or it started and `GET /healthz` is fine) | owner | no behaviour change |
| 6 | Delete the branch `docs/branch-consolidation-report` (button on the merged PR) | owner | merged and verified, so safe |
| 7 | **Delete the two legacy branches** `experiment/cloudflare-python-poc` and `conflict_011026_1230`: `git push origin --delete experiment/cloudflare-python-poc conflict_011026_1230` (or the GitHub branches page). Only after confirming both archive tags still exist (section 4) | owner (not done yet) | the work stays reachable from the two tags |
| 8 | Finish C1-C7 of `docs/security/OWNER_EXECUTION_GUIDE.md`, then merge **PR #2** (merge commit, **no** `[skip render]`; this deploys) | owner | PR #2 is untouched and still a draft today |
| 9 | Delete `security/remediation-2026-12` after PR #2 is merged and verified | owner | |
| 10 | Update `docs/BRANCH_CONSOLIDATION_REPORT.md` with the final inventory (via a PR once protection is on) | engineer | `main` only |

**Final expected state:** remote branches: **`main`** only. Tags: the two archive tags (tags are not branches). Open PRs: none.

## 7. State at the time of writing (checked against GitHub, not assumed)

| Item | State |
|---|---|
| Remote branches | `main` (`b9d108c`), `security/remediation-2026-12` (`522235b`), `experiment/cloudflare-python-poc` (`62e14fe`), `conflict_011026_1230` (`f740164`), `docs/branch-consolidation-report` (PR #3) |
| Remote tags | `archive/cloudflare-python-poc-2026-12`, `archive/legacy-emergent-2026-12` |
| PR #2 | open, **draft**, not merged, head `522235b` (unchanged) |
| PR #3 | open, not merged |
| `main` | `b9d108cb060c7fddfda57170875047c5f01ebeb6`, unprotected |
| Deleted in this step | nothing (no branch, no tag) |
| Not done in this step | merge, deployment, production setting, application code change, force-push, history rewrite |
