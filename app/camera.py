import subprocess
from datetime import datetime
from pathlib import Path

from app.config import settings


def capture_frame(output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg",
        "-f",
        "avfoundation",
        "-framerate",
        "30",
        "-video_size",
        settings.video_size,
        "-i",
        f"{settings.camera}:none",
        "-frames:v",
        "1",
        "-update",
        "1",
        "-y",
        str(output_path),
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0 or not output_path.is_file() or output_path.stat().st_size == 0:
        stderr = result.stderr.strip()
        raise RuntimeError(stderr or "Camera capture failed")


def next_capture_path() -> Path:
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    return settings.captures_dir / f"capture-{stamp}.jpg"
