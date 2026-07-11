import asyncio
import json
from collections import deque
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from app.config import ROOT_DIR, settings
from app.browser_service import open_juice_store
from app.models import DetectionEvent, DetectionListResponse, DetectionResponse
from app.schemas import ConfigUpdate, ObserveRequest
from app.stream_service import stream_service
from app.vision import detect_object

STATIC_DIR = Path(__file__).resolve().parent / "static"

_events: deque[DetectionResponse] = deque(maxlen=200)
_next_id = 1


def _store_detection(payload: dict) -> DetectionResponse:
    global _next_id

    event = DetectionEvent(
        object=payload["object"],
        detected=True,
        details=payload.get("details", ""),
        image_path=payload.get("image_path"),
        confidence=payload.get("confidence"),
        timestamp=datetime.fromisoformat(payload["timestamp"]),
    )
    stored = DetectionResponse(id=_next_id, event=event)
    _next_id += 1
    _events.appendleft(stored)

    print(
        f"[{event.timestamp.isoformat()}] DETECTED: {event.object!r} "
        f"({event.confidence or 'unknown'}) — {event.details}"
    )
    if event.image_path:
        print(f"  image: {event.image_path}")

    return stored


@asynccontextmanager
async def lifespan(app: FastAPI):
    loop = asyncio.get_running_loop()
    stream_service.set_event_loop(loop)
    stream_service.set_on_detection(lambda payload: _store_detection(payload))
    stream_service.start()
    yield
    stream_service.stop()


app = FastAPI(title="Vision Detection", version="0.2.0", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/", response_class=HTMLResponse)
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "target_object": settings.target_object}


@app.get("/stream.mjpg")
async def mjpeg_stream() -> StreamingResponse:
    async def generate():
        while True:
            jpeg = stream_service.get_jpeg()
            if jpeg:
                yield (
                    b"--frame\r\n"
                    b"Content-Type: image/jpeg\r\n\r\n" + jpeg + b"\r\n"
                )
            await asyncio.sleep(0.05)

    return StreamingResponse(
        generate(),
        media_type="multipart/x-mixed-replace; boundary=frame",
    )


@app.post("/api/reorder")
def trigger_reorder() -> dict:
    return open_juice_store()


@app.get("/api/status")
def get_status() -> dict:
    status = stream_service.get_status()
    status["total_detections"] = len(_events)
    return status


@app.post("/api/config")
def update_config(config: ConfigUpdate) -> dict:
    if config.target is not None and not config.target.strip():
        raise HTTPException(status_code=400, detail="Target cannot be empty")
    stream_service.update_config(
        target=config.target.strip() if config.target else None,
        interval=config.interval,
        cooldown=config.cooldown,
        detecting=config.detecting,
    )
    return stream_service.get_status()


@app.post("/api/observe")
async def observe_scene(config: ObserveRequest | None = None) -> dict:
    request = config or ObserveRequest()
    target = request.target.strip() if request.target else settings.target_object
    if not target:
        raise HTTPException(status_code=400, detail="Target cannot be empty")

    image_path = stream_service.capture_frame_path()
    result = await detect_object(
        image_path,
        target=target,
        include_objects=request.include_objects,
    )
    return {
        "target": target,
        "image_path": str(image_path),
        **result,
    }


@app.get("/api/events/stream")
async def events_stream() -> StreamingResponse:
    q = stream_service.subscribe_sse()

    async def generate():
        try:
            yield f"data: {json.dumps({'type': 'status', 'data': stream_service.get_status()})}\n\n"
            while True:
                payload = await q.get()
                yield f"data: {json.dumps(payload, default=str)}\n\n"
        finally:
            stream_service.unsubscribe_sse(q)

    return StreamingResponse(generate(), media_type="text/event-stream")


@app.post("/api/detection", response_model=DetectionResponse)
def receive_detection(event: DetectionEvent) -> DetectionResponse:
    if not event.detected:
        raise HTTPException(status_code=400, detail="Only positive detections are accepted")
    return _store_detection(event.model_dump(mode="json"))


@app.get("/api/detections", response_model=DetectionListResponse)
def list_detections(limit: int = 20) -> DetectionListResponse:
    items = list(_events)[:limit]
    return DetectionListResponse(total=len(items), events=items)


@app.get("/api/detections/latest", response_model=DetectionResponse | None)
def latest_detection() -> DetectionResponse | None:
    return _events[0] if _events else None


@app.get("/captures/{filename}")
def get_capture(filename: str) -> FileResponse:
    path = (settings.captures_dir / filename).resolve()
    if not path.is_file() or settings.captures_dir.resolve() not in path.parents:
        raise HTTPException(status_code=404, detail="Capture not found")
    return FileResponse(path)
