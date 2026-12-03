param(
    [ValidateSet('load', 'verify', 'api', 'frontend', 'status')]
    [string]$Mode = 'load',
    [ValidateSet('classic', 'editorial')]
    [string]$Edition = 'classic',
    [string]$AsOf = '2026-12-03'
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root '.venv/Scripts/python.exe'
$project = 'smart-tourism-demo'
$apiPort = 18036
$frontendPort = 18536
$settings = @{
    COMPOSE_PROJECT_NAME = 'smart-tourism-demo'
    POSTGRES_DB          = 'smart_tourism_demo'
    POSTGRES_PORT        = '25436'
    MONGO_APP_DATABASE   = 'smart_tourism_demo'
    MONGO_PORT           = '47021'
    QDRANT_HTTP_PORT     = '26341'
    QDRANT_GRPC_PORT     = '26342'
    QDRANT_URL           = 'http://127.0.0.1:26341'
    TOURISM_API_URL      = 'http://127.0.0.1:18036'
    HF_HOME              = (Join-Path $root '.venv/hf-cache')
    OMP_NUM_THREADS      = '4'
    Path                 = "$(Split-Path -Parent $python);$env:Path"
}
if ($Edition -eq 'editorial') {
    $project = 'smart-tourism-editorial'
    $apiPort = 18038
    $frontendPort = 18538
    $settings.COMPOSE_PROJECT_NAME = $project
    $settings.POSTGRES_DB = 'smart_tourism_editorial'
    $settings.POSTGRES_PORT = '25438'
    $settings.MONGO_APP_DATABASE = 'smart_tourism_editorial'
    $settings.MONGO_PORT = '47023'
    $settings.QDRANT_HTTP_PORT = '26343'
    $settings.QDRANT_GRPC_PORT = '26344'
    $settings.QDRANT_URL = 'http://127.0.0.1:26343'
    $settings.TOURISM_API_URL = "http://127.0.0.1:$apiPort"
    $settings.TOURISM_EDITORIAL_DEMO = '1'
}

function Invoke-Checked {
    $executable, $arguments = $args
    & $executable @arguments
    if ($LASTEXITCODE -ne 0) { throw "$executable exited with code $LASTEXITCODE." }
}

if (!(Test-Path -LiteralPath $python)) { throw 'Create .venv and install requirements.txt first.' }
$original = @{}
Push-Location -LiteralPath $root
try {
    foreach ($key in $settings.Keys) {
        $original[$key] = [Environment]::GetEnvironmentVariable($key)
        [Environment]::SetEnvironmentVariable($key, $settings[$key])
    }

    switch ($Mode) {
        'load' {
            # Use explicit -p even if the caller runs this from another Compose project.
            Invoke-Checked docker compose -p $project up -d --wait --wait-timeout 180
            foreach ($migration in @('001_pending_jobs.sql', '002_destination_favorites.sql')) {
                Invoke-Checked docker compose -p $project exec -T postgres sh -c 'psql -X -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -f "$1"' sh "/opt/tourism/migrations/$migration"
            }
            & (Join-Path $PSScriptRoot 'storage.ps1')
            Invoke-Checked $python -m scripts.ingest --profile demo --demo-edition $Edition --as-of $AsOf
        }
        'verify' {
            Invoke-Checked $python -m scripts.ingest --profile demo --demo-edition $Edition --as-of $AsOf --phase verify
        }
        'api' {
            Invoke-Checked $python -m uvicorn backend.app.main:app --host 127.0.0.1 --port $apiPort
        }
        'frontend' {
            Invoke-Checked $python -m streamlit run frontend/app.py --server.address 127.0.0.1 --server.port $frontendPort
        }
        'status' {
            Invoke-Checked docker compose -p $project ps
        }
    }
} finally {
    foreach ($key in $original.Keys) {
        [Environment]::SetEnvironmentVariable($key, $original[$key])
    }
    Pop-Location
}
