from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.deps import get_config_manager
from app.api.schemas.config import PublicConfigResponse
from app.managers.config_manager import ConfigManager

router = APIRouter(tags=["config"])


@router.get("/config", response_model=PublicConfigResponse)
def public_config(
    manager: Annotated[ConfigManager, Depends(get_config_manager)],
) -> PublicConfigResponse:
    return PublicConfigResponse.from_config(manager.public_config())
