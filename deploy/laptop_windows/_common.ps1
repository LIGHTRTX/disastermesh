# Shared helpers for the DisasterMesh laptop scripts (dot-sourced). ASCII only: PowerShell 5.1 safe.
$ErrorActionPreference = "Stop"
$Here = $PSScriptRoot
$VenvPy = Join-Path $Here ".venv\Scripts\python.exe"
$env:PYTHONPATH = Join-Path $Here "src"
$env:PYTHONUTF8 = "1"
function Fail([string]$msg) { Write-Host "FAILED: $msg" -ForegroundColor Red; exit 1 }
function Info([string]$msg) { Write-Host "[dmesh] $msg" }
function Need-Venv { if (-not (Test-Path -LiteralPath $VenvPy)) { Fail "virtual environment missing - run .\install.ps1 first" } }
# PowerShell 5.1 turns any stderr output of a native program into a terminating error when
# ErrorActionPreference is Stop (pip prints warnings to stderr). Native calls therefore run
# with Continue and are judged by their exit code only.
function Invoke-Native([string]$exe, [string[]]$argv, [string]$what) {
    $old = $ErrorActionPreference; $ErrorActionPreference = "Continue"
    try { & $exe @argv 2>&1 | ForEach-Object { "$_" } | Write-Host; $code = $LASTEXITCODE }
    finally { $ErrorActionPreference = $old }
    if ($code -ne 0) { Fail "$what (exit code $code)" }
}
function Test-Native([string]$exe, [string[]]$argv) {
    $old = $ErrorActionPreference; $ErrorActionPreference = "Continue"
    try { & $exe @argv 2>&1 | Out-Null; return ($LASTEXITCODE -eq 0) }
    catch { return $false }
    finally { $ErrorActionPreference = $old }
}
function Get-ConfigPath { $c = Join-Path $Here "config.yaml"; if (Test-Path -LiteralPath $c) { return $c } return $null }
