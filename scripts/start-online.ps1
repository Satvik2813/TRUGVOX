$ErrorActionPreference = 'Stop'
# Online mode: Groq transcription and NVIDIA Kimi K3.1 Pro analysis, plus Supabase/Google when configured.
# Secrets are read from a private file outside Git (default ~/.trugvox/online.env, KEY=VALUE lines).
$trugvoxDataPath = if ($env:TRUGVOX_DATA) { $env:TRUGVOX_DATA } else { Join-Path ([Environment]::GetFolderPath('UserProfile')) '.trugvox' }
$secrets = if ($env:TRUGVOX_ONLINE_ENV) { $env:TRUGVOX_ONLINE_ENV } else { Join-Path $trugvoxDataPath 'online.env' }
if (-not (Test-Path -LiteralPath $secrets)) { throw "Online secrets file not found: $secrets" }
foreach ($line in Get-Content -LiteralPath $secrets) {
    if ($line -match '^\s*([A-Z][A-Z0-9_]*)=(.+)$' -and -not [Environment]::GetEnvironmentVariable($Matches[1])) {
        [Environment]::SetEnvironmentVariable($Matches[1], $Matches[2].Trim(), 'Process')
    }
}
$env:TRUGVOX_MODE = 'online'
if ($env:GROQ_API_KEY -and -not $env:TRUGVOX_TRANSCRIPTION_ENABLED) { $env:TRUGVOX_TRANSCRIPTION_ENABLED = '1' }
# Analysis provider: a free OpenRouter model when its key is present, otherwise NVIDIA Kimi.
if ($env:OPENROUTER_API_KEY -and -not $env:TRUGVOX_ONLINE_ANALYSIS) { $env:TRUGVOX_ONLINE_ANALYSIS = 'openrouter' }
if ($env:NVIDIA_API_KEY -and -not $env:TRUGVOX_ONLINE_ANALYSIS) { $env:TRUGVOX_ONLINE_ANALYSIS = 'nvidia' }
# Owner confirmed 2026-12-18: Groq free tier and NVIDIA Build trial keys (no paid usage).
if (-not $env:GROQ_FREE_QUOTA_CONFIRMED) { $env:GROQ_FREE_QUOTA_CONFIRMED = '1' }
if (-not $env:NVIDIA_FREE_QUOTA_CONFIRMED) { $env:NVIDIA_FREE_QUOTA_CONFIRMED = '1' }
& (Join-Path $PSScriptRoot 'start.ps1')
