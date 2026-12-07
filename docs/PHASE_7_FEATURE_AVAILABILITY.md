# Phase 7 feature availability

How each product feature is reached in the app and what it needs. "No provider" means the
feature works with only the backend and database. Provider settings are listed in
`docs/PROVIDER_CONFIGURATION.md`.

The Home tab's main action is still the daily plan. Phase 7 did not change Home.

| # | Feature | Where in the app | Needs | Without the provider |
|---|---|---|---|---|
| 1 | Daily plan | Home (main action), Practice → Today | No provider | — |
| 2 | Learn new words | Practice → *Learn new words* | No provider | — |
| 3 | Review (FSRS-6) and Smart Review | Home, Practice → *Words slipping away*, `/review` | No provider | — |
| 4 | Practise weak, saved, level and topic words | Practice → *Practise and strengthen*, *Focused practice*, *By level*, *By topic* | No provider | — |
| 5 | Listening practice | Practice → *Listening practice* | No provider (device speech or dictionary audio) | Generated audio is replaced by dictionary or device audio |
| 6 | Word lesson (meanings, examples, partners, grammar, regional notes) | Any word | No provider | — |
| 7 | Pronunciation audio | Word page, sessions | Optional NVIDIA Riva TTS | Dictionary audio, else the device voice |
| 8 | AI Coach ("Explain it another way") | Word page | NVIDIA | The word page says AI explanations are not available; checked content stays |
| 9 | Translation of definitions | Word page → translate | NVIDIA | "Translation is unavailable right now" |
| 10 | Connected words (knowledge graph) | Word page → *Explore connected words*, `/connections` | No provider | — |
| 11 | Learning paths | Practice → *Learning paths* | No provider (AI copy optional) | Rule-based path copy |
| 12 | Phrasal verbs, idioms and expressions | Practice → *Phrasal verbs & expressions* | No provider | — |
| 13 | Easily confused words | Practice → *Easily confused words* | No provider | — |
| 14 | Real-world scenarios and written replies | Practice → *Real-world English* | No provider (AI opinion optional) | Verified checks only, labelled as such |
| 15 | Speaking Studio | Practice → *Speaking practice* (now with a word picker), word page → *Practise saying it*, scenario replies | Azure AI Speech for scores | Listen-and-repeat. No microphone request, no recording, no score |
| 16 | Reading articles | Practice → *Learn from anything* → *Read and learn* (`/read`) | No provider | — |
| 17 | Learn from your text (paste or PDF) | Practice → *Learn from anything* → *Learn from your text* | No provider | — |
| 18 | Capture words from a photo | Practice → *Learn from anything* → *Capture words* | NVIDIA (vision model) | The screen says photo reading is not available and links to text/PDF import |
| 19 | Exam preparation | Practice → *Learn from anything* → *Exam preparation*, Discover | No provider | — |
| 20 | Discover and search | Discover tab | No provider (semantic search optional) | Text search |
| 21 | Progress and insights | Profile → Progress | No provider | — |
| 22 | Pro subscription | Paywall | RevenueCat | Purchases cannot be verified; admin grants work |
| 23 | Password reset | Sign-in → *Forgot password* | Resend email | No email is sent |
| 24 | Admin (review, imports, providers) | Profile → Admin (admins only) | `ADMIN_EMAILS` | Not shown; the admin screens redirect non-admins |

## Changes in Phase 7

- **Practice tab:** *Learn from anything* (reading, text/PDF import, photo capture, exams) was
  hidden behind a collapsed "More ways to learn" disclosure. It is now an always-visible section.
- **Speaking Studio:** opening it from the Practice tab without a word showed only "Open a
  word and choose 'Practise saying it'". It now offers saved words first, then other published
  words, and a link to phrasal verbs and expressions. After practising, *Choose another word*
  returns to the picker. Without Azure the screen offers *Listen* and says nothing is recorded
  and no score is shown. The microphone permission is requested only from the *Record* button,
  which exists only when the server reports that assessment is available.
- **AI Coach:** when `/capabilities` reports `ai_coach: false`, the word page shows a short
  "not available" note instead of a button that would fail. A 503 from the endpoint now gives
  the same message instead of a generic error.
- **Photo capture:** when `visual_capture_ai` is false, the screen says so and links to
  text/PDF import. The picker stays, so the feature remains visible.
- **Admin:** a client guard (`app/admin/_layout.tsx`) redirects non-admins to Profile. The server
  already refused them (`get_current_admin`). New *Provider readiness* screen.

When `/capabilities` cannot be loaded (offline, older server), every feature is treated as
possibly available and uses its own error handling, so nothing is hidden by mistake.

## Not verified

These states were checked by unit and API tests and by reading the code. They were not exercised
on a physical device. See `docs/PHASE_7_COMPLETION_REPORT.md` for the emulator smoke test result.
