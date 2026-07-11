import asyncio
import queue
import threading
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np

from app.config import settings
from app.browser_service import open_juice_store, should_trigger_reorder
from app.opencv_camera import open_camera, parse_video_size
from app.vision import count_objects


class StreamService:
    def __init__(self) -> None:
        self.target = settings.target_object
        self.interval = settings.poll_interval
        self.cooldown = settings.cooldown_seconds
        self.show_tags = True
        self.detecting = True

        self.status = "Starting"
        self.details = ""
        self.confidence = ""
        self.objects: list[dict] = []
        self.drink_count: int | None = None
        self.last_scan_image: str | None = None
        self._reorder_triggered = False
        self.last_trigger: datetime | None = None
        self.last_scan: datetime | None = None
        self.error: str | None = None
        self.frame_count = 0

        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._latest_jpeg: bytes | None = None
        self._frame_queue: queue.Queue[np.ndarray] = queue.Queue(maxsize=1)
        self._camera_thread: threading.Thread | None = None
        self._detect_thread: threading.Thread | None = None
        self._on_detection: Callable[[dict], None] | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._sse_queues: list[asyncio.Queue] = []

    def set_event_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def set_on_detection(self, callback: Callable[[dict], None]) -> None:
        self._on_detection = callback

    def subscribe_sse(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=50)
        self._sse_queues.append(q)
        return q

    def unsubscribe_sse(self, q: asyncio.Queue) -> None:
        if q in self._sse_queues:
            self._sse_queues.remove(q)

    def _broadcast_sse(self, payload: dict) -> None:
        if not self._loop:
            return
        for q in list(self._sse_queues):
            asyncio.run_coroutine_threadsafe(q.put(payload), self._loop)

    def update_config(
        self,
        *,
        target: str | None = None,
        interval: float | None = None,
        cooldown: float | None = None,
        detecting: bool | None = None,
    ) -> None:
        with self._lock:
            if target is not None:
                self.target = target
                settings.target_object = target
            if interval is not None:
                self.interval = interval
                settings.poll_interval = interval
            if cooldown is not None:
                self.cooldown = cooldown
                settings.cooldown_seconds = cooldown
            if detecting is not None:
                self.detecting = detecting
            if target is not None:
                self.drink_count = None
                self.objects = []
                self.details = ""
                self.confidence = ""
                self.last_scan_image = None
                self._reorder_triggered = False
                self.status = "Live"

    def get_status(self) -> dict:
        with self._lock:
            return {
                "status": self.status,
                "target": self.target,
                "details": self.details,
                "confidence": self.confidence,
                "objects": list(self.objects),
                "drink_count": self.drink_count,
                "last_scan_image": self.last_scan_image,
                "detecting": self.detecting,
                "show_tags": self.show_tags,
                "interval": self.interval,
                "cooldown": self.cooldown,
                "last_scan": self.last_scan.isoformat() if self.last_scan else None,
                "last_trigger": self.last_trigger.isoformat() if self.last_trigger else None,
                "error": self.error,
                "frame_count": self.frame_count,
                "camera": settings.camera,
                "video_size": settings.video_size,
                "model": settings.vision_model,
            }

    def get_jpeg(self) -> bytes | None:
        with self._lock:
            return self._latest_jpeg

    def capture_frame_path(self) -> Path:
        jpeg = self.get_jpeg()
        if jpeg:
            settings.captures_dir.mkdir(parents=True, exist_ok=True)
            path = settings.captures_dir / f"observe-{datetime.now():%Y-%m-%d_%H%M%S}.jpg"
            path.write_bytes(jpeg)
            return path

        cap = open_camera()
        try:
            ok, frame = cap.read()
            if not ok:
                raise RuntimeError("Failed to read camera frame")
            return self._save_frame(frame)
        finally:
            cap.release()

    def _set_status(
        self,
        status: str,
        details: str = "",
        confidence: str = "",
        objects: list[dict] | None = None,
        error: str | None = None,
        scan_image: str | None = None,
    ) -> None:
        with self._lock:
            self.status = status
            self.details = details
            self.confidence = confidence
            if objects is not None:
                self.objects = objects
            if scan_image is not None:
                self.last_scan_image = scan_image
            self.error = error
            self.last_scan = datetime.now()

    def _save_frame(self, frame: np.ndarray) -> Path:
        settings.captures_dir.mkdir(parents=True, exist_ok=True)
        path = settings.captures_dir / f"capture-{datetime.now():%Y-%m-%d_%H%M%S}.jpg"
        cv2.imwrite(str(path), frame)
        return path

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
        cv2.putText(frame, text, (x + pad, y - pad // 2), font, scale, (255, 255, 255), thickness, cv2.LINE_AA)

    def _draw_scan_overlay(
        self,
        frame: np.ndarray,
        *,
        objects: list[dict],
        count: int,
        target: str,
        confidence: str,
        details: str,
    ) -> None:
        height, width = frame.shape[:2]
        cv2.rectangle(frame, (0, 0), (width, 70), (0, 0, 0), -1)
        cv2.putText(frame, f"Scanned: {target}", (10, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2)
        cv2.putText(
            frame,
            f"Count: {count}",
            (10, 46),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.6,
            (94, 234, 212),
            2,
        )
        if confidence:
            cv2.putText(frame, f"Conf: {confidence}", (160, 46), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (200, 200, 200), 1)

        target_lower = target.lower()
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

        if details:
            snippet = details[:80] + ("..." if len(details) > 80 else "")
            cv2.rectangle(frame, (0, height - 30), (width, height), (0, 0, 0), -1)
            cv2.putText(frame, snippet, (10, height - 10), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (255, 255, 255), 1)

    def _save_annotated_scan(
        self,
        frame: np.ndarray,
        *,
        objects: list[dict],
        count: int,
        target: str,
        confidence: str,
        details: str,
    ) -> str:
        annotated = frame.copy()
        self._draw_scan_overlay(
            annotated,
            objects=objects,
            count=count,
            target=target,
            confidence=confidence,
            details=details,
        )
        settings.captures_dir.mkdir(parents=True, exist_ok=True)
        path = settings.captures_dir / f"scan-{datetime.now():%Y-%m-%d_%H%M%S}.jpg"
        cv2.imwrite(str(path), annotated)
        return str(path)

    def _draw_overlay(self, frame: np.ndarray) -> None:
        with self._lock:
            target = self.target
            drink_count = self.drink_count

        width, _ = parse_video_size(settings.video_size)
        cv2.rectangle(frame, (0, 0), (width, 36), (0, 0, 0), -1)
        cv2.putText(frame, "LIVE", (10, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 0), 2)
        if drink_count is not None:
            cv2.putText(
                frame,
                f"Last count: {drink_count}",
                (width - 180, 24),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.55,
                (94, 234, 212),
                2,
            )

    def _queue_frame(self, frame: np.ndarray) -> None:
        try:
            self._frame_queue.put_nowait(frame.copy())
        except queue.Full:
            try:
                self._frame_queue.get_nowait()
            except queue.Empty:
                pass
            self._frame_queue.put_nowait(frame.copy())

    def _maybe_trigger_reorder(self, prev_count: int | None, count: int) -> None:
        threshold = settings.low_stock_threshold
        if count > threshold:
            self._reorder_triggered = False
            return

        if not should_trigger_reorder(prev_count, count):
            return
        if self._reorder_triggered:
            return

        self._reorder_triggered = True
        result = open_juice_store()
        self._broadcast_sse({"type": "reorder", "data": {**result, "drink_count": count}})

    def _maybe_emit_detection(self, frame: np.ndarray, result: dict) -> None:
        if not result.get("detected"):
            return

        now = datetime.now()
        with self._lock:
            if (
                self.last_trigger is not None
                and (now - self.last_trigger).total_seconds() < self.cooldown
            ):
                return
            self.last_trigger = now

        image_path = self._save_frame(frame)
        payload = {
            "object": self.target,
            "detected": True,
            "details": result.get("details", ""),
            "image_path": str(image_path),
            "confidence": result.get("confidence"),
            "timestamp": now.isoformat(),
            "objects": result.get("objects") or [],
        }

        if self._on_detection:
            self._on_detection(payload)
        self._broadcast_sse({"type": "detection", "data": payload})

    def _detection_worker(self) -> None:
        while not self._stop.is_set():
            if not self.detecting:
                time.sleep(0.5)
                continue

            try:
                frame = self._frame_queue.get(timeout=0.5)
            except queue.Empty:
                continue

            image_path = self._save_frame(frame)
            try:
                result = asyncio.run(count_objects(image_path, target=self.target))
            except Exception as exc:
                self._set_status("Error", str(exc), error=str(exc))
                continue

            objects = result.get("objects") or []
            count = int(result.get("count") or 0)
            confidence = result.get("confidence", "")
            details = result.get("details", "")

            with self._lock:
                prev_count = self.drink_count
                target = self.target

            scan_image = self._save_annotated_scan(
                frame,
                objects=objects,
                count=count,
                target=target,
                confidence=confidence,
                details=details,
            )

            with self._lock:
                self.drink_count = count

            if count == 1:
                summary = f"1 {target} visible — {details}" if details else f"1 {target} visible"
            elif count == 0:
                summary = f"No {target}s visible" if not details else details
            else:
                summary = f"{count} {target}s visible — {details}" if details else f"{count} {target}s visible"

            status = "Live" if count > 0 else "clear"
            self._set_status(
                status,
                summary,
                confidence,
                objects=objects,
                scan_image=scan_image,
            )

            if prev_count is not None and prev_count != count:
                self._broadcast_sse(
                    {
                        "type": "count_change",
                        "data": {"drink_count": count, "previous": prev_count},
                    }
                )

            self._maybe_trigger_reorder(prev_count, count)

            self._broadcast_sse({"type": "scan", "data": self.get_status()})
            time.sleep(self.interval)

    def _camera_worker(self) -> None:
        cap = open_camera()
        last_detect_push = 0.0
        self._set_status("Live")

        try:
            while not self._stop.is_set():
                ok, frame = cap.read()
                if not ok:
                    self._set_status("Error", "Failed to read camera frame", error="camera read failed")
                    time.sleep(1)
                    continue

                if self.detecting:
                    now = time.monotonic()
                    if now - last_detect_push >= self.interval:
                        self._queue_frame(frame)
                        last_detect_push = now

                self._draw_overlay(frame)
                ok_encode, jpeg = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
                if ok_encode:
                    with self._lock:
                        self._latest_jpeg = jpeg.tobytes()
                        self.frame_count += 1

                time.sleep(0.03)
        except Exception as exc:
            self._set_status("Error", str(exc), error=str(exc))
        finally:
            cap.release()

    def start(self) -> None:
        if self._camera_thread and self._camera_thread.is_alive():
            return
        self._stop.clear()
        self._camera_thread = threading.Thread(target=self._camera_worker, daemon=True)
        self._detect_thread = threading.Thread(target=self._detection_worker, daemon=True)
        self._camera_thread.start()
        self._detect_thread.start()

    def stop(self) -> None:
        self._stop.set()


stream_service = StreamService()
