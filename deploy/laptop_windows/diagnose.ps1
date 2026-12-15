<# .SYNOPSIS  Environment, GPU/CUDA, detector, Qwen/Ollama and BLE diagnostics (writes state\diagnostics.json). #>
. (Join-Path $PSScriptRoot "_common.ps1")
Need-Venv
Info "Windows: $([System.Environment]::OSVersion.VersionString)"
try { Get-PnpDevice -Class Bluetooth -ErrorAction Stop | Select-Object Status, FriendlyName | Format-Table -AutoSize | Out-String | Write-Host }
catch { Write-Warning "Bluetooth query failed: $($_.Exception.Message)" }
$cfg = Get-ConfigPath; if (-not $cfg) { $cfg = Join-Path $Here "config.example.yaml" }
& $VenvPy -m dmesh_laptop diagnose --config $cfg
exit $LASTEXITCODE
