from __future__ import annotations

from pydantic import BaseModel, Field, model_validator


class Credentials(BaseModel):
    email: str = Field(..., min_length=5, max_length=255, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    password: str = Field(..., min_length=8, max_length=128)


class JobCreate(BaseModel):
    type: str
    payload: dict = Field(default_factory=dict)
    priority: int = Field(5, ge=1, le=10)
    max_attempts: int = Field(3, ge=1, le=8)
    delay_seconds: float = Field(0, ge=0, le=3600)
    depends_on: list[str] = Field(default_factory=list, max_length=10)     # chain: wait for these jobs to succeed


class BurstRequest(BaseModel):
    count: int = Field(12, ge=1, le=60)


class ScheduleCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    type: str
    payload: dict = Field(default_factory=dict)
    priority: int = Field(5, ge=1, le=10)
    max_attempts: int = Field(3, ge=1, le=8)
    interval_seconds: int | None = Field(None, ge=5, le=7 * 24 * 3600)
    cron: str | None = Field(None, max_length=64)
    allow_overlap: bool = False

    @model_validator(mode="after")
    def _exactly_one(self):
        if (self.interval_seconds is None) == (not self.cron):
            raise ValueError("give either interval_seconds or cron, not both and not neither")
        return self


class ScheduleUpdate(BaseModel):
    enabled: bool | None = None
    name: str | None = Field(None, min_length=1, max_length=80)
