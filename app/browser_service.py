import shutil
import subprocess
from typing import Any

from app.config import settings

LOW_STOCK_THRESHOLD = 2
SESSION_NAME = "drink-reorder"


def _agent_browser_bin() -> str:
    return shutil.which("agent-browser") or "agent-browser"


def should_trigger_reorder(prev_count: int | None, count: int) -> bool:
    if count > LOW_STOCK_THRESHOLD:
        return False
    if prev_count is None or prev_count > LOW_STOCK_THRESHOLD:
        return True
    return (
        prev_count <= LOW_STOCK_THRESHOLD
        and count < prev_count
    )


def open_juice_store(url: str | None = None) -> dict[str, Any]:
    target_url = url or settings.reorder_store_url
    cmd = [
        _agent_browser_bin(),
        "--headed",
        "--session-name",
        SESSION_NAME,
        "open",
        target_url,
    ]

    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError as exc:
        return {
            "status": "error",
            "url": target_url,
            "message": str(exc),
        }

    print(f"[reorder] agent-browser opening {target_url} (pid={proc.pid})")
    return {
        "status": "started",
        "url": target_url,
        "pid": proc.pid,
    }
