param(
    [switch]$Voice,
    [switch]$Video,
    [ValidateSet("auto", "cpu", "cuda")]
    [string]$VideoDevice = "auto"
)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    throw "Please install uv first: https://docs.astral.sh/uv/"
}
function Invoke-Uv {
    & uv @args
    if ($LASTEXITCODE -ne 0) { throw "uv failed with exit code $LASTEXITCODE" }
}
Invoke-Uv sync --extra speech --extra local-images
if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Host "Created .env. Fill in GEMINI_API_KEY."
}
$modelArgs = @()
if ($Voice) { $modelArgs += "--voice" }
if ($Video) { $modelArgs += "--video" }
if ($modelArgs.Count -gt 0) {
    Invoke-Uv run --extra speech --extra local-images python scripts/setup_models.py @modelArgs --video-device $VideoDevice
}
Write-Host "Setup completed. Fill in .env, then run .\run.ps1"
