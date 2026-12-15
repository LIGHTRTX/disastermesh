<#
.SYNOPSIS  Install the DisasterMesh laptop receiver into .venv (run from any directory).
.PARAMETER Gpu     Also install PyTorch (CUDA build) + ultralytics, only if nvidia-smi works.
.PARAMETER Python  Explicit python.exe to use (default: py launcher 3.12 -> 3.11 -> 3.10).
.EXAMPLE   powershell -ExecutionPolicy Bypass -File .\install.ps1
#>
[CmdletBinding()]
param([switch]$Gpu, [string]$Python = "")
. (Join-Path $PSScriptRoot "_common.ps1")
Set-Location -LiteralPath $Here

Info "OS: $([System.Environment]::OSVersion.VersionString); PowerShell $($PSVersionTable.PSVersion)"
if ($env:OS -ne "Windows_NT") { Write-Warning "This installer targets Windows. On Linux use the repository's Python tooling." }

# ---- locate Python >= 3.10 (64-bit)
$pyExe = $null; $pyArgs = @()
if ($Python) { $pyExe = $Python }
else {
    if (Get-Command py -ErrorAction SilentlyContinue) {
        foreach ($v in @("3.12", "3.11", "3.10")) {
            if (Test-Native "py" @("-$v", "-c", "import sys")) { $pyExe = "py"; $pyArgs = @("-$v"); break }
        }
    }
    if (-not $pyExe -and (Get-Command python -ErrorAction SilentlyContinue)) { $pyExe = "python" }
}
if (-not $pyExe) { Fail "Python 3.10-3.12 not found. Install from https://www.python.org/downloads/windows/ (tick 'Add to PATH')." }
$check = "import sys,struct; v=sys.version_info; print('%d.%d.%d %dbit' % (v[0],v[1],v[2],struct.calcsize('P')*8)); sys.exit(0 if (3,10)<=v[:2]<=(3,12) and struct.calcsize('P')==8 else 3)"
$ErrorActionPreference = "Continue"; $ver = & $pyExe @pyArgs -c $check 2>&1; $code = $LASTEXITCODE; $ErrorActionPreference = "Stop"
if ($code -ne 0) { Fail "need 64-bit Python 3.10-3.12, found: $ver" }
Info "Python $ver ($pyExe $pyArgs)"

# ---- hardware report (informational)
try {
    $bt = Get-PnpDevice -Class Bluetooth -ErrorAction Stop | Where-Object { $_.Status -eq "OK" }
    if ($bt) { Info "Bluetooth devices OK: $(@($bt).Count)" } else { Write-Warning "No working Bluetooth adapter found: BLE mode will not work (simulation still works)." }
} catch { Write-Warning "Could not query Bluetooth adapters: $($_.Exception.Message)" }
$smi = Get-Command nvidia-smi -ErrorAction SilentlyContinue
if ($smi) { Info ("GPU: " + ((& nvidia-smi --query-gpu=name,driver_version,memory.total --format=csv,noheader) -join "; ")) }
else { Info "No NVIDIA driver detected - CPU mode (fully supported)." }

# ---- venv + deps
if (-not (Test-Path -LiteralPath $VenvPy)) {
    Info "creating .venv"
    Invoke-Native $pyExe ($pyArgs + @("-m", "venv", (Join-Path $Here ".venv"))) "venv creation"
} else { Info "existing .venv kept" }
Invoke-Native $VenvPy @("-m", "pip", "install", "--disable-pip-version-check", "-q", "--upgrade", "pip") "pip upgrade"
Info "installing requirements.txt"
Invoke-Native $VenvPy @("-m", "pip", "install", "--disable-pip-version-check", "-r", (Join-Path $Here "requirements.txt")) "pip install -r requirements.txt"

if ($Gpu) {
    if (-not $smi) { Fail "-Gpu given but nvidia-smi is not available; install the NVIDIA driver first" }
    Info "installing PyTorch CUDA 12.4 build (large download)"
    Invoke-Native $VenvPy @("-m", "pip", "install", "torch", "--index-url", "https://download.pytorch.org/whl/cu124") "torch install"
    Invoke-Native $VenvPy @("-m", "pip", "install", "-r", (Join-Path $Here "requirements-gpu.txt")) "requirements-gpu"
    Invoke-Native $VenvPy @("-c", "import torch,sys; ok=torch.cuda.is_available(); print('torch', torch.__version__, 'cuda', ok, torch.cuda.get_device_name(0) if ok else ''); sys.exit(0 if ok else 4)") "CUDA verification (torch installed but CUDA not usable)"
}

Invoke-Native $VenvPy @("-c", "import dmesh_core, dmesh_laptop, fastapi, uvicorn, bleak, cv2, yaml, numpy, PIL; cv2.HOGDescriptor(); print('[dmesh] imports OK, protocol', dmesh_core.PROTOCOL)") "import check"
foreach ($d in @("state", "logs", "data")) { New-Item -ItemType Directory -Force -Path (Join-Path $Here $d) | Out-Null }
if (Get-ConfigPath) { Info "existing config.yaml kept" } else { Info "next: .\configure.ps1" }
Info "install complete"
exit 0
