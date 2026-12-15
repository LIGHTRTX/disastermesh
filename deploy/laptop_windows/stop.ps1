<# .SYNOPSIS  Stop a receiver started by run.ps1 (uses state\receiver.pid written by the app). #>
. (Join-Path $PSScriptRoot "_common.ps1")
$pidFile = Join-Path $Here "state\receiver.pid"
if (-not (Test-Path -LiteralPath $pidFile)) { Info "receiver not running (no pid file)"; exit 0 }
$procId = [int](Get-Content -LiteralPath $pidFile)
$p = Get-Process -Id $procId -ErrorAction SilentlyContinue
if ($p) { Stop-Process -Id $procId; $p.WaitForExit(5000) | Out-Null; Info "receiver stopped (pid $procId)" }
else { Info "stale pid file removed" }
Remove-Item -LiteralPath $pidFile -ErrorAction SilentlyContinue
exit 0
