from pydantic import BaseModel, Field


class ConfigUpdate(BaseModel):
    target: str | None = None
    interval: float | None = Field(default=None, gt=0)
    cooldown: float | None = Field(default=None, ge=0)
    detecting: bool | None = None


class ObserveRequest(BaseModel):
    target: str | None = None
    include_objects: bool = True
