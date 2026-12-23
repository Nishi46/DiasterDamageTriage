from dataclasses import dataclass

from app.domain.geo import BBox, LonLat


@dataclass(frozen=True, slots=True)
class PublicConfig:
    """Settings the frontend may see (contracts R9, R11). Never holds a secret."""

    town_name: str
    town_bbox: BBox
    town_center: LonLat
    passcode_required: bool
    voice_enabled: bool
    good_accuracy_m: float
    max_photo_bytes: int
    max_text_length: int
