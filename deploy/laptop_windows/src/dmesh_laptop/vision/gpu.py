"""GPU / CUDA detection. Never assumes a GPU: reports what is actually present."""
from __future__ import annotations

import shutil
import subprocess


def nvidia_smi() -> dict:
    exe = shutil.which("nvidia-smi")
    if not exe:
        return {"available": False, "reason": "nvidia-smi not found"}
    try:
        out = subprocess.run([exe, "--query-gpu=name,memory.total,memory.used,driver_version",
                              "--format=csv,noheader,nounits"], capture_output=True, text=True,
                             timeout=10)
    except Exception as e:  # pragma: no cover
        return {"available": False, "reason": str(e)}
    if out.returncode != 0:
        return {"available": False, "reason": out.stderr.strip()}
    gpus = []
    for line in out.stdout.strip().splitlines():
        name, total, used, drv = [x.strip() for x in line.split(",")]
        gpus.append({"name": name, "memory_total_mib": int(total), "memory_used_mib": int(used),
                     "driver": drv})
    return {"available": bool(gpus), "gpus": gpus}


def torch_cuda() -> dict:
    try:
        import torch
    except Exception:
        return {"torch": None, "cuda": False, "reason": "PyTorch not installed (optional)"}
    info = {"torch": torch.__version__, "cuda": bool(torch.cuda.is_available()),
            "cuda_build": getattr(torch.version, "cuda", None)}
    if info["cuda"]:
        i = torch.cuda.current_device()
        p = torch.cuda.get_device_properties(i)
        info.update(device=p.name, capability=f"{p.major}.{p.minor}",
                    memory_total_mib=p.total_memory // (1024 * 1024))
        try:  # real kernel launch, not just a flag
            x = torch.ones(256, 256, device="cuda")
            info["kernel_test"] = float((x @ x).sum().item()) == 256.0 ** 3
        except Exception as e:
            info["kernel_test"] = False
            info["kernel_error"] = str(e)
    return info


def select_device(pref: str = "auto") -> str:
    if pref == "cpu":
        return "cpu"
    t = torch_cuda()
    if t.get("cuda") and t.get("kernel_test", False):
        return "cuda"
    if pref == "cuda":
        raise RuntimeError(f"vision.device=cuda requested but CUDA is not usable: {t}")
    return "cpu"


def report() -> dict:
    return {"nvidia_smi": nvidia_smi(), "torch": torch_cuda()}
