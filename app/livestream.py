import argparse
import asyncio
import queue
import threading
import time
from datetime import datetime
from pathlib import Path

import cv2
import httpx
import numpy as np

from app.config import settings
from app.models import DetectionEvent
from app.opencv_camera import open_camera, parse_video_size
from app.vision import detect_object


class Livestream:
    def __init__(
        self,
        target: str | None = None,
        detect: bool = False,
        notify: bool = False,
        interval: float = 3.0,
        cooldown: float = 30.0,
        show_tags: bool = True,
    ) -> None:
        self.target = target or settings.target_object
        self.detect = detect
        self.notify = notify
        self.interval = interval
        self.cooldown = cooldown
        self.show_tags = show_tags

        self.status = "Live"
        self.details = ""
        self.confidence = ""
        self.objects: list[dict] = []
        self.last_trigger: datetime | None = None
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._frame_queue: queue.Queue[np.ndarray] = queue.Queue(maxsize=1)
        self._detect_thread: threading.Thread | None = None

    def start_detection_loop(self) -> None:
        if not self.detect:
            return
        self._detect_thread = threading.Thread(target=self._detection_worker, daemon=True)
        self._detect_thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _set_status(
        self,
        status: str,
        details: str = "",
        confidence: str = "",
        objects: list[dict] | None = None,
    ) -> None:
        with self._lock:
            self.status = status
            self.details = details
            self.confidence = confidence
            if objects is not None:
                self.objects = objects

    def _get_status(self) -> tuple[str, str, str, list[dict]]:
        with self._lock:
            return self.status, self.details, self.confidence, list(self.objects)

    def _save_frame(self, frame: np.ndarray) -> Path:
        settings.captures_dir.mkdir(parents=True, exist_ok=True)
        path = settings.captures_dir / f"capture-{datetime.now():%Y-%m-%d_%H%M%S}.jpg"
        cv2.imwrite(str(path), frame)
        return path

    async def _notify_api(self, event: DetectionEvent) -> None:
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.post(
                f"{settings.api_url.rstrip('/')}/api/detection",
                json=event.model_dump(mode="json"),
            )
            response.raise_for_status()

    def _maybe_notify(self, frame: np.ndarray, result: dict) -> None:
        if not self.notify or not result.get("detected"):
            return

        now = datetime.now()
        if (
            self.last_trigger is not None
            and (now - self.last_trigger).total_seconds() < self.cooldown
        ):
            return

        image_path = self._save_frame(frame)
        event = DetectionEvent(
            object=self.target,
            detected=True,
            details=result.get("details", ""),
            image_path=str(image_path),
            confidence=result.get("confidence"),
            timestamp=now,
        )
        try:
            asyncio.run(self._notify_api(event))
            self.last_trigger = now
            print(f"Notified API: {self.target!r} -> {image_path}")
        except Exception as exc:
            print(f"API notify failed: {exc}")

    def _queue_frame(self, frame: np.ndarray) -> None:
        try:
            self._frame_queue.put_nowait(frame.copy())
        except queue.Full:
            try:
                self._frame_queue.get_nowait()
            except queue.Empty:
                pass
            self._frame_queue.put_nowait(frame.copy())

    def _detection_worker(self) -> None:
        while not self._stop.is_set():
            try:
                frame = self._frame_queue.get(timeout=0.5)
            except queue.Empty:
                continue

            image_path = self._save_frame(frame)
            try:
                result = asyncio.run(
                    detect_object(
                        image_path,
                        target=self.target,
                        include_objects=self.show_tags,
                    )
                )
            except Exception as exc:
                self._set_status("Error", str(exc))
                continue

            objects = result.get("objects") or []
            if objects:
                labels = ", ".join(obj.get("label", "?") for obj in objects)
                print(f"  tags: {labels}")

            if result.get("detected"):
                self._set_status(
                    "DETECTED",
                    result.get("details", ""),
                    result.get("confidence", ""),
                    objects=objects,
                )
                self._maybe_notify(frame, result)
            else:
                self._set_status("clear", result.get("details", ""), objects=objects)

            time.sleep(self.interval)

    def _tag_color(self, label: str, is_target: bool) -> tuple[int, int, int]:
        if is_target:
            return (0, 0, 255)
        hue = abs(hash(label)) % 180
        hsv = np.uint8([[[hue, 200, 255]]])
        bgr = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)[0][0]
        return int(bgr[0]), int(bgr[1]), int(bgr[2])

    def _draw_tag(self, frame: np.ndarray, x: int, y: int, label: str, conf: str, is_target: bool) -> None:
        text = label if not conf else f"{label} ({conf})"
        font = cv2.FONT_HERSHEY_SIMPLEX
        scale = 0.5
        thickness = 1
        (tw, th), baseline = cv2.getTextSize(text, font, scale, thickness)
        pad = 4
        x = max(pad, min(x, frame.shape[1] - tw - pad * 2))
        y = max(th + pad * 2, min(y, frame.shape[0] - pad))

        color = self._tag_color(label, is_target)
        cv2.rectangle(frame, (x, y - th - pad), (x + tw + pad * 2, y + baseline), color, -1)
        cv2.rectangle(frame, (x, y - th - pad), (x + tw + pad * 2, y + baseline), (255, 255, 255), 1)
        cv2.putText(frame, text, (x + pad, y - pad // 2), font, scale, (255, 255, 255), thickness, cv2.LINE_AA)
        cv2.circle(frame, (x - 6, y - th // 2 - pad // 2), 4, color, -1)

    def draw_object_tags(self, frame: np.ndarray) -> None:
        if not self.show_tags:
            return

        _, _, _, objects = self._get_status()
        if not objects:
            return

        height, width = frame.shape[:2]
        target_lower = self.target.lower()

        for idx, obj in enumerate(objects):
            label = str(obj.get("label", "unknown"))
            conf = str(obj.get("confidence", ""))
            is_target = label.lower() in target_lower or target_lower in label.lower()

            x_norm = obj.get("x")
            y_norm = obj.get("y")
            if isinstance(x_norm, (int, float)) and isinstance(y_norm, (int, float)):
                x = int(float(x_norm) * width)
                y = int(float(y_norm) * height)
            else:
                x = 10
                y = 90 + idx * 28

            self._draw_tag(frame, x, y, label, conf, is_target)

    def draw_overlay(self, frame: np.ndarray) -> None:
        status, details, confidence, objects = self._get_status()
        width, height = parse_video_size(settings.video_size)

        color = (0, 0, 255) if status == "DETECTED" else (0, 255, 0)
        if status == "Error":
            color = (0, 165, 255)

        cv2.rectangle(frame, (0, 0), (width, 70), (0, 0, 0), -1)
        cv2.putText(frame, f"Target: {self.target}", (10, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2)
        cv2.putText(frame, f"Status: {status}", (10, 46), cv2.FONT_HERSHEY_SIMPLEX, 0.6, color, 2)
        if confidence:
            cv2.putText(frame, f"Conf: {confidence}", (180, 46), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (200, 200, 200), 1)
        if self.show_tags and objects:
            cv2.putText(
                frame,
                f"Tags: {len(objects)}",
                (width - 90, 22),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.5,
                (200, 200, 200),
                1,
            )

        self.draw_object_tags(frame)

        if details:
            snippet = details[:80] + ("..." if len(details) > 80 else "")
            cv2.rectangle(frame, (0, height - 30), (width, height), (0, 0, 0), -1)
            cv2.putText(frame, snippet, (10, height - 10), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (255, 255, 255), 1)

        cv2.putText(
            frame,
            "q=quit  s=save",
            (width - 120, height - 10),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.45,
            (180, 180, 180),
            1,
        )

    def run(self) -> None:
        cap = open_camera()
        self.start_detection_loop()
        last_detect_push = 0.0

        print("OpenCV livestream started")
        print(f"Camera: {settings.camera}  Size: {settings.video_size}")
        if self.detect:
            print(f"Detecting: {self.target!r} every {self.interval}s")
        if self.show_tags:
            print("Object tags: ON (use --no-tags to hide)")
        print("Press q to quit, s to save snapshot")

        try:
            while True:
                ok, frame = cap.read()
                if not ok:
                    raise RuntimeError("Failed to read frame from camera")

                if self.detect:
                    now = time.monotonic()
                    if now - last_detect_push >= self.interval:
                        self._queue_frame(frame)
                        last_detect_push = now

                self.draw_overlay(frame)
                cv2.imshow("Camera Livestream", frame)

                key = cv2.waitKey(1) & 0xFF
                if key == ord("q"):
                    break
                if key == ord("s"):
                    path = self._save_frame(frame)
                    print(f"Saved: {path}")
        finally:
            self.stop()
            cap.release()
            cv2.destroyAllWindows()


def main() -> None:
    parser = argparse.ArgumentParser(description="OpenCV camera livestream")
    parser.add_argument("--target", "-t", help="Object to detect")
    parser.add_argument("--detect", action="store_true", help="Run object detection in background")
    parser.add_argument("--notify", action="store_true", help="POST to API when object detected")
    parser.add_argument("--interval", type=float, default=3.0, help="Detection interval (seconds)")
    parser.add_argument("--cooldown", type=float, default=30.0, help="API notification cooldown")
    parser.add_argument("--no-tags", action="store_true", help="Hide debug object tags overlay")
    args = parser.parse_args()

    livestream = Livestream(
        target=args.target,
        detect=args.detect,
        notify=args.notify,
        interval=args.interval,
        cooldown=args.cooldown,
        show_tags=args.detect and not args.no_tags,
    )
    livestream.run()


if __name__ == "__main__":
    main()
