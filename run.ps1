$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
& uv run --extra speech --extra local-images app.py
exit $LASTEXITCODE
