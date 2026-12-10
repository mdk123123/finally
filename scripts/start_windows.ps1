# Start FinAlly in Docker (idempotent). Params: -Build, -NoOpen
param([switch]$Build, [switch]$NoOpen)
Set-Location (Join-Path $PSScriptRoot '..')
$Image = 'finally'; $Name = 'finally'; $Volume = 'finally-data'; $Url = 'http://localhost:8000'
function Fail($msg) { [Console]::Error.WriteLine($msg); exit 1 }
if (-not (Test-Path .env)) {
    if (Test-Path .env.example) { Copy-Item .env.example .env; Write-Host 'Created .env from .env.example' }
    else { New-Item -ItemType File .env | Out-Null }
}
$null = & docker image inspect $Image 2>&1
$haveImage = ($LASTEXITCODE -eq 0)
if ($Build -or -not $haveImage) {
    & docker build -t $Image .
    if ($LASTEXITCODE -ne 0) { Fail 'docker build failed' }
}
$null = & docker rm -f $Name 2>&1
$null = & docker run -d --name $Name -v "${Volume}:/app/db" -p 8000:8000 --env-file .env $Image 2>&1
if ($LASTEXITCODE -ne 0) { Fail 'docker run failed' }
Write-Host "Waiting for $Url/api/health " -NoNewline
for ($i = 0; $i -lt 60; $i++) {
    try {
        $r = Invoke-WebRequest -Uri "$Url/api/health" -UseBasicParsing -TimeoutSec 2
        if ($r.StatusCode -eq 200) {
            Write-Host ''
            Write-Host "FinAlly is running at $Url"
            if (-not $NoOpen) { Start-Process $Url }
            exit 0
        }
    } catch { }
    Write-Host '.' -NoNewline
    Start-Sleep -Seconds 1
}
Write-Host ''
& docker logs --tail 50 $Name
Fail 'Timed out waiting for health check.'
