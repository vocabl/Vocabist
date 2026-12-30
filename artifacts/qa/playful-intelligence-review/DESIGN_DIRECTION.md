# Vocabist — Playful Intelligence Design Direction

**Branch:** `feat/playful-intelligence` (stacked cleanly on `feat/playful-precision-redesign`, PR #42)  
**Target Aesthetic:** **Playful Intelligence** — vocabulary-first, colour-blocked, tactile, optimistic, and distraction-free.

---

## 1. Design Exploration & Concept Selection (Section 14)

Before editing production screens, three genuinely distinct visual directions were rendered at Android phone dimensions (`360x800`) across Home, Word Detail, and Practice (`concepts/concept-comparison-sheet.png`):

| Concept | Core Metaphor | Primary Palette | Why Selected / Rejected |
| :--- | :--- | :--- | :--- |
| **Concept A — Lexicon Studio (Selected)** | Museum-grade typography inside tactile Lagoon & Coral colour blocks | Warm Chalk (`#FAF8F4`), Lagoon Teal (`#0E6B6E`), Coral-Tangerine (`#FF6B35` / `#C4410A`), Honey Gold (`#F4B942`), Mint Word Stage (`#E3F1EF`) | Strongest contrast & personality; eliminates generic white card chrome while preserving readability, touch targets, and dark-mode balance. |
| **Concept B — Kinetic Ink** | High-energy neo-brutalist studio cards with crisp 2px ink borders | Parchment (`#F9F7F2`), Ink Black (`#141517`), Cobalt/Lime accents | Energetic, but thick ink strokes compete with long academic definitions and phonetic transcription. |
| **Concept C — Botanical Ink** | Ultra-quiet minimalist linen notebook | Linen (`#F7F5EE`), Deep Olive/Sage, Warm Umber | Calm and editorial, but too understated for daily retention and playful consumer momentum. |

---

## 2. Visual Identity & Token Architecture (`frontend/src/theme.ts`)

### Light Theme (`colors`)
- **Canvas:** Warm Chalk `#FAF8F4` (`surface`), Crisp Elevation `#FFFFFF` (`surfaceSecondary`), Warm Sand Tonal Block `#F2EFE8` (`surfaceTertiary`)
- **Primary Brand:** Deep Lagoon Teal `#0E6B6E` (`brand`, interactive pills & tabs), Deep Teal Lip `#094E50` (`brandPrimary`)
- **Energetic Accent:** Coral-Tangerine `#C4410A` (`accent`, `4.96:1` WCAG AA on Warm Chalk; `#FF6B35` on dark Teal Hero CTA)
- **Ink:** Deep Slate Ink `#121923` (`onSurface`), Soft Slate Muted `#4D596B` (`muted`, `6.6:1` on Warm Chalk)
- **Semantic CEFR:** Teal (`A1`/`A2`), Indigo (`B1`/`B2`), Coral (`C1`/`C2`)

### Dark Theme (`darkColors`)
- **Intentional Nocturnal Canvas:** Deep Teal-Navy `#0C141D` (`b > g > r`, zero violet hues `255°–320°`, never flat pure black `#000000`)
- **Elevated Dark Stage:** `#121D29` (`surfaceSecondary`), Warm Nocturnal Sand `#182635` (`surfaceTertiary`)
- **Luminous Aqua Brand:** `#4FD1C5` (`brand`) with `#092224` ink (`onBrand`)
- **Energetic Accent:** `#FF8147` (`accent`)

### Colour-Blocked Stage System (`stageTones`)
Used to organize focus hierarchies **without surrounding every widget in bordered white rectangles**:
- **Daily Hero Stage (`heroBg`):** Deep Lagoon Teal `#0E6B6E` (Light) / `#103438` (Dark) paired with Honey Gold arc `#F4B942` (`heroProgress`) and Coral-Tangerine tactile CTA (`heroCtaBg`).
- **Word Discovery Stage (`wordBg`):** Mint-washed Stage `#E3F1EF` (Light) / Deep Seafoam Slate `#132A2F` (Dark) framing the word, IPA, mastery progress, and Coral target highlights (`highlightBg` / `highlightInk`).
- **Arcade Stage (`arcadeBg`):** Vibrant Terracotta `#D94D16` (Light) / Roasted Umber `#4A2112` (Dark).

---

## 3. Anti-Card Composition & Interaction System

- **Open Composition:** Secondary action groups (`HomeActionBento`, `Profile`, `Practice` activity lists, `Review`, `Progress`) use `ListRow variant="open"` hairline separators and borderless warm sand tonal blocks (`surfaceTertiary`) rather than uniform bordered white boxes.
- **Home Screen Reimagined:**
  - **Daily Hero Stage (`DailyGoalCard`):** Prominent colour-blocked hero with Honey Gold progress ring, Coral tactile CTA, and integrated high-contrast `DayMetrics` tray.
  - **Word Spotlight (`WordSpotlight`):** Real word spotlight sourced from `/discover/overview` suggestions or `/mission.continue_word` (never invented client-side).
  - **First-Session Experience (`FirstSessionGuide`):** Explains Vocabist's Learn → Smart Review → Recall workflow cleanly for new learners with zero fake progress.
- **Word Detail as Learning Object (`app/word/[id].tsx`):**
  - Full-bleed Mint-washed Word Stage hero.
  - Interactive **Test recall** self-check toggle (open by default for accessibility & E2E verification, hides meaning on tap to practise active recall).
  - Coral highlighted example sentences (`ExampleList`) and tonal synonym/antonym chips (`RelatedWordList`).
- **Motion & Tactile Feedback (`src/components/Motion.tsx`, `src/utils/feedback.ts`):**
  - Spring compression (`TactilePress`) and staggered entrances (`RevealBlock`, `AnswerFeedback`) powered by `react-native-reanimated`, automatically disabled when OS `useReducedMotion()` is enabled.
  - Non-blocking native haptic feedback via `expo-haptics` on option selection, answer validation (`successHaptic` / `warnHaptic`), and tab navigation.
- **Navigation Signature (`app/(tabs)/_layout.tsx`):**
  - Coral top indicator bar paired with Seafoam capsule pill around the active icon and crisp 5-tab architecture (`Home`, `Discover`, `Practice`, `Saved`, `Profile`).

---

## 4. Safeguards Preserved

- **FSRS-6 Authority:** Scheduling, mastery, and slipping status remain strictly server-driven.
- **XP Rules:** `+10` correct / `+2` incorrect and idempotency protections untouched.
- **Feature Constraints:** TTS remains disabled; Games/Offline/Social XP rules preserved; Wordmark PNG untouched; zero backend/database schema modifications.
