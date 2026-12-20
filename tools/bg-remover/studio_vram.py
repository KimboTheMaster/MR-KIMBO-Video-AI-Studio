"""Best-effort NVIDIA memory telemetry, without additional Python dependencies."""
import shutil
import subprocess
import sys
import os


def query_vram():
    exe = shutil.which("nvidia-smi")
    if not exe and sys.platform == "win32":
        candidate = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "nvidia-smi.exe")
        if os.path.isfile(candidate):
            exe = candidate
    if not exe:
        return None
    try:
        result = subprocess.run(
            [exe, "--id=0", "--query-gpu=memory.total,memory.free", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=2, check=True,
            **({"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {})
        )
        total, free = (int(x.strip()) for x in result.stdout.strip().split(","))
        if total > 0 and 0 <= free <= total:
            return total, free
    except (OSError, subprocess.SubprocessError, ValueError):
        pass
    return None


def vram_budget(total, free):
    """Soft headroom target, not an enforced ONNX allocator limit."""
    reserve = max(768, total // 10)
    return reserve, max(0, free - reserve)
