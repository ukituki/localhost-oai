import cv2

from app.config import settings


def parse_video_size(size: str) -> tuple[int, int]:
    width, height = size.lower().split("x", 1)
    return int(width), int(height)


def open_camera(camera_index: int | None = None) -> cv2.VideoCapture:
    index = camera_index if camera_index is not None else int(settings.camera)
    cap = cv2.VideoCapture(index)
    if not cap.isOpened():
        raise RuntimeError(f"Could not open camera {index}")

    width, height = parse_video_size(settings.video_size)
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
    cap.set(cv2.CAP_PROP_FPS, 30)
    return cap
