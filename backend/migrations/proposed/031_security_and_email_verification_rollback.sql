-- Rollback for migration 031 (run only after rolling back API code that reads these objects)
DROP FUNCTION IF EXISTS public.rate_limit_hit(TEXT, INTEGER, INTEGER, INTEGER);
DROP FUNCTION IF EXISTS public.purge_expired_security_rows();
DROP TABLE IF EXISTS public.rate_limit_counters;
DROP TABLE IF EXISTS public.email_verification_tokens;
ALTER TABLE public.users DROP COLUMN IF EXISTS email_verified;
ALTER TABLE public.users DROP COLUMN IF EXISTS email_verified_at;
