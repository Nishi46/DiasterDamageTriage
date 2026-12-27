"""The Feature 7 factories in `app/api/deps.py` build their managers from settings and the
rules `create_app` loaded."""

from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

from fastapi import Request
from sqlalchemy.orm import Session

from app.api.deps import (
    get_incident_action_manager,
    get_incident_detail_manager,
    get_report_photo_manager,
    get_work_order_reader,
)
from app.config import Settings
from app.domain.incidents import DefaultPriorityScale
from app.managers.incident_action_manager import IncidentActionManager
from app.managers.incident_detail_manager import IncidentDetailManager, NoWorkOrders
from app.managers.merge_manager import SpatialMergeManager
from app.managers.priority_manager import DefaultPriorityManager
from app.managers.report_photo_manager import ReportPhotoManager
from app.media.local import LocalMediaStore
from app.priority.rules import load_rules
from app.repositories.work_order_repository import RepositoryWorkOrderSummaryReader


def _request(settings: Settings) -> tuple[Request, Any]:
    rules = load_rules(settings.priority_rules_path)
    app = SimpleNamespace(state=SimpleNamespace(priority_rules=rules))
    return cast(Request, SimpleNamespace(app=app)), rules


def test_the_work_order_reader_is_the_feature_8_repository(session: Session) -> None:
    assert isinstance(get_work_order_reader(session), RepositoryWorkOrderSummaryReader)


def test_detail_manager_from_settings(session: Session) -> None:
    settings = Settings(_env_file=None, extraction_min_confidence=0.55)

    manager = get_incident_detail_manager(
        session=session,
        settings=settings,
        priority_scale=DefaultPriorityScale(score=90),
        work_orders=NoWorkOrders(),
    )

    assert isinstance(manager, IncidentDetailManager)
    assert manager._min_confidence == 0.55
    assert manager._priority_scale.max_score() == 90


def test_action_manager_uses_the_loaded_rules(session: Session) -> None:
    settings = Settings(_env_file=None, extraction_min_confidence=0.55)
    request, rules = _request(settings)

    manager = get_incident_action_manager(request=request, session=session, settings=settings)

    assert isinstance(manager, IncidentActionManager)
    assert isinstance(manager._merge, SpatialMergeManager)
    priority = manager._priority
    assert isinstance(priority, DefaultPriorityManager)
    assert priority._rules is rules
    assert priority._min_confidence == 0.55
    assert manager._merge._priority is priority


def test_photo_manager_reads_the_media_store(session: Session, tmp_path: Path) -> None:
    media = LocalMediaStore(root=tmp_path, public_base_url="/media")

    manager = get_report_photo_manager(session=session, media=media)

    assert isinstance(manager, ReportPhotoManager)
    assert manager._media is media
