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
| Typography foundation (WP1: DM Sans + Cormorant Garamond, navy / ivory / gold tokens) | High | **Done** (app icon and splash still green, F-60) | `da2f91c` |
| 2. Onboarding (WP2) | High | **Done** | `1c4c442` |
| 3. Home dashboard and daily-goal metrics (WP3) | High | **Done** | `d235613` |
| 4. Discover, Practice and Profile structure (WP4) | High | **Done** | `7201536` |
| Daily-goal metrics (words practised, new words learned, reviews completed) | High | **Done, approved and locked** | `97f6c62` |
| Final approved logo | High | **Done. LOCKED: any change needs the owner's explicit authorisation** | `bb6852a`, `7af147b`, `b03a333` |
| 5. Vocabulary content quality and learning effectiveness | High | **Partially completed**: repository content audited and corrected, learning and presentation fixes done; production content and human review need the owner (see the Phase 5 report) | this commit |
| 6. Reading, learning tools, real-world English | High | **Partially completed**: reading, tap-to-learn, Learn from Text and Capture Words improved and tested; server-side save context and a phone check need the owner (`PHASE_6_IMPLEMENTATION_REPORT.md`) | `ab3a943`, `76189a4`, `aa142f1` |
| 7. Speaking and listening | Medium | **Partially completed**: slow playback, accent labels, listen-to-a-sentence questions and Speaking Studio reliability done and tested; real pronunciation scoring needs Azure credentials and a phone check (`PHASE_7_IMPLEMENTATION_REPORT.md`) | `2bc033d`, `7ddd065` |
| Learning experience expansion (intro, Listen & Repeat, 100 situations, 149 new confused-word sets) | High | **Done in code; content awaits review.** All 249 library records are drafts (0 published); 60 situations need proposed migration 026; scoring needs Azure (`REAL_WORLD_ENGLISH_CONTENT_REPORT.md`, `CONFUSED_WORDS_CONTENT_REPORT.md`, `LISTEN_REPEAT_IMPROVEMENTS.md`) | see the report below |
| 8. Design system and international polish | Medium | Fonts and palette done in WP1; approved logo on every brand placement; accessibility items open | `da2f91c`, `7af147b` |
| 9. Performance, reliability, release readiness | High | **Partially completed** (addendum: dark mode done in code; profile photo done in code, table migration awaiting owner approval; administrator access requires the owner, see `docs/ADMIN_ACCOUNT_RECOVERY.md`): secret scan fixed; event paging, event-loop blocking, filter escaping, bounded caches, session expiry and retry behaviour fixed and tested; CI green. Physical-device tests (F-90), production checks and owner decisions remain (`PHASE_9_IMPLEMENTATION_REPORT.md`, `RELEASE_READINESS_CHECKLIST.md`) | `d9d75b2`, `311bc1f`, `f0bd804`, `ebb7da5`, `ca5ceb5`, `70f0b18`, `1c1fe40` |

**Release readiness: not ready for public launch.** Three blockers remain, none of which code
can resolve:

- the owner's legal details and legal review (F-01);
- a payment provider, if Pro is to be sold (F-10);
- testing on a physical ARM64 phone, because the shipped APK has never been launched on one
  (F-90).

**Phase 9 release decisions** (evidence: `PHASE_9_IMPLEMENTATION_REPORT.md`,
`RELEASE_READINESS_CHECKLIST.md`):

| Area | Decision | Why |
|---|---|---|
| Code quality | GO | TypeScript, ESLint, Expo compatibility and all test suites green; Phase 9 fixes tested |
| Automated test readiness | GO | frontend 318/318, backend 962, PostgreSQL 132, API end-to-end 101/101, emulator UI 31/31 |
| Android release | CONDITIONAL GO | arm64 APK builds and installs; never launched on an ARM64 phone (F-90) |
| iOS release | NO-GO | no iOS build or device test exists |
| Backend | CONDITIONAL GO | tests green; production checks (password rotation, session-cleanup cron, backups, uptime monitor) are operator actions |
| Security | CONDITIONAL GO | secret scan green; database password rotation to be confirmed; legal texts are drafts |
| Production deployment | CONDITIONAL GO | an operator may deploy `main` after the backend conditions above; nothing was deployed in this programme |
| Public launch | NO-GO | F-01 legal details, F-10 payment provider (if Pro is sold), F-90 phone test, iPhone test |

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
| F-20 | Appearance offered System / Light / Dark and saved the choice "for a later update"; the app is light only | D | H | `app/preferences.tsx`; `src/theme.ts` "light mode only" | **Fixed (`b712068`):** shows "Light" with "Dark mode isn't available yet"; nothing is saved. Stored values of existing users are left untouched. **Superseded (Phase 9 addendum, `ca5ceb5`, owner-approved):** Light / Dark / System work and are saved (F-151) |
| F-21 | Week start and Difficulty were saved but have no effect (`firstDayOfWeek` has no caller; nothing reads `difficulty`) | D | M | `src/i18n/core.ts`, `backend/preferences.py` | **Fixed (`b712068`):** not offered until something uses them; stored values kept |
| F-22 | Daily-goal options differed: sign-up and Preferences 5/10/15/20, old onboarding 5/10/15/30, Profile 5/10/15/20/30; a learner on 30 min saw no selection in Preferences | D | M | the four files | **Fixed (`b712068`):** one list (`DAILY_MINUTES`) plus the learner's legacy 30 when set (`dailyMinuteOptions`) |
| F-23 | Reminders | – | – | shown off and disabled with an explanation (Phase 7.2) | Already fixed; kept |
| F-24 | Partially translated languages | – | – | labelled "Partly translated" (`appTranslationStatus`) | Already fixed; kept |

### Phase 2: onboarding

| ID | Finding | Class | Sev | Evidence | Proposed action |
|---|---|---|---|---|---|
| F-30 | Two onboarding flows: pre-sign-up (`(auth)/get-started.tsx`: country, languages, English, goals, daily) and post-sign-up (`onboarding.tsx`: reason, level, minutes, exam). The second is skipped when a draft from the first exists | UX | M | `onboarding.tsx:65-85` | **Fixed (`1c4c442`):** both entry points render the same three stages (`src/components/onboarding/OnboardingStages.tsx`) and send the same body (`draftToOnboardingBody`) |
| F-31 | Current level never asked at sign-up; forced to B1 | UX | M | `src/i18n/preferences.ts:141-142` | **Fixed (`1c4c442`):** optional level with CEFR descriptions; "Not sure" starts at B1 |
| F-32 | Post-sign-up flow is English-only; no Skip on the optional exam step | UX | L | `onboarding.tsx` | **Fixed (`1c4c442`):** localised shared stages; the exam step is gone (exam goal is in Learning preferences) |
| F-33 | Device locale used as a suggestion; interface and explanation languages separate | F | – | `get-started.tsx` | Keep |

### Phase 3: Home and metrics

| ID | Finding | Class | Sev | Evidence | Proposed action |
|---|---|---|---|---|---|
| F-40 | Home's goal card counts plan "steps" (`done_items/total_items` of `/plan/today`); Profile counts "words today" from `/home/summary` (`goal.done/target`). Different sources and units, so the numbers can disagree on the same day | UX | H | `home.tsx:210-235`, `profile.tsx:114-168`, `daily_plan.py`, `home_summary.py` | **Fixed (`d235613`):** Home, Practice, Profile and Learning preferences show `goal.done/target` of `/home/summary` through one cache key and one label (`src/utils/dailyGoal.ts`). Words learned and reviews completed are shown separately. See the WP3 report for why the goal counts words practised |
| F-41 | "About N words a day" formula `max(5, round(minutes*1.2))` copied in 4 places | D | M | `daily_plan.py:313`, `home_summary.py:39`, `profile.tsx:40`, `onboarding.tsx:203` | **Partly fixed (`d235613`):** one app copy (`dailyTarget`), tested against `home_summary.py`. Serving it from the API needs a backend deploy, so it is left for later |
| F-42 | Home's summary cache key held only the offset, so a day change without travel kept yesterday's numbers until a refetch | D | M | `home.tsx` `['home-summary', tzOffset]` | **Fixed (`d235613`):** keys carry zone, offset and local day (`useLocalDay` updates at midnight and on return to the app); an older-day response is refetched |

### Phase 4: structure

| ID | Finding | Class | Sev | Evidence | Proposed action |
|---|---|---|---|---|---|
| F-45 | Levels, topics and exams are browsable from Home, Discover and Practice; different level constants (`CEFR` / `LEVELS`) | UX | M | `discover.tsx`, `practice.tsx` | **Fixed (`d235613`, `7201536`):** Home keeps 5 topics and links to Discover; levels and exams moved off Home. Discover, Practice, Progress and Learning preferences use `src/utils/cefr.ts` |
| F-46 | Text import and camera reachable only from Practice ("Learn from anything") | P | L | `practice.tsx:246` | **Fixed (`7201536`):** "Learning tools" group (saved words, text, capture, reading) |
| F-47 | Profile mixes learning settings (level, reason, accent, daily goal, explanation language) with account and legal; accent (US/UK) duplicates the English variety | UX | M | `profile.tsx` | **Fixed (`7201536`):** Profile is an overview plus seven Settings destinations. The accent is not merged with the English variety: audio exists only in US and UK, and the variety has more values. Choosing American or British English already sets it (`PreferencesProvider`). The legacy "reason" is no longer edited (goals replace it); stored values are kept |

### Phase 5: content and learning

| ID | Finding | Class | Sev | Evidence | Proposed action |
|---|---|---|---|---|---|
| F-55 | Exam list includes "CEFR" with 0 words as a normal, tappable collection; offered as an exam in onboarding | D | H | `seed_data.py:18-23`, `exams.tsx:95`, `word_bank.json` (no `cefr` relevance) | **Fixed in the app (`1c4c442`, `7201536`):** onboarding no longer offers exams; Exams lists empty collections last as "No words published yet", not tappable; Discover shows only exams with words, Pro-only ones marked. The seed row itself is unchanged (no database change) |
| F-56 | `/exams` runs one count query per exam | D | L | `server.py:612-620` | One pass over the cached word list |
| F-57 | The machine-written-definition note appears in the Reading lookup sheet only (once per sheet); the word page shows no provenance | P | L | `src/utils/wordLookup.ts:40-45` | Single provenance line on the word page when the source is AI |
| F-58 | Session summary shows answers, correct, accuracy, and words to review/improved; no "words learned" count or XP; the next action is Smart Review only | P | M | `SessionSummary.tsx`, `session.tsx:374-386` | **Fixed (Phase 5):** "Practise N missed words" was already there; the summary now says "N words in this session" and shows "Today so far" with the approved daily goal (words practised, new words learned, reviews completed) from the same `/home/summary` cache as Home. No XP is shown (none exists) |
| F-59 | Exam counts in production | ? | – | the live DB is not readable from here | Verify after deploy |
| F-100 | Wrong synonyms and antonyms are graded as the correct answer of "Similar / Opposite meaning" questions (fail→lose, hot→warm, citizen→resident, xenophobia→nationalism, quantify↔approximate …) | D | H | `word_bank.json`; `practice_engine.py` uses the first listed relation as the answer | **Fixed in repository content (Phase 5):** 23 synonyms and 16 antonyms removed; a test keeps corrected pairs from being graded. **Owner:** apply to the database with `tools/apply_content_corrections.py` (dry run first) |
| F-101 | A1/A2 words tagged as GRE/GMAT/SAT vocabulary; every word-bank entry carries exam tags without a source | D | M | `word_bank.json` `exam_relevance` | **Partly fixed (Phase 5):** 104 tags removed from 72 A1/A2 entries. **Owner/editor:** justify or remove the remaining tags |
| F-102 | SAT labelled "Scholastic Assessment Test" | D | M | `seed_data.py` `EXAMS` | **Fixed in the seed (Phase 5)**, source College Board. **Owner:** update the production `exams` row (the correction tool prints it) |
| F-103 | Unlabelled IPA shows one accent as the only pronunciation (54 entries use British-only or American-only symbols) | UX | M | `seed_data.py`, `word_bank.json` | **Mitigated in the app (Phase 5):** labelled "UK" or "US" from its own symbols (`ipaLine`). **Owner/editor:** dictionary-checked labels |
| F-104 | 503 of 523 repository entries are unreviewed AI drafts | O | H | `PHASE_5_CONTENT_INVENTORY.md` | **Owner/editor:** human review before publishing; the publish gate already blocks them |

### Phase 6: reading and tools

| ID | Finding | Class | Sev | Evidence | Proposed action |
|---|---|---|---|---|---|
| F-65 | No return to the previous reading position | UX | M | `read/[id].tsx` | **Fixed (Phase 6):** position kept on this device and restored explicitly (the reader is the only screen that opts out of the global reset); Continue reading and Recently opened on the list. Server-side sync not done |
| F-66 | "Audio unavailable" and "Could not save" toasts give no reason or next step | UX | L | `read/[id].tsx:95-111` | **Partly fixed (Phase 6):** save failures say offline vs other; a saved word shows "Saved". Audio message unchanged |
| F-67 | Import allows reviewing and deselecting words; the 15-word cap is not explained; no crop/rotate for photos | P | L | `import.tsx:73`, `visual-capture.tsx` | **Fixed (Phase 6)** for the cap (explained and enforced), the word context, names and errors. Photo crop not done |
| F-105 | Article lookup ignored the sentence, stripped apostrophes/hyphens/accents and missed word forms | D | H | `wordLookup.ts`, `server.py` `/lookup` | **Fixed (Phase 6):** sentence-aware meaning (labelled), forms mapped to entries, server cache |
| F-106 | A failed or missing article showed the loading skeleton forever; the list had no error or empty state | D | H | `read/[id].tsx`, `read/index.tsx` | **Fixed (Phase 6)** |
| F-107 | Retrying comprehension questions counted the article again in Progress | D | M | `/articles/{id}/check` | **Fixed (Phase 6):** one completion per article |
| F-108 | Visual capture accepted untyped payloads (500 on a bad `max_words`) | D | M | `/visual-capture/*` | **Fixed (Phase 6):** Pydantic bodies |
| F-109 | Where a word was saved from is not stored on the server | P | M | `saved_words` has no context columns | **Owner:** approve an additive `saved_word_contexts` table; kept on the device meanwhile |
| F-110 | Native crash (SIGTRAP) in Android System WebView (`libmonochrome`) during the first network request of a cold start: React Native's cookie handler (`ReactCookieJarContainer`) opens the WebView cookie store. Seen once, in the production-build smoke step of emulator run 48271849831 (`aa142f1`); all other checks in that run passed | ? | H | `smoke/logcat-app.txt` of that run | **Monitored (Phase 9):** one occurrence, not seen in later completed emulator runs; crash detection unchanged (any app crash still fails the run). No code mitigation; check on ARM64 phones (F-90) |
| F-68 | Empty states for comparisons, expressions and scenarios ("Nothing here yet") give no next step and cannot be told apart from load errors | UX | L | `comparisons/index.tsx:29` etc. | Distinguish empty from error; suggest alternatives |

### Phase 7: speaking

| ID | Finding | Class | Sev | Evidence | Proposed action |
|---|---|---|---|---|---|
| F-50 | Without Azure the screen explains that nothing is recorded or scored, and no microphone prompt appears | F | – | `speaking/index.tsx:269-276` | **Done (`7201536`):** the Practice entry and screen title read "Listen & Repeat" while assessment is off (`/capabilities`, `/speaking/status`) |
| F-51 | Pronunciation scoring needs `AZURE_SPEECH_KEY` / `AZURE_SPEECH_REGION` on the server | E | M | `ai/speech_assessment.py:51` | **Owner configuration.** Still unverified against Azure: Phase 7 tested the server and app with the provider mocked only |
| F-111 | No slow playback | UX | M | `audio.ts` | **Fixed (`2bc033d`):** Slow / Play it slower / Slower buttons; pitch-corrected file playback. Phone check (F-90) |
| F-112 | Record could start twice; Stop and the 30 s limit could both send | D | M | `speaking/index.tsx` | **Fixed (`2bc033d`)** |
| F-113 | Leaving the app kept recording and sent it on return | D | M | `speaking/index.tsx` | **Fixed (`2bc033d`):** stopped, deleted, nothing sent |
| F-114 | No way back after denying the microphone | UX | L | `speaking/index.tsx` | **Fixed (`2bc033d`):** Try again; permission re-read on return from Settings |
| F-115 | A recording could be resent only when offline | UX | L | `speaking/index.tsx` | **Fixed (`2bc033d`):** also after 502/503/504, same request id |
| F-116 | The learner could not hear their own recording | UX | M | `speaking/index.tsx` | **Fixed (`2bc033d`):** Play my recording; file deleted on the next recording or on leaving |
| F-117 | A provider failure used up an hourly speaking attempt | D | L | `server.py` `/speaking/assess` | **Fixed (`2bc033d`)** (mock-tested) |
| F-118 | Android offered Record when the server could not convert AAC | D | M | `/speaking/status` | **Fixed (`2bc033d`):** `accepts_compressed` |
| F-119 | Speaking screen could show one sentence and play another | D | M | `speaking/index.tsx` | **Fixed (`2bc033d`):** `sentenceIndex` |
| F-120 | Sentence device-voice fallback always US | D | L | `audio.ts` | **Fixed (`2bc033d`)** |
| F-121 | Flagged words without accuracy or a way to hear them | UX | L | `speaking.ts` | **Fixed (`2bc033d`)** (mock-tested) |
| F-122 | Speaking picker ignored the learner's level | UX | L | `speaking/index.tsx` | **Fixed (`2bc033d`)** |
| F-123 | Listening practice was single words only | P | M | `server.py` listening source | **Fixed (`2bc033d`):** `listening_sentence` from stored examples, one hearable answer |
| F-124 | "Recorded pronunciation" shown when a UK request played a US recording | UX | L | `PronunciationControls.tsx` | **Fixed (`7ddd065`):** the label names the accent that played |
| F-125 | ffmpeg conversion blocked the event loop | D | L | `server.py` | **Fixed (`2bc033d`):** worker thread |
| F-126 | Speaking rate limit and duplicate cache are per process | P | L | `server.py` `_speak_hits` | **Assessed (Phase 9):** adequate with one worker and one instance (current `render.yaml`); dicts now bounded. Before scaling out: shared limit table and RPC in Supabase (proposal in `PHASE_9_IMPLEMENTATION_REPORT.md`) |
| F-127 | `speaking_attempt` events have no retention limit beyond account deletion | O | L | `analytics_events` | **Owner:** decide a retention period |

### Phase 8: design and accessibility

| ID | Finding | Class | Sev | Evidence | Proposed action |
|---|---|---|---|---|---|
| F-60 | Brand: the app theme is still green `#4A7C59` with Plus Jakarta Sans; only the welcome screen uses the approved navy / ivory / gold with Lora + DM Sans. The programme now names Cormorant Garamond for display type, while the welcome trial used Lora | UX + O | M | `src/theme.ts`, `welcome.tsx` | **Done in the app (`da2f91c`):** DM Sans and Cormorant Garamond tokens, navy / ivory / gold palette, Lora and Plus Jakarta removed. **Done (`7af147b`):** the owner's final logo replaced the green icon, the splash image and the welcome mark (see "Final approved logo") |
| F-69 | Cormorant Garamond files are not subset (about 1 MB each, about 2 MB added to the APK) | P | L | `assets/fonts/CormorantGaramond-*.ttf` | Subset to Latin with fontTools when it is available |
| F-61 | About 55–60 `Pressable`s without an explicit accessibility label (many have visible text) | UX | M | `app/` | Label icon-only controls first |
| F-62 | Few font-scale caps; tight controls may clip at large system font sizes | ? | M | device test needed | Test at 200 % text size |
| F-63 | No RTL handling (no right-to-left language offered today) | I | L | – | Only needed with RTL languages |
| F-64 | India-specific global defaults | – | – | none found (country default null, time zone from the device) | No issue |

### Phase 9: performance and reliability

| ID | Finding | Class | Sev | Evidence | Action and status |
|---|---|---|---|---|---|
| F-80 | **Intermittent native crash**: `SIGSEGV` in Hermes, open since Phase 7.1. Run 48097449430 captured it: `libc android_unsafe_frame_pointer_chase ← gwp_asan CallSiteInfo::RecordBacktrace ← GuardedPoolAllocator::deallocate ← libhermesvm.so`. The earlier crash ended in `hoost_make_fcontext` (a Boost.Context fiber frame). Same frames upstream: facebook/hermes#1873 (x86_64 emulators, open); the fix attempt #1874 was closed unmerged | D | C | crash buffer of run 48097449430; Phase 7.1 handover | **Mitigated (`7f34ca0`):** `android:gwpAsanMode="never"` through `frontend/plugins/withGwpAsanDisabled.js`; the APK check fails without it. GWP-ASan only reports memory bugs, so users notice no difference. **Verify:** repeated emulator runs, then an ARM64 phone (F-90) |
| F-81 | No retry for idempotent GETs in the API client (React Query retries once) | P | L | `src/api/client.ts` | **Partly addressed (Phase 9):** query retries now limited to offline, timeout, 5xx, 408 and 429 (`requestPolicy.ts`) |
| F-82 | Only the startup is measured (`src/startup/trace.ts`) | P | M | – | Open: Phase 9 measured bcrypt stalls and event paging in CI; no in-app timing of Home, session start, article or search yet |
| F-90 | The shipped arm64 APK has only been installed, never launched, on any ARM64 device | ? | C | APK install job: x86_64 emulator image cannot run arm64 code | **Requires owner action (pending):** no physical-device evidence. Reproducible checklist in `docs/PHYSICAL_DEVICE_TEST_CHECKLIST.md` (Phase 9) |
| F-91 | In the zero-gap tab-burst check the app left the foreground | – | – | emulator logcat: a system HOME intent from taps that landed in the gesture area; no crash, no ANR | Not an app defect; no app change. If it recurs, move the burst taps above the gesture area |
| F-92 | "Secret scan" fails on every commit since `0f052e5` | ? | M | the flagged lines are in vendored third-party Python packages under `cloudflare-poc/python_modules/` and `.dryrun/` (cryptography, pydantic, dnspython, PyJWT test vectors and docs) | **Completed (`d9d75b2`):** both scanners skip only the vendored `cloudflare-poc` package directories; one reviewed benchmark-id false positive listed; source, results and full history still scanned; Secret scan green (run 48289839858). Optional owner choice: remove the generated files from the repository |
| F-128 | Event reads truncated to at most 1000 arbitrary rows (PostgREST `max-rows`, no ORDER BY) | D | H | `db/supabase_repo.py` `get_events_since` | **Completed (`311bc1f`):** keyset pages by id; tested with a fake PostgREST client |
| F-129 | bcrypt on the event loop (223 ms verify, 228 ms stall on a CI runner) | D | M | `server.py` auth handlers | **Completed (`311bc1f`):** worker thread; stall 6 ms |
| F-130 | PDF parsing on the event loop, no time limit | D | M | `/extract-pdf` | **Completed (`311bc1f`):** worker thread, 25 s limit |
| F-131 | `/words` loaded all progress for one page | D | M | `server.py` `list_words` | **Completed (`311bc1f`)** |
| F-132 | Progress loaded 2-3 times per request in `/progress/overview` and `/practice/start` | P | M | `server.py` | Proposed; needs measurement on real data |
| F-133 | Two uncached database calls per authenticated request | P | L | `get_current_user` | Proposed only; a cache would delay revocation |
| F-134 | No `analytics_events (user_id, event, …)` index | P | L | migration 007 | **Requires owner action:** approve after `EXPLAIN` on production data |
| F-135 | Whole published-words table reloaded every 60 s without a lock | P | L | `find_published_words` | Kept (small catalogue) |
| F-136 | Session ended on the server not noticed while the app was open | D | M | `src/api/client.ts` | **Completed (`311bc1f`):** 401 re-checks once, signs out only if confirmed |
| F-137 | Previous learner's cache kept after a resume-time sign-out | D | M | `AuthContext.tsx` | **Completed (`311bc1f`)** |
| F-138 | Late responses could refill the cache after sign-out | D | M | `AuthContext.tsx` | **Completed (`311bc1f`):** `cancelQueries` before `clear` |
| F-139 | 4xx answers retried; about a minute of skeleton on a hung request | UX | L | `_layout.tsx` | **Completed (`311bc1f`)** |
| F-140 | Session finish waited for optional reads when offline; could run twice | UX | L | `session.tsx` | **Completed (`311bc1f`)** |
| F-141 | Unbounded in-process dicts; duplicate-answer cache cleared wholesale | D | L | `server.py` | **Completed (`311bc1f`):** `process_state.py` |
| F-142 | Exception messages in logs | D | L | `server.py` | **Completed (`311bc1f`)** |
| F-143 | API exits if the database is down at start; Render health check does not test the database | P | M | `server.py` startup, `render.yaml` | **Requires owner action:** uptime monitor on `/readyz`; keep `/healthz` for Render |
| F-144 | No central environment check; unset `DB_BACKEND` falls back to MongoDB | P | M | `db/__init__.py` | Documented (release checklist); `render.yaml` marks it required |
| F-145 | Search text could change the PostgREST filter; filter values unquoted | D | M | `db/supabase_repo.py` | **Completed (`311bc1f`)** |
| F-146 | AI, speaking and login limits are per process | P | L | `server.py`, `password_reset.py` | See F-126 |
| F-147 | Session cleanup cron not in any migration | ? | L | `db/supabase_repo.py:7` | **Requires owner action:** confirm the pg_cron job |
| F-148 | `CORS_ORIGINS` defaults to `*` | I | L | `server.py:44` | Kept (bearer tokens, no cookies) |
| F-149 | No profile photo option | P | M | `Avatar.tsx`, `ProfileUpdateBody` | **Partially completed (`70f0b18`, `1c1fe40`):** app and API done and tested; **requires owner action:** approve and run `migrations/proposed/025_user_avatars.sql` (until then 503 and initials); device check |
| F-150 | Supabase Storage unused and outside backups | I | – | backend, docs | Decision: photos in a service-role-only table, not Storage |
| F-151 | Light appearance only | P | M | `theme.ts` | **Completed in code (`ca5ceb5`):** Light / Dark / System, saved, live; device check of every screen pending (F-90 checklist) |
| F-152 | Original administrator cannot sign in | ? | H | owner report | **Requires owner action:** production not changed; diagnosis and procedure in `docs/ADMIN_ACCOUNT_RECOVERY.md`, tooling and tests in `ebb7da5` |
| F-153 | Case-sensitive email lookup at sign-in | D | M | `get_user_by_email` | **Completed (`ebb7da5`)** |
| F-154 | No operator diagnosis or reset path without email delivery | P | M | `password_reset.py` | **Completed (`ebb7da5`):** `tools/admin_account.py` |
| F-155 | A listed admin address could be re-registered by anyone if `ADMIN_USER_IDS` is empty | P | H | `admin_routes.py` | **Requires owner action:** set `ADMIN_USER_IDS` with the admin's user id (procedure step 3) |
| F-156 | Privacy text said recordings leave the phone at once | D | L | `privacy.tsx` | **Completed (`1c1fe40`)** |
| F-157 | **Answer leakage**: questions showed the target word in the stem ("Which word means: Social describes …") or as the only option repeating it; wrong options named their own words; some instructions contained the target ("choose", "listen"); "Which sentence uses X correctly?" was always guessable | D | C | owner's Android test; `practice_engine.py` used stored definitions as written; repository audit: 1,162 of 6,944 built questions leaked, 653 self-naming wrong options | **Completed in code (this commit):** `answer_leak.py` (token-aware rules, safe definition rewrites, validation of every built question, fallback or skip, safe log line), app safety net for stored items; after: 0 leaks. **Requires owner action:** deploy the API, run the read-only production audit, review `answer_leak_preview.json` (88 rewrites, 3 for human review). Report: `ANSWER_LEAKAGE_AUDIT.md` |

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

## WP1 report: typography foundation (`da2f91c`)

**Implemented:**
- DM Sans (Regular, Medium, SemiBold) for all interface and learning text.
- Cormorant Garamond (Regular, SemiBold) for the wordmark, page titles (`display`), the word page headword, lesson cards and the reader's lookup headword. Serif sizes are about 20 % larger, because Cormorant has a small x-height.
- Families, sizes and line heights are theme tokens (`src/theme.ts` `typography`, `AppText` `family`). Fonts load in `app/_layout.tsx` before the first screen is shown, so text never changes font after it appears.
- The navy / ivory / gold palette is in the theme tokens. Green is used only for success states.
- Lora and Plus Jakarta Sans were removed.

**Not changed:**
- Learning content stays in DM Sans.
- The app icon and splash background are still green (F-60).
- The Cormorant files are not subset (F-69).

**Tests:** Frontend checks run 48219819817: 243/243 tests, TypeScript, ESLint, `expo install --check`.

**Device:**
- APK run 48219819964: 51,991,676 bytes, SHA-256 `a83673e4…1da76c4e5`, GWP-ASan disabled.
- Emulator run 48219819905: API 101/0; UI 31/0, 2/0, 7/0; 5/5 relaunch cycles.
- Screenshots checked: Cormorant on the wordmark, headline and headword; DM Sans elsewhere.

## WP2 report: onboarding (`1c4c442`)

**Implemented:** one onboarding with three stages, used by both entry points (before sign-up in `(auth)/get-started.tsx`, and after a Google sign-in without a draft in `onboarding.tsx`). It shows "1 of 3".
- **Your English:** optional CEFR level with a short description of each level, or "Not sure" (B1); English variety; explanation and app language; optional country, suggested from the device.
- **Your goals:** optional multi-select; Skip is shown while nothing is chosen.
- **Your routine:** 5 / 10 / 15 / 20 minutes, with the server's words-a-day estimate.

Both entry points send the same body (`draftToOnboardingBody`).

**Not changed:**
- Existing users are not asked again: `routeFor` only sends `onboarded === false` users to onboarding.
- Legacy 30-minute goals are kept and shown (`dailyMinuteOptions`).
- The API body and the session authentication are unchanged.

**Tests:** 10 acceptance tests (`tests/onboarding.test.mjs`); 255/255. Frontend checks run 48222748471 passed (TypeScript, ESLint).

**Device:** the APK and emulator runs for `1c4c442` were cancelled when `d235613` was pushed (the workflows cancel superseded runs). The `d235613` runs below include WP2: the smoke test tapped "Get started" and the new onboarding opened, and the API check "onboarding completes" passed. Completing all three stages on the device is not automated yet.

## WP3 report: Home dashboard and daily goal (`d235613`)

**Home, in order:**
- A. Welcome: date, greeting, avatar.
- B. Daily goal: "N of M words today" with progress, words to go and about how many minutes are left. Below it: words learned and reviews completed, the plan's next step, the streak line, one main action and "See today's plan".
- C. Continue learning: one row, in this order of preference: an unfinished session, then the next step of the active learning path, then the last word studied.
- D. Reviews waiting, with an empty state.
- E. One recommendation: the evidence-based one, else a reading, else "Follow a learning path".
- F. Explore vocabulary: 5 topics and "See all" to Discover.
- This week: activity chart; details are in Progress.

Removed from Home: "Browse by level" chips and the exam card (both are in Discover), the separate reading row and the separate path card.

**Metric definitions** (`src/utils/dailyGoal.ts`; all from `/home/summary` on the learner's local day):

| Metric | Definition | Field |
|---|---|---|
| Daily goal: words practised | Distinct words started or reviewed today; a word counts once | `goal.done` / `goal.target` |
| Words learned | Words started today | `today.new_words` |
| Reviews completed | Distinct words reviewed today that were not started today, so never double counted | `today.reviews` |
| Questions answered | Every answer submitted today | `today.answered` |
| Learning time | Not measured. Only "about N min left", from the time budget | – |
| XP | Not shown; the app has no XP display | – |

**Why the goal counts words practised, not only new words:**
- The target `max(5, round(minutes × 1.2))` is sized for due reviews plus new words, and the plan puts reviews first.
- The Free plan allows 8 new words a day, while targets reach 24.
- So a new-words-only goal would often be unreachable, and would penalise doing due reviews.
- New words are still shown on their own line.

**Consistency:**
- Home, Practice, Profile and Learning preferences read one cached response (`homeSummaryKey`: zone, offset and local day) and use one label.
- The keys change at local midnight and when the app returns on a new day (`useLocalDay`).
- A response for an earlier day is refetched.

**Not changed:**
- The backend and the API: the deployed API is not redeployed automatically, so the app works with the current responses.
- The plan screen.

**Tests:** 10 acceptance tests (`tests/home.test.mjs`); 265/265. Frontend checks run 48223576251 passed (TypeScript, ESLint, `expo install --check`).

**Device:**
- APK run 48223576232: 51,994,176 bytes, SHA-256 `69fa7b9e…6713a22f`, GWP-ASan disabled, artifact `vocabist-preview-arm64` (id 16247009581).
- Emulator run 48223576227: API 101/0 and 17/0; UI 31/0, 2/0, 7/0, including "Home shows the daily plan" and the 7 scroll-reset checks; 5/5 relaunch cycles.

## WP4 report: Discover, Practice, Profile and Settings (`7201536`, `d86e16b`, `3d3ee65`, and the text fix in this commit)

**Implemented:**
- The five tabs are unchanged.
- **Discover:** search, CEFR levels (shared `src/utils/cefr.ts`), topics, exams, picked-for-you (related to the learner's words and reading) and recommended. Exams show only lists with published words; Pro-only lists say "part of Pro" (`src/utils/exams.ts`).
- **Exams:** empty collections, such as "CEFR" with 0 words, are listed last as "No words published yet" and cannot be opened.
- **Practice**, four groups:
  - Daily learning: Learn new words, Smart Review, Strengthen weak words.
  - Skills: Listen & Repeat (or Speaking practice when scoring is on), Listening, Real-world English, Easily confused words.
  - Structured learning: Learning paths, Exam preparation, Phrasal verbs & expressions, practise a level or topic.
  - Learning tools: Saved words, Learn from your text, Capture words, Read and learn.
  - Removed duplicates: "Words slipping away" (same as Smart Review) and "Related words" (only pointed at Discover).
- **Speaking:** the Practice entry and the screen title read "Listen & Repeat" while pronunciation assessment is off.
- **Profile** is an overview: identity, level, streak, words learned, today's goal, plan, a link to Progress. Below it are seven Settings destinations:

| Destination | Route | Contents |
|---|---|---|
| Learning preferences | `/settings/learning` (new) | level with CEFR description, daily goal, goals, exam goal, explanation language link, pronunciation audio |
| Language & region | `/preferences?section=region` | country, English, app language, explanation language, time zone, time and date formats |
| Appearance | `/preferences?section=appearance` | Light only, says dark mode isn't available |
| Notifications | `/preferences?section=notifications` | reminders shown off and disabled; the destination says they aren't available |
| Account & security | `/settings/account` (new) | name, email, change password, delete account, sign out |
| Subscription | `/paywall` | unchanged honest Pro screen |
| Support & legal | `/settings/support` (new) | privacy, terms; contact only when `EXPO_PUBLIC_SUPPORT_EMAIL` is set |

**Not changed:**
- `/preferences` without a section still shows every preference, so old links, the regional setup (`?setup=1`) and the emulator checks still work.
- API calls and stored values are the same as before. The legacy "reason" stays stored, but is no longer edited.
- The accent is not merged with the English variety (see F-47).
- No operator details were invented, and no unavailable setting was switched on.

**Tests:**
- 12 acceptance tests (`tests/structure.test.mjs`); 277/277.
- Five existing assertions that pointed at Profile were moved to the files the controls now live in, at the same strength (`home`, `i18n`, `phase1`, `phase72` tests).
- Frontend checks run 48226558570 (`7201536`) passed: TypeScript, ESLint, `expo install --check`.

**Device:**
- APK run 48229936145 (`d86e16b`): 52,007,244 bytes, SHA-256 `bf124553…c0278f468d8`, GWP-ASan disabled, artifact `vocabist-preview-arm64` (id 16250191593).
- Emulator run 48226558639 (`7201536`): 30/1. The final tab tap of the rapid-switching check was lost, so it ended on Profile.
- Emulator run 48229936337 (`d86e16b`): 30/1. The app went to the launcher during the same check. The system log shows a HOME intent from the launcher (uid 10169), with no crash and no ANR. The taps were about 25 px from the bottom edge, inside the gesture area (F-91).
- `3d3ee65`: the driver now taps just inside the top edge of each tab button.
- Emulator run 48233416239 (`3d3ee65`): API 101/0 and 17/0; UI 31/0, 2/0, 7/0, including all 7 scroll-reset checks; zero-gap burst stayed in the app; 5/5 relaunch cycles.
- Screenshots checked: Home goal card ("8 of 12 words today · 4 words to go · about 4 min left"), Practice groups, Profile overview and Settings list.
- Fixed from the screenshots:
  - "Intermediate" broke mid-word in the Profile stats (`d86e16b`).
  - Some subtitles were cut off on the 320-px screen, including the Listen & Repeat note. They are shortened in this commit.

**Still open (owner):**
- F-01: legal details.
- F-10: payment provider and prices.
- F-90: test on a physical ARM64 phone.
- F-60: app icon and splash.
- F-92: vendored packages fail the secret scan.
- F-69: font subsetting.

## Final approved logo: LOCKED

**Status: LOCKED.** The owner supplied this logo as final on 9 December 2026. It replaces every earlier concept: the green icon, the book-symbol mark and the wordmark typed in Cormorant Garamond. **No one may change, redraw, replace or add to it without the owner's explicit authorisation.** Cormorant Garamond and DM Sans stay the app's fonts, but neither may be used to draw the wordmark.

**Source:**
- The image the owner attached to the Kiro task, taken unchanged from the session's attachment data. Both attachments were byte-identical.
- It is a JPEG, 1536 × 512, 34,531 bytes.
- SHA-256 `19624da906dd9985eb09838e62264fefb8cad4643cfa1b770735dbff59c751e0`.

**Assets:**

| File | What it is | Size |
|---|---|---|
| `frontend/assets/brand/source/vocabist-logo-original.jpg` | the supplied file, byte for byte (never edited) | 1536 × 512 |
| `frontend/assets/brand/vocabist-logo-master.png` | lossless master, pixels identical to the original | 1536 × 512 |
| `frontend/assets/brand/vocabist-logo.png` | background removed (only pixels within 14 of the background `#FDF8F2`; 0 logo pixels changed), empty margin trimmed | 1225 × 349 |
| `frontend/assets/icon.png` | the logo scaled evenly onto its own ivory, 86 % of the width | 1024 × 1024 |
| `frontend/assets/adaptive-icon.png` | Android adaptive foreground: the logo at 58 % of the width, inside the 66 dp safe circle; background `#FDF8F2` | 1024 × 1024 |
| `frontend/assets/splash-icon.png` | splash image (same file as `vocabist-logo.png`), shown 180 dp wide on `#FDF8F2` | 1225 × 349 |
| `frontend/assets/favicon.png` | web favicon: the logo on ivory | 48 × 48 |
| `frontend/assets/brand/manifest.json` | hashes, sizes, background colour, trim box and the pixel checks | – |

**How the assets are made:**
- `scripts/brand/make_brand_assets.py`, run by `.github/workflows/brand-assets.yml` with Pillow 11.3.0. It draws nothing: it only re-encodes losslessly, removes background, trims empty margin and scales evenly.
- Workflow run 48246260710 rebuilt the assets and matched the committed files exactly.
- In the app, the logo is shown only through `src/components/BrandLogo.tsx`, which keeps the 1225 : 349 aspect ratio.

**Placements:**

| Placement | Before | After (verified) |
|---|---|---|
| Welcome screen | book-symbol mark, "Vocabist" typed in Cormorant, gold bar | `BrandLogo` (176–232 dp wide) |
| Android splash | old image | the logo on `#FDF8F2` |
| Android launcher icon (adaptive) | old green design, background `#4A7C59` | the full logo on ivory |
| Legacy square icon (`icon.png`, Android 7 and older, iOS) | old green design | the full logo on ivory |
| Web favicon | old green design | the full logo on ivory |
| Android theme colour (`primaryColor`) | `#4A7C59` | navy `#0B2545` |

No other screen displayed a logo; screens that only mention "Vocabist" in a sentence are unchanged. The old book-symbol component (`VocabistMark`) was deleted.

**Emulator evidence:**
- Run 48249621048, on `b03a333`:
  - API checks: 101 passed, 0 failed; NVIDIA phase 17/0.
  - UI checks: 31/0 for the learner, including "Home shows the daily plan", navigation, scroll reset and restart; 2/0 for NVIDIA features; 7/0 for admin.
  - Zero-gap tab burst stayed in the app; 5/5 extra restart cycles stayed signed in.
  - Screenshots: `01-welcome.png`, `brand-splash-0.png`, `base-83-brand-launcher-2.png`.
- The earlier run 48246261138, on `7af147b`, failed one check, "Home shows the daily plan". This was not an app defect: the metric rows added in `97f6c62` made the goal card taller, so the driver's text "See today's plan" was below the fold. `b03a333` makes the check accept the goal title "words practised today" as well.

**Launcher icon readability:**
- In the app drawer at real size (48 dp; the emulator draws 1 px per dp), the whole icon is visible.
- The navy "Vocabist" and the gold underline are uncropped and undistorted, on an ivory circle.
- The wordmark is readable but small: about 38 dp wide, with letters about 7 dp tall, because a 3.5 : 1 wordmark must fit inside Android's round safe area.
- No symbol was invented and the artwork was not cropped. The 48 px favicon is readable only just, and its underline is a hairline.

**Remaining limitations:**
- The launcher icon reads less clearly than a symbol-style icon would. Changing that needs a new approved artwork from the owner.
- The background-only variant keeps the original JPEG pixels at the letter edges, including a faint light edge. On the ivory screens it can't be seen; on a dark background it would be.
- There is no dark-mode or monochrome (themed) icon variant. A themed icon needs an owner-approved single-colour artwork.
- Not yet checked on a physical ARM64 phone (F-90).

## Phase 5 report: vocabulary content quality and learning effectiveness

**Status: partially completed.** The engineering work is done and verified. The rest needs the
owner: production data, human review, and licensed pronunciation data.

| Item | Status |
|---|---|
| Content inventory (`PHASE_5_CONTENT_INVENTORY.md`) | Completed for the repository (523 entries); production not inspected (owner action) |
| Repeatable read-only audit (`content_audit_rules.py`, `tools/phase5_audit.py`, tests) | Completed |
| Full audit: deterministic over 523 entries and editorial reading of all 523 | Completed (findings in `PHASE_5_CONTENT_FINDINGS.md`, full output in `phase5/content_audit.json`) |
| High-confidence corrections in repository content | Completed: 104 field corrections on 87 entries; ids unchanged |
| Corrections for production | Prepared, not applied (owner action): `tools/apply_content_corrections.py`, a dry run by default, compare-before-change |
| Editorial proposals | 19 open (owner or editor) |
| Session summary linked to the approved daily goal | Completed |
| Honest IPA accent labels | Completed in the app; dictionary-checked labels need the owner |
| Human review of the 503 AI drafts | Blocked on the owner or an editor |

**Not changed:**
- the API contracts, the database schema and the backend code paths that serve learners;
- FSRS-6 scheduling and review history;
- the daily-goal definitions (`97f6c62`);
- the brand.

Only these backend files changed: content files, new pure modules, tools, and tests.

**Tests:**
- Frontend: 288/288 (3 new in `tests/content-learning.test.mjs`).
- Backend: 19 new in `tests/test_phase5_content.py`, added to CI. Locally, the 75 content tests
  that run without FastAPI passed. The full backend suite runs in CI (Backend tests workflow).


## Learning experience expansion report

**Status: done in code. The content needs review, and one migration needs the owner's approval.**

| Item | Status |
|---|---|
| Learn New Words intro: illustration, session information, preview of new words with meaning, pronunciation and example indicators, scrolling layout, fixed Start | Done (`LISTEN_REPEAT_IMPROVEMENTS.md`) |
| Listen to all words, audio preparation with progress and retry, one audio lookup per word, generated audio cached on the phone | Done; not yet tried on a device |
| Listen & Repeat: local Record, Stop, Cancel, Play my recording, Delete, Record again; Send only with a configured provider; no score without one; nothing sent automatically | Done; real scoring needs Azure credentials |
| Real-world English: 100 situations across all 20 requested categories, A1–C2 | Written and checked; **0 published, 100 drafts** (`REAL_WORLD_ENGLISH_CONTENT_REPORT.md`) |
| Easily Confused Words: 149 new sets (155 with the 6 curated) across 7 categories, all 20 required pairs | Written and checked; **0 published, 149 drafts** (`CONFUSED_WORDS_CONTENT_REPORT.md`) |
| Admin Content library: preview from the files, search, filters, paging, import as pending review, JSON edit, publish after review, reject | Done |
| Learner lists: search, category and level filters, Load more, honest empty states | Done |
| Proposed migration 026 (12 new situation categories) | **Awaiting owner approval**; tested in PostgreSQL; not applied |

**Backend changes outside the new modules:**

- `GET /api/scenarios` and `GET /api/comparisons` accept `q`, `category`, `level`, `offset` and
  `limit`, and add `total`, `has_more` and counts. Without `limit` they return every match, as
  before.
- The comparison detail view also returns `part_of_speech`, `use` and `examples` when a record
  has them.
- The repository's scenario and comparison lists read up to 2,000 rows instead of 500.
- Editing a published AI-drafted row now passes the review requirement. The editor is a person,
  and every other publish check still applies.
