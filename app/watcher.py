import argparse
import asyncio
from datetime import datetime, timedelta

import httpx

from app.camera import capture_frame, next_capture_path
from app.config import settings
from app.models import DetectionEvent
from app.vision import detect_object


async def notify_api(event: DetectionEvent) -> dict:
    async with httpx.AsyncClient(timeout=30) as client:
        response = await client.post(
            f"{settings.api_url.rstrip('/')}/api/detection",
            json=event.model_dump(mode="json"),
        )
        response.raise_for_status()
        return response.json()


async def watch(target: str | None = None, once: bool = False) -> None:
    target = target or settings.target_object
    last_trigger: datetime | None = None

    print(f"Watching for: {target!r}")
    print(f"Poll every {settings.poll_interval}s, cooldown {settings.cooldown_seconds}s")
    print(f"API: {settings.api_url}/api/detection")
    print(f"Saving captures to: {settings.captures_dir}")
    print("Ctrl+C to stop\n")

    while True:
        try:
            image_path = next_capture_path()
            capture_frame(image_path)
            result = await detect_object(image_path, target=target)

            detected = bool(result.get("detected"))
            status = "DETECTED" if detected else "clear"
            print(
                f"[{datetime.now().strftime('%H:%M:%S')}] {status}: "
                f"{result.get('details', '')[:120]}"
            )

            now = datetime.now()
            cooldown_ok = (
                last_trigger is None
                or (now - last_trigger).total_seconds() >= settings.cooldown_seconds
            )

            if detected and cooldown_ok:
                event = DetectionEvent(
                    object=target,
                    detected=True,
                    details=result.get("details", ""),
                    image_path=str(image_path),
                    confidence=result.get("confidence"),
                    timestamp=now,
                )
                api_result = await notify_api(event)
                print(f"  -> notified API (event id={api_result['id']})")
                last_trigger = now
            elif detected:
                print("  -> skipped (cooldown active)")

        except KeyboardInterrupt:
            print("\nStopped.")
            break
        except Exception as exc:
            print(f"  error: {exc}")

        if once:
            break

        await asyncio.sleep(settings.poll_interval)


def main() -> None:
    parser = argparse.ArgumentParser(description="Watch camera and notify API on detection")
    parser.add_argument("--target", "-t", help="Object to detect (default: TARGET_OBJECT env)")
    parser.add_argument("--once", action="store_true", help="Run one capture cycle and exit")
    parser.add_argument("--interval", type=float, help="Seconds between captures")
    parser.add_argument("--cooldown", type=float, help="Seconds between API notifications")
    args = parser.parse_args()

    if args.interval is not None:
        settings.poll_interval = args.interval
    if args.cooldown is not None:
        settings.cooldown_seconds = args.cooldown

    asyncio.run(watch(target=args.target, once=args.once))


if __name__ == "__main__":
    main()
