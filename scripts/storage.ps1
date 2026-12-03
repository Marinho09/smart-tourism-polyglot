param(
    [ValidateSet('init', 'smoke')]
    [string]$Mode = 'init'
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot

function Invoke-Compose {
    docker compose @args
    if ($LASTEXITCODE -ne 0) { throw "Docker Compose exited with code $LASTEXITCODE." }
}

function Invoke-Qdrant {
    python database/vector/init.py @args
    if ($LASTEXITCODE -ne 0) { throw "Qdrant script exited with code $LASTEXITCODE." }
}

function Initialize-Storage {
    Invoke-Compose exec -T mongodb mongosh --norc --quiet --host 127.0.0.1 --file /opt/tourism/mongodb/init.js
    Invoke-Qdrant init
}

function Test-MongoStorage($phase, $id) {
    Invoke-Compose exec -T -e "SMOKE_PHASE=$phase" -e "SMOKE_ID=$id" mongodb mongosh --norc --quiet --host 127.0.0.1 --file /opt/tourism/mongodb/smoke.js
}

$oldKey = $env:QDRANT_API_KEY
$oldUrl = $env:QDRANT_URL
Push-Location -LiteralPath $root
try {
    $env:QDRANT_API_KEY = Invoke-Compose exec -T qdrant printenv QDRANT__SERVICE__API_KEY
    $address = Invoke-Compose port qdrant 6333
    $env:QDRANT_URL = "http://$address"
    Initialize-Storage
    if ($Mode -eq 'smoke') {
        $id = [guid]::NewGuid().ToString()
        Write-Host "Storage smoke fixture: $id"
        try {
            Test-MongoStorage write $id
            Invoke-Qdrant write $id
            Initialize-Storage
            Invoke-Compose up -d --wait --wait-timeout 180 --force-recreate mongodb qdrant
            Invoke-Qdrant verify $id
            Test-MongoStorage verify $id
        } finally {
            try {
                Test-MongoStorage cleanup $id
            } finally {
                Invoke-Qdrant cleanup $id
            }
        }
        Write-Host "Storage smoke and persistence checks passed."
    }
} finally {
    Pop-Location
    $env:QDRANT_API_KEY = $oldKey
    $env:QDRANT_URL = $oldUrl
}
