# Vocabist product quality roadmap

The programme to make Vocabist a polished, reliable and trustworthy English-learning product, based
on the 8 December 2026 walkthrough and audit. It improves what exists. It does not add features
for their own sake.

- **Repository:** `vocabl/Vocabist`, branch `main` only.
- **Audit baseline:** `4165bba` (8 December 2026).
- **Rules:** no destructive database changes, and no production migrations, Render, Supabase,
  secret or billing changes without a separate owner decision. Nothing is deployed
  automatically: every commit carries `[skip render]`.

## Status

| Phase | Priority | Status | Commits |
|---|---|---|---|
| 1. Integrity and trust (legal, subscription, settings) | Critical | **Done** (owner details pending, F-01) | `d7c0a9a`, `e936c93`, `b712068` |
| Reliability fix: Hermes / GWP-ASan native crash (found during the audit) | Critical | **Done**, being verified in emulator runs | `7f34ca0` |
| 2. Onboarding | High | Not started | – |
| 3. Home dashboard and daily-goal metrics | High | Not started | – |
| 4. Discover, Practice and Profile structure | High | Not started | – |
| 5. Vocabulary content quality and learning effectiveness | High | Not started | – |
| 6. Reading, learning tools, real-world English | High | Not started | – |
| 7. Speaking and listening | Medium | Mostly honest already (F-50); remaining items not started | – |
| 8. Design system and international polish | Medium | Not started; brand fonts need an owner decision (F-60) | – |
| 9. Performance, reliability, release readiness | High | Not started (apart from the crash fix) | – |

**Release readiness: not ready for public launch.** Three blockers remain, none of which code
can resolve:

- the owner's legal details and legal review (F-01);
- a payment provider, if Pro is to be sold (F-10);
- testing on a physical ARM64 phone, because the shipped APK has never been launched on one
  (F-90).

## Findings register

Classes:

- **D**: confirmed defect.
- **UX**: confirmed UX problem.
- **P**: partially implemented.
- **F**: already fixed.
- **I**: intentional product decision.
- **O**: requires owner information.
- **E**: requires an external service or configuration.
- **?**: cannot be verified from the repository.

Severity: **C** critical, **H** high, **M** medium, **L** low.

### Phase 1: integrity and trust

| ID | Finding (8 Dec walkthrough / audit) | Class | Sev | Evidence | Action and status |
|---|---|---|---|---|---|
| F-01 | Legal pages showed "Operator / Address / Email: Not provided yet", "minimum age not set", "governing law not specified", "backup retention not specified" | D + O | C | `src/components/LegalPage.tsx`, `app/legal/*.tsx` at `4165bba` | **Fixed in code (`d7c0a9a`):** no placeholder lines. One "Draft, not a final policy" notice names what is missing (`src/legal.ts` `legalStatus`). Minimum age (13–21) and governing law are new owner settings, validated. **Owner:** set the `EXPO_PUBLIC_*` values (`docs/PRIVACY_FACTS.md`) and have the texts reviewed |
| F-02 | Privacy text omitted stored data: preferences, learning paths, resumable sessions | D | H | `server.py` preferences, migration 015/022 tables | **Fixed (`d7c0a9a`)** |
| F-03 | Deletion texts did not say what is kept: `entitlement_audit_log` and `billing_events` have no foreign key to `users`, so they survive account deletion | D | H | `db/base.py` `USER_DATA_TABLES`; migration 016 | **Fixed (`d7c0a9a`):** stated in Privacy and on the Delete account screen. Learning paths added to the deleted list (removed via `ON DELETE CASCADE`) |
| F-04 | Drafts presented as policies | D | H | heading only said "Draft: not yet reviewed" | **Fixed (`d7c0a9a`):** prominent draft notice; "Last reviewed" only when final |
| F-10 | Pro screen showed $49.99 / $7.99, a plan picker, "Subscribe to Pro" and "Restore purchases" with no payment provider connected | D | C | `app/paywall.tsx`; backend `server.py` `PRICING` (placeholders) | **Fixed (`e936c93`):** without a connected provider and server prices there are no prices, plans or purchase buttons, only "Pro can't be bought yet" and "Continue with Free". No price is hard-coded in the app (`src/utils/plans.ts`, tested). **Owner/external:** connect RevenueCat and replace the backend placeholder `PRICING` with provider prices before selling |
| F-11 | Pro benefits listed "Deeper insights" and "Premium tools: higher limits", which the server does not provide | D | H | no `require_pro` route; `ENTITLEMENTS` in `server.py` | **Fixed (`e936c93`):** benefits are the four real differences: new words, AI Coach, GRE/GMAT lists, hourly AI limits. A test checks them against the backend constants |
| F-12 | Locked exam showed "Unlock with Pro" although Pro cannot be bought; Profile said "Compare plans" | UX | M | `app/exam/[slug].tsx`, `profile.tsx` | **Fixed (`e936c93`):** "See what Pro includes", with a note that Pro can't be bought yet |
| F-13 | Free users shown Pro? | – | – | `useEntitlement` reads `is_pro` from the server only | No issue found; kept |
| F-20 | Appearance offered System / Light / Dark and saved the choice "for a later update"; the app is light only | D | H | `app/preferences.tsx`; `src/theme.ts` "light mode only" | **Fixed (`b712068`):** shows "Light" with "Dark mode isn't available yet"; nothing is saved. Stored values of existing users are left untouched |
| F-21 | Week start and Difficulty were saved but have no effect (`firstDayOfWeek` has no caller; nothing reads `difficulty`) | D | M | `src/i18n/core.ts`, `backend/preferences.py` | **Fixed (`b712068`):** not offered until something uses them; stored values kept |
| F-22 | Daily-goal options differed: sign-up and Preferences 5/10/15/20, old onboarding 5/10/15/30, Profile 5/10/15/20/30; a learner on 30 min saw no selection in Preferences | D | M | the four files | **Fixed (`b712068`):** one list (`DAILY_MINUTES`) plus the learner's legacy 30 when set (`dailyMinuteOptions`) |
| F-23 | Reminders | – | – | shown off and disabled with an explanation (Phase 7.2) | Already fixed; kept |
| F-24 | Partially translated languages | – | – | labelled "Partly translated" (`appTranslationStatus`) | Already fixed; kept |

### Phase 2: onboarding

| ID | Finding | Class | Sev | Evidence | Proposed action |
|---|---|---|---|---|---|
| F-30 | Two onboarding flows: pre-sign-up (`(auth)/get-started.tsx`: country, languages, English, goals, daily) and post-sign-up (`onboarding.tsx`: reason, level, minutes, exam). The second is skipped when a draft from the first exists | UX | M | `onboarding.tsx:65-85` | Merge into one three-stage flow (Your English / Your goals / Your routine) |
| F-31 | Current level never asked at sign-up; forced to B1 | UX | M | `src/i18n/preferences.ts:141-142` | Optional level step with "Not sure" |
| F-32 | Post-sign-up flow is English-only; no Skip on the optional exam step | UX | L | `onboarding.tsx` | Localise or retire |
| F-33 | Device locale used as a suggestion; interface and explanation languages separate | F | – | `get-started.tsx` | Keep |

### Phase 3: Home and metrics

| ID | Finding | Class | Sev | Evidence | Proposed action |
|---|---|---|---|---|---|
| F-40 | Home's goal card counts plan "steps" (`done_items/total_items` of `/plan/today`); Profile counts "words today" from `/home/summary` (`goal.done/target`). Different sources and units, so the numbers can disagree on the same day | UX | H | `home.tsx:210-235`, `profile.tsx:114-168`, `daily_plan.py`, `home_summary.py` | One metric: words learned today. Track reviews, answers, time and XP separately |
| F-41 | "About N words a day" formula `max(5, round(minutes*1.2))` copied in 4 places | D | M | `daily_plan.py:313`, `home_summary.py:39`, `profile.tsx:40`, `onboarding.tsx:203` | Serve the target from the API |

### Phase 4: structure

| ID | Finding | Class | Sev | Evidence | Proposed action |
|---|---|---|---|---|---|
| F-45 | Levels, topics and exams are browsable from Home, Discover and Practice; different level constants (`CEFR` / `LEVELS`) | UX | M | `discover.tsx`, `practice.tsx` | Discover is the browsing home; Practice holds activities |
| F-46 | Text import and camera reachable only from Practice ("Learn from anything") | P | L | `practice.tsx:246` | Labelled learning-tools group |
| F-47 | Profile mixes learning settings (level, reason, accent, daily goal, explanation language) with account and legal; accent (US/UK) duplicates the English variety | UX | M | `profile.tsx` | Profile overview and grouped Settings |

### Phase 5: content and learning

| ID | Finding | Class | Sev | Evidence | Proposed action |
|---|---|---|---|---|---|
| F-55 | Exam list includes "CEFR" with 0 words as a normal, tappable collection; offered as an exam in onboarding | D | H | `seed_data.py:18-23`, `exams.tsx:95`, `word_bank.json` (no `cefr` relevance) | Hide or mark empty collections; levels already exist under "Browse by level" |
| F-56 | `/exams` runs one count query per exam | D | L | `server.py:612-620` | One pass over the cached word list |
| F-57 | The machine-written-definition note appears in the Reading lookup sheet only (once per sheet); the word page shows no provenance | P | L | `src/utils/wordLookup.ts:40-45` | Single provenance line on the word page when the source is AI |
| F-58 | Session summary shows answers, correct, accuracy, and words to review/improved; no "words learned" count or XP; the next action is Smart Review only | P | M | `SessionSummary.tsx`, `session.tsx:374-386` | Add words learned and "practise the missed words" |
| F-59 | Exam counts in production | ? | – | the live DB is not readable from here | Verify after deploy |

### Phase 6: reading and tools

| ID | Finding | Class | Sev | Evidence | Proposed action |
|---|---|---|---|---|---|
| F-65 | No return to the previous reading position | UX | M | `read/[id].tsx` | Restore per article (explicitly, not through the global scroll reset) |
| F-66 | "Audio unavailable" and "Could not save" toasts give no reason or next step | UX | L | `read/[id].tsx:95-111` | Specific messages with Retry |
| F-67 | Import allows reviewing and deselecting words; the 15-word cap is not explained; no crop/rotate for photos | P | L | `import.tsx:73`, `visual-capture.tsx` | Explain the cap; `allowsEditing` for photos |
| F-68 | Empty states for comparisons, expressions and scenarios ("Nothing here yet") give no next step and cannot be told apart from load errors | UX | L | `comparisons/index.tsx:29` etc. | Distinguish empty from error; suggest alternatives |

### Phase 7: speaking

| ID | Finding | Class | Sev | Evidence | Proposed action |
|---|---|---|---|---|---|
| F-50 | Without Azure the screen explains that nothing is recorded or scored, and no microphone prompt appears | F | – | `speaking/index.tsx:269-276` | Keep; rename the entry to "Listen & Repeat" while assessment is off |
| F-51 | Pronunciation scoring needs `AZURE_SPEECH_KEY` / `AZURE_SPEECH_REGION` on the server | E | M | `ai/speech_assessment.py:51` | Owner configuration |

### Phase 8: design and accessibility

| ID | Finding | Class | Sev | Evidence | Proposed action |
|---|---|---|---|---|---|
| F-60 | Brand: the app theme is still green `#4A7C59` with Plus Jakarta Sans; only the welcome screen uses the approved navy / ivory / gold with Lora + DM Sans. The programme now names Cormorant Garamond for display type, while the welcome trial used Lora | UX + O | M | `src/theme.ts`, `welcome.tsx` | Move the approved palette into theme tokens; owner to confirm Cormorant Garamond vs Lora; the final wordmark SVG is still to come from the owner |
| F-61 | About 55–60 `Pressable`s without an explicit accessibility label (many have visible text) | UX | M | `app/` | Label icon-only controls first |
| F-62 | Few font-scale caps; tight controls may clip at large system font sizes | ? | M | device test needed | Test at 200 % text size |
| F-63 | No RTL handling (no right-to-left language offered today) | I | L | – | Only needed with RTL languages |
| F-64 | India-specific global defaults | – | – | none found (country default null, time zone from the device) | No issue |

### Phase 9: performance and reliability

| ID | Finding | Class | Sev | Evidence | Action and status |
|---|---|---|---|---|---|
| F-80 | **Intermittent native crash**: `SIGSEGV` in Hermes, open since Phase 7.1. Run 48097449430 captured it: `libc android_unsafe_frame_pointer_chase ← gwp_asan CallSiteInfo::RecordBacktrace ← GuardedPoolAllocator::deallocate ← libhermesvm.so`. The earlier crash ended in `hoost_make_fcontext` (a Boost.Context fiber frame). Same frames upstream: facebook/hermes#1873 (x86_64 emulators, open); the fix attempt #1874 was closed unmerged | D | C | crash buffer of run 48097449430; Phase 7.1 handover | **Mitigated (`7f34ca0`):** `android:gwpAsanMode="never"` through `frontend/plugins/withGwpAsanDisabled.js`; the APK check fails without it. GWP-ASan only reports memory bugs, so users notice no difference. **Verify:** repeated emulator runs, then an ARM64 phone (F-90) |
| F-81 | No retry for idempotent GETs in the API client (React Query retries once) | P | L | `src/api/client.ts` | Network retry for GETs |
| F-82 | Only the startup is measured (`src/startup/trace.ts`) | P | M | – | Measure Home, session start, article and search before optimising |
| F-90 | The shipped arm64 APK has only been installed, never launched, on any ARM64 device | ? | C | APK install job: x86_64 emulator image cannot run arm64 code | **Owner:** physical-phone test |

## Phase 1 report

**What changed and why:** no screen now claims something the product does not do.
- Legal pages carry no invented or placeholder details.
- Pro cannot appear purchasable while billing is off.
- Settings that have no effect can no longer be chosen.

**Files:**
- `frontend/src/legal.ts`
- `frontend/src/components/LegalPage.tsx`
- `frontend/app/legal/privacy.tsx`, `frontend/app/legal/terms.tsx`
- `frontend/app/account-delete.tsx`
- `frontend/src/utils/plans.ts`
- `frontend/app/paywall.tsx`
- `frontend/app/exam/[slug].tsx`
- `frontend/app/(tabs)/profile.tsx`
- `frontend/app/preferences.tsx`
- `frontend/app/onboarding.tsx`
- `frontend/src/i18n/preferences.ts`
- `frontend/src/i18n/messages/{en,es,fr,de}.ts`
- `docs/PRIVACY_FACTS.md`
- Tests: `frontend/tests/legal.test.mjs`, `plans.test.mjs`, `phase1.test.mjs`

**Reliability fix files:**
- `frontend/plugins/withGwpAsanDisabled.js`
- `frontend/app.json`
- `.github/scripts/verify-apk.sh`
- `frontend/tests/gwp-asan.test.mjs`

**Backend, database, API:** unchanged.

**Tests:** Frontend checks run 48140329483 on `b712068` passed:
- 238 of 238 tests (227 before the programme);
- TypeScript, ESLint and `expo install --check`.

- Android preview APK run 48140329111 on `b712068`:
  - built and verified (51,595,656 bytes, SHA-256 `b87a4923…6e771c`, debug-signed);
  - `gwp_asan: disabled in the manifest`;
  - installed on the emulator.
- Android emulator run 48140329297 on `b712068`:
  - production smoke passed;
  - API 101/0 and 17/0 (passed/failed);
  - signed-in UI 31/0, 2/0 and 7/0, including the 7 scroll-reset checks;
  - the zero-gap tab burst kept the app in the foreground;
  - 5 of 5 extra terminate/relaunch cycles stayed signed in.

  One clean run after the GWP-ASan change is consistent with the fix, but does not prove it on its
  own: the crash was intermittent. It keeps being watched in every emulator run (the crash buffer
  is saved), and F-90 remains.

**Still open:**
- F-01 owner legal details;
- F-10 billing provider and real prices;
- F-90 physical-device test.
