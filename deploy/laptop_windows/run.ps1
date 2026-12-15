<#
.SYNOPSIS  Start the receiver + local dashboard (http://127.0.0.1:8765/).
.PARAMETER Sim         Use the SIMULATED camera/gateway source instead of BLE.
.PARAMETER Duration    Stop after N seconds (0 = run until Ctrl+C / stop.ps1).
.PARAMETER Background  Start detached; stop with .\stop.ps1.
#>
[CmdletBinding()]
param([switch]$Sim, [double]$Duration = 0, [switch]$Background)
. (Join-Path $PSScriptRoot "_common.ps1")
Need-Venv
$cfg = Get-ConfigPath
if (-not $cfg) {
    if ($Sim) { $cfg = Join-Path $Here "config.example.yaml"; Info "no config.yaml - using template for simulation" }
    else { Fail "config.yaml missing - run .\configure.ps1" }
}
$pidFile = Join-Path $Here "state\receiver.pid"
if (Test-Path -LiteralPath $pidFile) {
    $old = Get-Content -LiteralPath $pidFile -ErrorAction SilentlyContinue
    if ($old -and (Get-Process -Id $old -ErrorAction SilentlyContinue)) { Fail "receiver already running (pid $old) - run .\stop.ps1" }
}
$argv = @("-m", "dmesh_laptop", "run", "--config", $cfg)
if ($Sim) { $argv += "--sim" }
if ($Duration -gt 0) { $argv += @("--duration", "$Duration") }
if ($Background) {
    # No -RedirectStandard*: redirection makes Start-Process inherit this console's handles, so a
    # caller reading our output (CI, pipes) would block until the receiver exits. The app writes
    # its own log to logs\receiver.log.
    $quoted = $argv | ForEach-Object { if ($_ -match '\s') { '"' + $_ + '"' } else { $_ } }
    $p = Start-Process -FilePath $VenvPy -ArgumentList $quoted -WorkingDirectory $Here -WindowStyle Hidden -PassThru
    Info "receiver started in background (launcher pid $($p.Id); the app records its own pid in state\receiver.pid); dashboard http://127.0.0.1:8765/"
    exit 0
}
& $VenvPy @argv
exit $LASTEXITCODE
