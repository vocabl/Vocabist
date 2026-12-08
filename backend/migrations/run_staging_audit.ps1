<#
.SYNOPSIS
    Runs the READ-ONLY Vocabist database audit (staging_audit.sql) and classifies migrations.

.DESCRIPTION
    Windows PowerShell 5.1 or PowerShell 7. Needs psql (PostgreSQL client 15 or newer) and,
    for the classification step, Python 3.10+.

    Connection settings come from environment variables only; nothing is passed on the
    command line, so no password appears in the process list or in shell history:

        VOCABIST_AUDIT_HOST      e.g. aws-0-ap-southeast-1.pooler.supabase.com  (session pooler)
        VOCABIST_AUDIT_PORT      default 5432
        VOCABIST_AUDIT_USER      e.g. postgres.<project-ref>
        VOCABIST_AUDIT_DB        default postgres
        VOCABIST_AUDIT_PASSWORD  optional; if unset you are prompted (input hidden)

    The password is handed to psql through PGPASSWORD for this process only and removed
    afterwards. The session is opened with default_transaction_read_only=on, and the script
    itself runs in BEGIN READ ONLY ... ROLLBACK, so the database cannot be changed.

    Output goes to a file OUTSIDE the repository (default: your home folder), so it cannot
    be committed by accident. It contains counts, names, types and digests only.

.EXAMPLE
    $env:VOCABIST_AUDIT_HOST = 'aws-0-ap-southeast-1.pooler.supabase.com'
    $env:VOCABIST_AUDIT_USER = 'postgres.abcdefghijklmnop'
    .\backend\migrations\run_staging_audit.ps1
#>
[CmdletBinding()]
param(
    # Where to write the audit output. Must be outside the repository.
    [string]$OutFile = '',
    # libpq sslmode. Supabase requires TLS; 'disable' is only for a local test database.
    [ValidateSet('require', 'verify-ca', 'verify-full', 'prefer', 'disable')]
    [string]$SslMode = 'require',
    # Skip the classification step (python tools/classify_migrations.py).
    [switch]$NoClassify
)

Set-StrictMode -Version 3
$ErrorActionPreference = 'Stop'

function Get-FullPath([string]$Path) {
    return [System.IO.Path]::GetFullPath($Path)
}

$scriptDir = $PSScriptRoot
$repoRoot = Get-FullPath ([System.IO.Path]::Combine($scriptDir, '..', '..'))
$auditSql = Get-FullPath ([System.IO.Path]::Combine($scriptDir, 'staging_audit.sql'))
$classifier = Get-FullPath ([System.IO.Path]::Combine($repoRoot, 'backend', 'tools', 'classify_migrations.py'))

if (-not (Test-Path -LiteralPath $auditSql)) { throw "staging_audit.sql not found next to this script ($auditSql)" }

# ---- settings from the environment (never from arguments)
$dbHost = $env:VOCABIST_AUDIT_HOST
$dbUser = $env:VOCABIST_AUDIT_USER
if ([string]::IsNullOrWhiteSpace($dbHost)) { throw 'Set $env:VOCABIST_AUDIT_HOST first (Supabase Dashboard -> Connect -> Session pooler -> host).' }
if ([string]::IsNullOrWhiteSpace($dbUser)) { throw 'Set $env:VOCABIST_AUDIT_USER first (e.g. postgres.<project-ref> for the session pooler).' }
$dbPort = if ([string]::IsNullOrWhiteSpace($env:VOCABIST_AUDIT_PORT)) { '5432' } else { $env:VOCABIST_AUDIT_PORT }
$dbName = if ([string]::IsNullOrWhiteSpace($env:VOCABIST_AUDIT_DB)) { 'postgres' } else { $env:VOCABIST_AUDIT_DB }
if ($dbPort -notmatch '^\d{2,5}$') { throw "VOCABIST_AUDIT_PORT must be a port number" }

# ---- output location: outside the repository
if ([string]::IsNullOrWhiteSpace($OutFile)) {
    $homeDir = [Environment]::GetFolderPath('UserProfile')
    if ([string]::IsNullOrWhiteSpace($homeDir)) { $homeDir = $HOME }
    $OutFile = [System.IO.Path]::Combine($homeDir, ('vocabist-audit-{0}.txt' -f (Get-Date -Format 'yyyyMMdd-HHmmss')))
}
$OutFile = Get-FullPath $OutFile
$sep = [System.IO.Path]::DirectorySeparatorChar
$cmp = if ($sep -eq '\') { [System.StringComparison]::OrdinalIgnoreCase } else { [System.StringComparison]::Ordinal }
if ($OutFile.StartsWith($repoRoot.TrimEnd($sep) + $sep, $cmp)) {
    throw "Refusing to write the audit inside the repository ($repoRoot). Choose a path outside it."
}

$psql = Get-Command psql -ErrorAction SilentlyContinue
if ($null -eq $psql) {
    throw 'psql not found. Install the PostgreSQL client (15 or newer) and add its bin folder to PATH, e.g. C:\Program Files\PostgreSQL\17\bin'
}

# ---- password: environment variable or hidden prompt
$plainPassword = $env:VOCABIST_AUDIT_PASSWORD
if ([string]::IsNullOrEmpty($plainPassword)) {
    $secure = Read-Host -AsSecureString -Prompt "Database password for $dbUser (input hidden)"
    $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
    try { $plainPassword = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr) }
    finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr) }
}

# ---- libpq settings for the child process only; restored afterwards
$names = 'PGHOST', 'PGPORT', 'PGUSER', 'PGDATABASE', 'PGPASSWORD', 'PGSSLMODE', 'PGOPTIONS', 'PGAPPNAME', 'PGCLIENTENCODING', 'PGCONNECT_TIMEOUT'
$saved = @{}
foreach ($n in $names) { $saved[$n] = [Environment]::GetEnvironmentVariable($n, 'Process') }
try {
    $env:PGHOST = $dbHost
    $env:PGPORT = $dbPort
    $env:PGUSER = $dbUser
    $env:PGDATABASE = $dbName
    $env:PGPASSWORD = $plainPassword
    $env:PGSSLMODE = $SslMode
    $env:PGOPTIONS = '-c default_transaction_read_only=on -c statement_timeout=120000'
    $env:PGAPPNAME = 'vocabist-readonly-audit'
    $env:PGCLIENTENCODING = 'UTF8'
    $env:PGCONNECT_TIMEOUT = '15'

    Write-Host "Read-only audit of database '$dbName' on $dbHost`:$dbPort as $dbUser (sslmode=$SslMode)"
    & $psql.Source -X -q -v ON_ERROR_STOP=1 -f $auditSql -o $OutFile
    $code = $LASTEXITCODE
}
finally {
    $plainPassword = $null
    foreach ($n in $names) { [Environment]::SetEnvironmentVariable($n, $saved[$n], 'Process') }
}
if ($code -ne 0) { throw "psql exited with code $code; see the message above. Nothing was changed (read-only)." }

$hash = (Get-FileHash -Algorithm SHA256 -LiteralPath $OutFile).Hash.ToLowerInvariant()
Write-Host "Audit written to $OutFile (sha256 $hash)"

if (-not $NoClassify) {
    $python = $null
    foreach ($candidate in @('py', 'python3', 'python')) {
        $found = Get-Command $candidate -ErrorAction SilentlyContinue
        if ($null -ne $found) { $python = $found; break }
    }
    if ($null -eq $python) {
        Write-Warning "Python not found; classify later with: python backend/tools/classify_migrations.py `"$OutFile`""
    }
    else {
        $pyArgs = @()
        if ($python.Name -like 'py*' -and $python.Name -notlike 'python*') { $pyArgs += '-3' }
        $pyArgs += @($classifier, $OutFile)
        & $python.Source @pyArgs
        if ($LASTEXITCODE -ne 0) { throw "classify_migrations.py exited with code $LASTEXITCODE" }
    }
}
