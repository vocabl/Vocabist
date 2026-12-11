<#
Deploy the Vocabist API to Google Cloud Run (asia-south1, Mumbai).

Prerequisites (one time, see docs/DEPLOYMENT.md):
  - gcloud CLI authenticated (gcloud auth login)
  - a project with an OPEN billing account linked
  - backend/.env present locally (only used to seed Secret Manager; never uploaded)

Usage:
  powershell -ExecutionPolicy Bypass -File deploy\cloud-run\deploy.ps1 -Project <project-id>
  ... -SkipSecrets      # reuse secrets already in Secret Manager

Scaling: the AI platform keeps budgets, the circuit breaker, usage, saved routing overrides and the model-health monitor
per instance (docs/ai/ARCHITECTURE.md, "Deployment scope"), so the supported maximum is ONE instance and the default here is
-MinInstances 0 -MaxInstances 1. -MinInstances 1 is required for the background model-health scheduler. More than one
instance needs -AcceptPerInstanceState, which states that you accept inexact budgets, diverging overrides and per-instance
usage numbers; the scheduler then refuses to start.
#>
param(
  [Parameter(Mandatory = $true)][string]$Project,
  [string]$Region = "asia-south1",
  [string]$Service = "vocabist-api",
  [switch]$SkipSecrets,
  [ValidateRange(0, 1)][int]$MinInstances = 0,
  [ValidateRange(1, 20)][int]$MaxInstances = 1,
  [switch]$AcceptPerInstanceState
)
$ErrorActionPreference = "Stop"
$Repo = Resolve-Path (Join-Path $PSScriptRoot "..\..")
$Backend = Join-Path $Repo "backend"
if ($MaxInstances -gt 1 -and -not $AcceptPerInstanceState) {
  throw "MaxInstances $MaxInstances: AI budgets, circuit breaker, usage and routing overrides are per instance. Use 1, or pass -AcceptPerInstanceState."
}
if ($MinInstances -gt $MaxInstances) { throw "MinInstances cannot exceed MaxInstances" }
$G = "gcloud.cmd"
$SA = "$Service-runtime@$Project.iam.gserviceaccount.com"

function Run([string[]]$a) {
  & $G @a --quiet
  if ($LASTEXITCODE -ne 0) { throw "gcloud $($a -join ' ') failed ($LASTEXITCODE)" }
}

Write-Host "== Enabling APIs"
Run @("services", "enable", "run.googleapis.com", "cloudbuild.googleapis.com", "artifactregistry.googleapis.com",
      "secretmanager.googleapis.com", "--project", $Project)

Write-Host "== Runtime service account (least privilege: secret access only)"
& $G iam service-accounts describe $SA --project $Project --quiet *> $null
if ($LASTEXITCODE -ne 0) {
  Run @("iam", "service-accounts", "create", "$Service-runtime", "--project", $Project,
        "--display-name", "Vocabist API runtime")
}

# Secrets: values come from backend/.env and are piped to Secret Manager via stdin
# (never echoed, never written to disk, never passed on the command line).
$Secrets = @("NVIDIA_API_KEY", "SUPABASE_URL", "SUPABASE_SERVICE_ROLE_KEY")
if (-not $SkipSecrets) {
  $envFile = Join-Path $Backend ".env"
  if (-not (Test-Path $envFile)) { throw "backend/.env not found; create it or use -SkipSecrets" }
  $vals = @{}
  Get-Content $envFile | ForEach-Object {
    if ($_ -match '^\s*([A-Z_][A-Z0-9_]*)\s*=\s*(.*)\s*$') { $vals[$Matches[1]] = $Matches[2].Trim('"').Trim("'") }
  }
  foreach ($name in $Secrets + @("GOOGLE_OAUTH_CLIENT_IDS", "ADMIN_EMAILS")) {
    if (-not $vals.ContainsKey($name) -or -not $vals[$name]) {
      if ($Secrets -contains $name) { throw "$name missing in backend/.env" } else { continue }
    }
    & $G secrets describe $name --project $Project --quiet *> $null
    if ($LASTEXITCODE -ne 0) { Run @("secrets", "create", $name, "--replication-policy", "automatic", "--project", $Project) }
    $vals[$name] | & $G secrets versions add $name --data-file=- --project $Project --quiet | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "could not add a version for secret $name" }
    Run @("secrets", "add-iam-policy-binding", $name, "--project", $Project,
          "--member", "serviceAccount:$SA", "--role", "roles/secretmanager.secretAccessor")
    if ($Secrets -notcontains $name) { $Secrets += $name }
  }
}
$secretArg = ($Secrets | ForEach-Object { "$_=$($_):latest" }) -join ","

Write-Host "== Building from source and deploying $Service to $Region"
Run @("run", "deploy", $Service, "--project", $Project, "--region", $Region,
      "--source", $Backend,
      "--service-account", $SA,
      "--allow-unauthenticated",            # the API does its own auth (Bearer sessions)
      "--port", "8080",
      "--cpu", "1", "--memory", "1Gi",
      "--concurrency", "40",
      "--min-instances", "$MinInstances", "--max-instances", "$MaxInstances",
      "--timeout", "300",
      "--cpu-boost",
      "--set-env-vars", "DB_BACKEND=supabase,CORS_ORIGINS=*,LOG_LEVEL=INFO,REQUEST_TIMEOUT_S=60,LONG_REQUEST_TIMEOUT_S=150,VOCABIST_MIN_INSTANCES=$MinInstances,VOCABIST_MAX_INSTANCES=$MaxInstances",
      "--set-secrets", $secretArg)

$url = (& $G run services describe $Service --project $Project --region $Region --format "value(status.url)" --quiet).Trim()
Write-Host "== Service URL: $url"
Run @("run", "services", "update", $Service, "--project", $Project, "--region", $Region,
      "--update-env-vars", "PUBLIC_API_URL=$url")

Write-Host "== Health checks"
foreach ($path in "/healthz", "/readyz", "/api/") {
  $ok = $false
  for ($i = 0; $i -lt 10 -and -not $ok; $i++) {
    try {
      $r = Invoke-WebRequest "$url$path" -UseBasicParsing -TimeoutSec 30
      Write-Host "$path -> $($r.StatusCode) $($r.Content)"; $ok = $true
    } catch { Start-Sleep 6 }
  }
  if (-not $ok) { throw "health check failed: $path" }
}
Write-Host "Deployed. Set EXPO_PUBLIC_BACKEND_URL=$url for the mobile builds (eas.json / EAS env)."
