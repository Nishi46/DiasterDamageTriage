import os
import socket
from functools import lru_cache
from typing import Self

from pydantic import Field, PositiveFloat, PositiveInt, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def _default_worker_id() -> str:
    return f"{socket.gethostname()}-{os.getpid()}"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://triage:triage@localhost:5435/triage"
    test_database_url: str = "postgresql+psycopg://triage:triage@localhost:5435/triage_test"

    queue_lease_s: PositiveInt = 60
    queue_max_attempts: PositiveInt = 5
    queue_backoff_base_s: PositiveFloat = 2
    queue_backoff_max_s: PositiveFloat = 60
    queue_poll_interval_s: PositiveFloat = 1
    worker_id: str = Field(default_factory=_default_worker_id, min_length=1)
    worker_topic: str = Field(default="extract_report", min_length=1)
    worker_batch_size: PositiveInt = 1

    @model_validator(mode="after")
    def _backoff_cap_not_below_base(self) -> Self:
        if self.queue_backoff_max_s < self.queue_backoff_base_s:
            raise ValueError(
                "queue_backoff_max_s must be greater than or equal to queue_backoff_base_s"
            )
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
