# International Vocabist

Country, interface language, explanation language, learning language (English), English
variant and time zone are independent choices. None is inferred from another, and country is
optional. Registration is open to every country.

## Countries

**250 countries and territories**: all 249 ISO 3166-1 alpha-2 codes plus XK (Kosovo,
user-assigned but supported by Unicode CLDR). The app list (`src/i18n/countries.ts`) and the
server list (`backend/preferences.py`) are identical; tests compare them. There is no duplicate
code. An earlier note of "251 entries" came from a one-off count that also matched the first
entry of the popular-countries list; the dataset itself never had a duplicate.

Names come from `Intl.DisplayNames` in the interface language, with English names as the fallback.
Flags are generated from the code. Search works by ISO code, English name or localised name,
with accents ignored. The popular list is US, GB, CA, AU, DE, FR, NL, IE, ES, IT, CH, SE, NO, DK,
FI, IN, SG, AE.

## First launch (before sign-up)

`welcome` → `(auth)/get-started` (7 steps) → register → `onboarding` (applies the choices) → Home.

| Step | Stored as | Default |
|---|---|---|
| Country (optional, Skip) | `country_code` | none |
| App language / explanation language | `interface_locale`, `explanation_language` | device language if supported, else English / English |
| English variant | `english_variant` | International English |
| Goals (one or more) | `learning_goals` (+ legacy `reason`) | none (required) |
| Daily time 5/10/15/20 | `profiles.daily_minutes` | 10 |
| Reminders | `notifications` (choices only) | all off |
| Summary → Start learning | — | — |

The draft is saved on the device at every step, including the current step, so closing the app
resumes where the user left off. After sign-up, `onboarding.tsx` sends the choices once
(`POST /api/onboarding`) and deletes the draft. If that fails, the existing questions are shown,
and their submission still includes the choices; only if the server rejects them (422) are they
dropped. The device time zone is taken at the moment of finishing. Logging in to an existing
account skips all of this.

## Existing users

No forced onboarding; nothing is reset. `profiles.preferences` defaults to `{}` (migration 011),
which reads as International English, English interface and device time zone. Goals are derived
from their previous onboarding answer. Home shows a dismissible "Confirm your region" card that
opens `/preferences?setup=1`. Signing out clears the device copy of the preferences.

## Localisation coverage

Architecture: `src/i18n/core.ts` (resolver, fallback, plurals, Intl formatters),
`src/i18n/messages/<code>.ts`, `PreferencesProvider` (`t`, `fmt`). English is the complete fallback.

**Dictionaries**

| Language | Dictionary coverage |
|---|---|
| English | Complete (reference) |
| Spanish, French, German | Every key |
| Portuguese, Italian, Dutch, Polish, Hindi | Onboarding and common labels; other keys fall back to English |

**Screens** (for Spanish, French and German; the other languages cover the onboarding rows only)

| Status | Screens |
|---|---|
| Translated | Onboarding before sign-up; Preferences; regional setup card |
| Partly translated | Welcome (headline, buttons; server settings link in English); Home (date and setup card only); Profile (join date only); Progress (session dates only) |
| English only | Login, register, forgot/reset password, post-sign-up questions, Home cards, Today's plan, Practice, sessions, Discover, word pages (including Regional English), Saved, Profile, paywall, legal pages, errors, admin |

Because most screens are English, the app labels **every language except English** as "Partly
translated". All non-English text was machine-authored and **has not been reviewed by native
speakers**; review is required before release.

## English variants

International (default), American, British, Canadian, Australian. The variant never changes a
vocabulary record.

- `backend/english_variants.py`: **42 spelling variants** (the same word, e.g. colour/color; Canadian
  and Australian forms only where well established) and **51 US/UK vocabulary pairs** (different words
  understood by both, e.g. flat/apartment). Tests compare these counts with this document.
- Word pages show a "Regional English" section only for words in that list, with the learner's
  variant marked. Other words show nothing.
- Pronunciation: US and UK recordings and IPA only where the word has them. American sets the US
  accent and British the UK accent; no Canadian or Australian pronunciation is claimed.

## Time zones and learning days

Event timestamps are UTC. Local days use the IANA zone (`zoneinfo` on the server, `Intl` on the
device), so 23-hour and 25-hour days are exact.

**Clock** (`preferences.learning_clock`, used by every endpoint): manual zone → device IANA zone in
the request → last known zone → client offset → UTC (only if nothing was sent).

**Learning day** (`daily_plan.effective_learning_day`, used by plan, mission, practice overview,
practice start/build, answers, completion, streak, weekly view, Home summary and the new-word limit):
the date on that clock, but **never earlier than a learning day already recorded** (stamped answers
and stored plans).

**Records**: each answer stores its `local_date` (the learning day), the zone, `response_time_ms`, and
`new_word` for a word's first answer.

### Travel-day policy

| Situation | Result |
|---|---|
| Zone change, same date | Same plan, same allowance (shared) |
| East across midnight (New York → London, Berlin → Kolkata) | The next learning day starts, with its own plan and allowance; earlier answers keep their date |
| West across midnight (London → New York, Kolkata → Los Angeles) | The current learning day continues until the new clock reaches the next date; nothing is reopened, re-earned or counted twice |
| Manual zone set or cleared | Takes effect immediately with the same rules |

**New-word allowance**: a word counts on the learning day it was started (`first_learning_day`, written
once by the database; else the `local_date` stamped on its first answer). That day never changes. Words
from before this rule fall back to their progress row's creation time. PostgreSQL makes the decision and
the first write in one transaction under a per-student lock (migration 012), so concurrent requests on
any number of API instances cannot exceed it, and the remaining allowance is never negative.

### Historical days (Home week, Progress charts, recent sessions)

Two days are kept apart:

- **Learning day**: the day an answer counts for (streak, allowance, plan). Stored as `local_date` when
  the answer is recorded. After flying west it can be a day ahead of the calendar.
- **Calendar day**: the local date on which the answer was given, in the clock recorded with it (`tz`).
  `daily_plan.event_calendar_day` returns it; it is not used for daily totals.

Daily totals (Home's week, the 30-day Progress chart, "new words" per day, session dates) use the
learning day, so they match the streak and allowance. The chart ends on today's learning day.

For an answer without `local_date` (recorded before it existed): its timestamp in the clock recorded
with it (`tz`), else, when neither was stored, in the student's **current** clock. That fallback is the
only estimate; it is counted in the Progress response as `activity.fallback_events`. Production
answers recorded before this release have neither field, so their days are estimated this way (no
history of a student's earlier zones exists).

With an IANA zone, each historical date uses its own UTC offset (`zoneinfo`), so 23- and 25-hour
daylight-saving days, half-hour zones (India, Adelaide) and quarter-hour zones (Kathmandu) are exact.
Only an older app that sends a bare offset and has no stored zone gets a fixed offset. Timestamps stay
in UTC and no stored answer is rewritten.

**Known, bounded effect**: moving the clock forward (flying east, or choosing a zone ahead) can start the
next learning day early, once. It cannot be repeated by switching back, because learning days never move
backwards, and no learning day ever gets more than one allowance. The rest of the plan and streak
behaviour is described in `docs/DAILY_PLAN.md`.

## Settings: what each one actually does

| Setting | Status |
|---|---|
| Country | Stored and shown; changes nothing else |
| English variant | Stored; regional notes on word pages; US/UK default accent |
| App language | Translated screens above |
| Explanation language | Default for the existing "In your language" translation |
| Time zone (device / manual) | Decides learning days everywhere |
| Time format | Used for the times shown in Preferences |
| Date format | Used for numeric dates (Preferences); the screen says so |
| Week start | **Stored only**; the screen says "doesn't change anything yet" |
| Appearance | **Stored only**; the app is light only; the screen says so |
| Daily goal | Sets the existing daily goal (plan size) |
| Goals | Stored; used for the legacy reason |
| Difficulty | **Stored only**; the screen says so |
| Reminders | **Stored only**; no permission is requested and nothing is sent; the screen says so |

## Data and API

- `011_profile_preferences.sql`: adds `profiles.preferences JSONB NOT NULL DEFAULT '{}'` (additive; tested).
  Run it in Supabase before deploying.
- `GET /api/preferences`, `PATCH /api/preferences` (`{preferences?, daily_minutes?}`, every field validated,
  unknown keys rejected, 503 with nothing changed if the database fails), optional `preferences` in
  `POST /api/onboarding`, `regional` in `GET /api/words/{id}`.
