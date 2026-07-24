from typing import Literal

from pydantic import BaseModel

DependencyStatus = Literal["ok", "unavailable"]


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"


class ReadinessResponse(BaseModel):
    status: Literal["ready", "not ready"]
    postgres: DependencyStatus
    redis: DependencyStatus
