$ErrorActionPreference = 'Stop'
Set-Location (Split-Path $PSScriptRoot -Parent)
$trugvoxDataPath = if ($env:TRUGVOX_DATA) { $env:TRUGVOX_DATA } else { Join-Path ([Environment]::GetFolderPath('UserProfile')) '.trugvox' }
$trugvoxDestinationsPath = Join-Path $trugvoxDataPath 'google-destinations.json'
if (Test-Path -LiteralPath $trugvoxDestinationsPath) {
    $trugvoxDestinations = Get-Content -LiteralPath $trugvoxDestinationsPath -Raw | ConvertFrom-Json
    if (-not $env:GOOGLE_DRIVE_FOLDER_ID -and $trugvoxDestinations.drive_folder_id -match '^[A-Za-z0-9_-]+$') {
        $env:GOOGLE_DRIVE_FOLDER_ID = $trugvoxDestinations.drive_folder_id
    }
    if (-not $env:GOOGLE_SPREADSHEET_ID -and $trugvoxDestinations.spreadsheet_id -match '^[A-Za-z0-9_-]+$') {
        $env:GOOGLE_SPREADSHEET_ID = $trugvoxDestinations.spreadsheet_id
    }
}
# Use the integrity-checked organizer pack (kept outside Git) for the store directory and taxonomy.
$trugvoxPackSha256 = '39bdaa32c5b3e798798f76adbb3190872c8f3590e75e92f9f9d40fc8e07e8b2b'
$trugvoxPackRoot = Join-Path $trugvoxDataPath 'organizer\rt05-39bdaa32c5b3'
$trugvoxPackZip = Join-Path $trugvoxPackRoot 'R5_Voice_of_Store_Engine.zip'
$trugvoxPackData = Join-Path $trugvoxPackRoot 'pack\R5_Voice_of_Store_Engine\data'
if ((-not $env:TRUGVOX_STORE_MASTER -or -not $env:TRUGVOX_ISSUE_TAXONOMY) -and (Test-Path -LiteralPath $trugvoxPackZip)) {
    if ((Get-FileHash -Algorithm SHA256 -LiteralPath $trugvoxPackZip).Hash.ToLower() -eq $trugvoxPackSha256) {
        if (-not $env:TRUGVOX_STORE_MASTER) { $env:TRUGVOX_STORE_MASTER = Join-Path $trugvoxPackData 'store_master.csv' }
        if (-not $env:TRUGVOX_ISSUE_TAXONOMY) { $env:TRUGVOX_ISSUE_TAXONOMY = Join-Path $trugvoxPackData 'issue_taxonomy.csv' }
    } else {
        Write-Warning 'Organizer pack checksum mismatch; store directory and taxonomy left unset.'
    }
}
$trugvoxCompetition = Join-Path $trugvoxDataPath 'competition\public-baseline'
# Owner-approved offline model (2026-12-18): provisional RT-05 sparse text checkpoint, pinned by SHA-256.
$trugvoxCheckpoint = Join-Path $trugvoxCompetition 'rt05-local-model.json'
if (-not $env:TRUGVOX_LOCAL_CHECKPOINT -and $env:TRUGVOX_ISSUE_TAXONOMY -and (Test-Path -LiteralPath $trugvoxCheckpoint)) {
    $env:TRUGVOX_LOCAL_CHECKPOINT = $trugvoxCheckpoint
    $env:TRUGVOX_LOCAL_CHECKPOINT_SHA256 = '51476979c3c16e6b1f65b4bed41d1926f74a3f49a694350c5f984838107505fe'
}
if (-not $env:TRUGVOX_COMPETITION_DIR -and (Test-Path -LiteralPath (Join-Path $trugvoxCompetition 'score.json'))) {
    $env:TRUGVOX_COMPETITION_DIR = $trugvoxCompetition
}
$trugvoxPort = if ($env:TRUGVOX_PORT -match '^\d+$') { $env:TRUGVOX_PORT } else { '8000' }
& .\.venv\Scripts\python.exe -m uvicorn backend.app:app --host 127.0.0.1 --port $trugvoxPort
