# Admin 2.0 browser verification

**What was verified:** the admin-web production build (`next build` + `next start`) in Chromium (Playwright 1.66, headless), against a
throwaway local stack: the real API (`DB_BACKEND=supabase`), PostgreSQL 16.4 with every migration the CI e2e job applies plus 045, 046 and 047,
and PostgREST 12.2.3 behind a `/rest/v1` proxy. The stack was first filled by the API e2e script (132 checks passed). No production,
staging or shared system was touched; every account and row existed only in that database.

**Accounts:** the e2e `super_admin`, plus `support`, `content_publisher` and `analyst` accounts and a learner created in the throwaway database.
`ADMIN_IN_APP_ROLES=true`.

**Result: 62 passed, 0 failed.**

**Not verified here**
- A real Google sign-in or Google step-up: it needs the owner's published, verified Google OAuth web client with "Session age claims".
  With a syntactically valid placeholder client id, Google's library loaded under the CSP, rendered its button, COOP was
  `same-origin-allow-popups`, and there were no CSP violations (Google itself answered "origin not allowed for this client id", as expected).
  The token handling is covered by backend and UI tests with signed test tokens.
- Physical Android or iOS devices: none was used. The Expo admin is covered by unit and static tests only.
- Safari and Firefox.

## Checks

| Result | Check |
|---|---|
| PASS | super_admin signs in with a password |
| PASS | super_admin sees every navigation item |
| PASS | desktop /: renders without error state or console/CSP errors |
| PASS | desktop /analytics: renders without error state or console/CSP errors |
| PASS | desktop /users: renders without error state or console/CSP errors |
| PASS | desktop /support: renders without error state or console/CSP errors |
| PASS | desktop /subscriptions: renders without error state or console/CSP errors |
| PASS | desktop /vocabulary: renders without error state or console/CSP errors |
| PASS | desktop /content/words: renders without error state or console/CSP errors |
| PASS | desktop /comparisons: renders without error state or console/CSP errors |
| PASS | desktop /situations: renders without error state or console/CSP errors |
| PASS | desktop /content/listening: renders without error state or console/CSP errors |
| PASS | desktop /content/drills: renders without error state or console/CSP errors |
| PASS | desktop /exams: renders without error state or console/CSP errors |
| PASS | desktop /jobs: renders without error state or console/CSP errors |
| PASS | desktop /games: renders without error state or console/CSP errors |
| PASS | desktop /announcements: renders without error state or console/CSP errors |
| PASS | desktop /ai: renders without error state or console/CSP errors |
| PASS | desktop /flags: renders without error state or console/CSP errors |
| PASS | desktop /health: renders without error state or console/CSP errors |
| PASS | desktop /settings: renders without error state or console/CSP errors |
| PASS | desktop /audit: renders without error state or console/CSP errors |
| PASS | desktop /admins: renders without error state or console/CSP errors |
| PASS | user search finds the learner |
| PASS | user detail opens with support actions |
| PASS | user detail shows no secret or Raman content |
| PASS | role change succeeds only after step-up, and the row shows the new role |
| PASS | the role change appears in the role history |
| PASS | the next role change asks for step-up again (grants ended) |
| PASS | exam approval is saved and shown in the item history |
| PASS | a learner flag changes with a reason |
| PASS | audit log lists the role change, exam decision and flag change |
| PASS | Raman tab shows counts only |
| PASS | mobile /: no horizontal page overflow, no errors |
| PASS | mobile /users: no horizontal page overflow, no errors |
| PASS | mobile /exams: no horizontal page overflow, no errors |
| PASS | mobile /admins: no horizontal page overflow, no errors |
| PASS | mobile /support: no horizontal page overflow, no errors |
| PASS | mobile /flags: no horizontal page overflow, no errors |
| PASS | mobile /exams: the row action "Review" is on screen without scrolling sideways |
| PASS | mobile /admins: the row action "Change roles" is on screen without scrolling sideways |
| PASS | mobile navigation opens |
| PASS | support: permitted navigation shown |
| PASS | support: other navigation hidden |
| PASS | support: direct PUT flags/learner_announcements refused by the backend |
| PASS | support: direct POST entitlements/grant refused by the backend |
| PASS | support: opening /flags directly shows the not-available state |
| PASS | support: no console, CSP or server errors |
| PASS | content_publisher: permitted navigation shown |
| PASS | content_publisher: other navigation hidden |
| PASS | content_publisher: direct GET users refused by the backend |
| PASS | content_publisher: direct PUT admins/user_e2eadmin0002/roles refused by the backend |
| PASS | content_publisher: exam review page loads |
| PASS | content_publisher: no console, CSP or server errors |
| PASS | analyst: permitted navigation shown |
| PASS | analyst: other navigation hidden |
| PASS | analyst: direct POST exams/review/items/0000000000000000000000ab/decision refused by the backend |
| PASS | analyst: direct GET admins refused by the backend |
| PASS | analyst: no console, CSP or server errors |
| PASS | a learner signing in to the console is sent to /unauthorized |
| PASS | a learner gets no admin session cookie |
| PASS | signed out: a protected page redirects to /login |

## Screenshots

| Screen | |
|---|---|
| Overview (super_admin, 1440 px) | ![Overview (super_admin, 1440 px)](screenshots/desktop-overview.jpg) |
| User search | ![User search](screenshots/desktop-users.jpg) |
| User detail: support actions, masked email, no secrets | ![User detail: support actions, masked email, no secrets](screenshots/flow-user-detail.jpg) |
| Support centre | ![Support centre](screenshots/desktop-support.jpg) |
| Subscriptions and entitlements | ![Subscriptions and entitlements](screenshots/desktop-subscriptions.jpg) |
| Exam review list (persisted status) | ![Exam review list (persisted status)](screenshots/desktop-exams.jpg) |
| Exam item: server-side source, licence and blockers | ![Exam item: server-side source, licence and blockers](screenshots/flow-exam-review-panel.jpg) |
| Approval saved, history shown | ![Approval saved, history shown](screenshots/flow-exam-approved.jpg) |
| Generation jobs | ![Generation jobs](screenshots/desktop-jobs.jpg) |
| AI control centre | ![AI control centre](screenshots/desktop-ai.jpg) |
| Raman: counts only | ![Raman: counts only](screenshots/desktop-ai-raman.jpg) |
| Feature flags | ![Feature flags](screenshots/desktop-flags.jpg) |
| Announcements | ![Announcements](screenshots/desktop-announcements.jpg) |
| Games (0 XP policy) | ![Games (0 XP policy)](screenshots/desktop-games.jpg) |
| Unified audit log after the flows | ![Unified audit log after the flows](screenshots/desktop-audit.jpg) |
| In-app role change with reason | ![In-app role change with reason](screenshots/flow-roles-dialog.jpg) |
| Step-up over the role dialog (the stacking bug fixed in this PR) | ![Step-up over the role dialog (the stacking bug fixed in this PR)](screenshots/flow-stepup-dialog.jpg) |
| Role applied; history with actor and reason | ![Role applied; history with actor and reason](screenshots/flow-roles-after.jpg) |
| support: navigation | ![support: navigation](screenshots/role-support-overview.jpg) |
| support opening /flags directly | ![support opening /flags directly](screenshots/role-support-flags-direct.jpg) |
| analyst: navigation | ![analyst: navigation](screenshots/role-analyst-overview.jpg) |
| content_publisher: navigation | ![content_publisher: navigation](screenshots/role-content_publisher-overview.jpg) |
| A learner is refused | ![A learner is refused](screenshots/learner-unauthorized.jpg) |
| Login (no Google client configured) | ![Login (no Google client configured)](screenshots/login-page.jpg) |
| Login with ADMIN_WEB_GOOGLE_CLIENT_ID set: Google's real button under the CSP | ![Login with ADMIN_WEB_GOOGLE_CLIENT_ID set: Google's real button under the CSP](screenshots/login-google.jpg) |
| Overview, 390 px | ![Overview, 390 px](screenshots/mobile-overview.jpg) |
| Exam review, 390 px | ![Exam review, 390 px](screenshots/mobile-exams.jpg) |
| Roles, 390 px | ![Roles, 390 px](screenshots/mobile-admins.jpg) |
| Mobile navigation | ![Mobile navigation](screenshots/mobile-nav-open.jpg) |
| Users, 390 px | ![Users, 390 px](screenshots/mobile-users.jpg) |
