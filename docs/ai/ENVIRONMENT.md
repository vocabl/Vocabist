# Environment variable reference (AI and database)

Server-side only. None of these is exposed to a client bundle; the mobile app only has `EXPO_PUBLIC_*` values.

| Variable | Default | Purpose |
|---|---|---|
| `DB_BACKEND` | none (**required**) | `supabase` is the only supported value. Unset, or any other value, fails at startup with an explicit message |
| `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY` | none | the production database; secrets, never committed |
| `VOCABIST_ALLOW_LEGACY_DB` | unset | `1` allows `DB_BACKEND=mongo\|dual` for migration tooling and tests only; never set in a deployment |
| `DUAL_WRITE_ENABLED` | `false` | only meaningful with the legacy dual backend |
| `NVIDIA_API_KEY` | none | the one AI provider credential (chat, embeddings, reranking, TTS); secret |
| `NVIDIA_API_BASE_URL` | `https://integrate.api.nvidia.com/v1` | chat and embeddings base URL (shown to admins without credentials or query) |
| `NVIDIA_RETRIEVAL_BASE_URL` | `https://ai.api.nvidia.com/v1` | reranking base URL |
| `NVIDIA_NVCF_GRPC_URI` | `grpc.nvcf.nvidia.com:443` | Magpie TTS gRPC endpoint |
| `VOCABIST_AI_STATE_DIR` | `backend/ai/state` | model status, usage log, admin overrides, budgets (per instance) |
| `AI_CIRCUIT_BREAKER` | `1` | `0` turns the circuit breaker off |
| `AI_CIRCUIT_THRESHOLD` | `5` | consecutive endpoint failures that open a model's circuit |
| `AI_CIRCUIT_COOLDOWN_S` | `60` | seconds before one probe is let through |
| `AI_TOKEN_BUDGET_<TASK>` | unset | daily token budget for a task (admin API takes precedence) |
| `AI_RATE_LIMIT_SCOPE[_<PROVIDER>]` | `auto` | `provider`: skip a provider after the first 429; `model`: never skip; `auto`: after two |
| `AI_MONITOR_SCHEDULER` | unset | `1` starts the model-health scheduler on this instance; set it on exactly one instance (`MONITORING.md`) |
| `AI_MONITOR_FAILURE_THRESHOLD` | `3` | consecutive transient failures before `UNAVAILABLE` |
| `AI_MONITOR_RECOVER_SUCCESSES` | `2` | consecutive successes before a recovering model is `AVAILABLE` |
| `AI_MONITOR_DEGRADED_MS` | `10000` | a successful probe slower than this is `DEGRADED` |
| `AI_MONITOR_TIMEOUT_S` | `30` | probe timeout cap |
| `MONITOR_DEFAULT_DAILY_TOKENS` | `300000` | daily token budget of the `model_health_check` task (an admin budget overrides it) |
| `AI_MONITOR_RETENTION_DAYS`, `AI_MONITOR_KEEP_PER_MODEL` | `7`, `1000` | history retention |
| `AI_JOB_STORE` | auto | generation job store selection (unchanged) |
| `VOCAB_GEN_*` | see `docs/product/VOCAB_GENERATION_FIX.md` | vocabulary-generation engine limits (unchanged) |
| `ADMIN_EMAILS`, `ADMIN_USER_IDS` | none | admin allowlists |
| `AZURE_SPEECH_KEY`, `AZURE_SPEECH_REGION` | none | speaking assessment (not part of the gateway; unchanged) |

Changing any of these on a deployed service is a deployment action and was not done in Phase 2.
