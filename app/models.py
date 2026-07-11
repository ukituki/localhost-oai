from datetime import datetime

from pydantic import BaseModel, Field


class DetectionEvent(BaseModel):
    object: str
    detected: bool
    details: str = ""
    image_path: str | None = None
    confidence: str | None = None
    timestamp: datetime = Field(default_factory=datetime.now)


class DetectionResponse(BaseModel):
    id: int
    event: DetectionEvent


class DetectionListResponse(BaseModel):
    total: int
    events: list[DetectionResponse]
