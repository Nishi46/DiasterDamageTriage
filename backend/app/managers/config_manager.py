from app.config import Settings
from app.domain.intake import MAX_TEXT_LENGTH
from app.domain.public_config import PublicConfig


class ConfigManager:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def public_config(self) -> PublicConfig:
        s = self._settings
        return PublicConfig(
            town_name=s.town_name,
            town_bbox=s.town_bbox,
            town_center=s.town_center,
            passcode_required=s.intake_passcode is not None,
            voice_enabled=s.voice_enabled,
            good_accuracy_m=s.intake_good_accuracy_m,
            max_photo_bytes=s.max_photo_bytes,
            max_text_length=MAX_TEXT_LENGTH,
        )
