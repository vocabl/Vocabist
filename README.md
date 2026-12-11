# Vocabist

A global English vocabulary learning app for iOS and Android.

Core learning loop: **Discover → Understand → Recall → Use → Review → Master**.

## Stack
- **Mobile:** Expo SDK 57 (React Native 0.86, new architecture) + TypeScript, expo-router,
  @tanstack/react-query. Builds via EAS (`frontend/eas.json`).
- **Backend:** FastAPI (`backend/server.py`), deployed to Google Cloud Run (asia-south1).
- **Database:** Supabase PostgreSQL + pgvector (`DB_BACKEND=supabase`).
- **AI:** NVIDIA-hosted models behind one AI Gateway (`backend/ai/`): Nemotron 3.5 chat
  and vision, Inkling 2 Mini, Nemotron Embed v2 (2048-d), Riva Translate, Magpie TTS, with
  per-task routing, fallbacks, a circuit breaker, token budgets and usage accounting.
  See `docs/ai/ARCHITECTURE.md` and `backend/ai/MODEL_INVENTORY.md`.
- **Auth:** email/password (bcrypt) and optional native Google sign-in (ID token
  verified by the API), with opaque Bearer session tokens.

## Environment
### Mobile (EAS environment variables; all public)
- `EXPO_PUBLIC_BACKEND_URL`: API base URL (routes are under `/api`)
- optional `EXPO_PUBLIC_GOOGLE_IOS_CLIENT_ID`, `EXPO_PUBLIC_GOOGLE_ANDROID_CLIENT_ID`,
  `EXPO_PUBLIC_GOOGLE_WEB_CLIENT_ID`

### Backend (`backend/.env` locally, Secret Manager in production; never commit)
- `DB_BACKEND=supabase` (**required**; there is no default and the app will not start without it),
  `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`
- `NVIDIA_API_KEY`
- optional: `GOOGLE_OAUTH_CLIENT_IDS`, `ADMIN_EMAILS`, `CORS_ORIGINS`, `PUBLIC_API_URL`,
  `TTS_VOICE`, `REQUEST_TIMEOUT_S`, `LONG_REQUEST_TIMEOUT_S`, `VOCABIST_AI_STATE_DIR`

## Key API routes (all under `/api`)
- Auth: `POST /auth/register`, `POST /auth/login`, `POST /auth/google`, `GET /auth/providers`, `GET /auth/me`, `POST /auth/logout`
- Vocabulary: `GET /words`, `GET /words/{id}`, `GET /words/{id}/audio`, `GET /words/{id}/example-audio`, `POST|DELETE /words/{id}/save`
- Learning: `GET /mission`, `POST /practice/start|answer|complete`, `GET /review/slipping`, `POST /words/{id}/sentence-feedback`
- AI: `POST /words/{id}/ai-coach`, `POST /translate`, `POST /visual-capture/extract`, `GET /search/hybrid`
- Progress: `GET /progress`. Health: `GET /healthz`, `GET /readyz` (outside `/api`)

## Docs
- `docs/ai/`: AI provider architecture, model registry, task routing, usage and limits, admin guide,
  environment variables, operations (retiring a model, onboarding, rollback), embedding strategy
- `docs/product/AI_MODEL_AUDIT_PHASE1.md` and `docs/product/AI_PROVIDER_MODERNIZATION_PHASE2.md`
- `docs/DEPLOYMENT.md`: Cloud Run deployment and the remaining billing requirement
- `docs/MOBILE_RELEASE.md`: EAS build profiles, APK/AAB/TestFlight, permissions
- `docs/STORE_AND_PRIVACY.md`: store listing drafts, privacy disclosures, security review

## Develop
```
cd backend  && pip install -r requirements-dev.txt && uvicorn server:app --port 8001
cd frontend && npm install && npx expo start      # use a development build on a phone
cd backend  && python -m pytest tests/test_ai_platform.py tests/test_ai_reliability.py tests/test_gateway_nvidia.py tests/test_admin_ai_platform_integration.py tests/test_visual_capture_offline.py tests/test_embedding_calibration_v2.py tests/test_embedding_v2_integration.py
```
