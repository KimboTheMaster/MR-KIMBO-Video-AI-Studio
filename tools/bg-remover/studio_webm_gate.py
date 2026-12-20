"""Bounded tail decode to detect incomplete VP9 exports."""
from studio_process_guard import capture


def verify_tail(ff, path, width, height, frames, fps, process_options=None, *, stop=None):
    if frames <= 0 or fps <= 0:
        raise ValueError("Invalid export frame count or rate")
    # Allow a small timestamp/muxing tolerance near the expected end.
    seek = max(0.0, (frames - 3) / fps - 0.05)
    result = capture(
        [ff, "-hide_banner", "-loglevel", "error", "-xerror",
         "-ss", f"{seek:.6f}", "-c:v", "libvpx-vp9", "-i", str(path),
         "-map", "0:v:0", "-frames:v", "1", "-pix_fmt", "rgba",
         "-f", "rawvideo", "pipe:1"],
        timeout=90, stop=stop, **(process_options or {})
    )
    if result.returncode or len(result.stdout) != width * height * 4:
        raise RuntimeError("No se pudo verificar el final del WebM: "
                           + result.stderr.decode("utf-8", "replace")[-500:])
