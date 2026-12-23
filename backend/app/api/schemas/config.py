from typing import Self

from pydantic import BaseModel

from app.domain.public_config import PublicConfig


class PublicConfigResponse(BaseModel):
    town_name: str
    # [min_lon, min_lat, max_lon, max_lat] and [lon, lat], the order MapLibre uses.
    town_bbox: list[float]
    town_center: list[float]
    passcode_required: bool
    voice_enabled: bool
    good_accuracy_m: float
    max_photo_bytes: int
    max_text_length: int

    @classmethod
    def from_config(cls, config: PublicConfig) -> Self:
        return cls(
            town_name=config.town_name,
            town_bbox=config.town_bbox.as_list(),
            town_center=[config.town_center.lon, config.town_center.lat],
            passcode_required=config.passcode_required,
            voice_enabled=config.voice_enabled,
            good_accuracy_m=config.good_accuracy_m,
            max_photo_bytes=config.max_photo_bytes,
            max_text_length=config.max_text_length,
        )
