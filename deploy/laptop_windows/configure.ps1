<#
.SYNOPSIS  Create config.yaml from config.example.yaml (never overwrites) and validate it.
.PARAMETER ForceNew  Back up the existing config.yaml and start again from the template.
#>
[CmdletBinding()]
param([switch]$ForceNew)
. (Join-Path $PSScriptRoot "_common.ps1")
Need-Venv
$cfg = Join-Path $Here "config.yaml"
if ($ForceNew -and (Test-Path -LiteralPath $cfg)) {
    $bak = "$cfg.bak.$(Get-Date -Format yyyyMMddHHmmss)"; Copy-Item -LiteralPath $cfg $bak; Remove-Item -LiteralPath $cfg
    Info "backed up to $bak"
}
if (Test-Path -LiteralPath $cfg) { Info "keeping existing config.yaml" }
else { Copy-Item -LiteralPath (Join-Path $Here "config.example.yaml") $cfg; Info "created config.yaml - edit mode/vision/qwen as needed" }
Invoke-Native $VenvPy @("-m", "dmesh_laptop", "check-config", "--config", $cfg) "config validation"
exit 0
