# Start the POC in the local Cloudflare Workers runtime (workerd via wrangler dev).
# Secrets are read from ../backend/.env by wrangler (--env-file); nothing is copied.
param([string]$Log = "$env:TEMP\poc_dev.log")
$env:Path = "C:\Users\Sunil\.venvs\cfpoc-tools\Scripts;$env:Path"
Set-Location $PSScriptRoot
"start $(Get-Date -Format o)" | Set-Content $Log -Encoding utf8
uv run pywrangler dev --env-file ../backend/.env --var POC_DIAGNOSTICS:1 --ip 127.0.0.1 --port 8787 --log-level info *>&1 |
  ForEach-Object { "$(Get-Date -Format HH:mm:ss) $_" } | Add-Content $Log -Encoding utf8
"exit rc=$LASTEXITCODE $(Get-Date -Format o)" | Add-Content $Log -Encoding utf8
