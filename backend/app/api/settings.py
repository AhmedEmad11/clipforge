from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.services.app_settings import AppSettingsService, SettingsView

router = APIRouter(tags=["settings"])


def _service(session: Annotated[Session, Depends(get_session)]) -> AppSettingsService:
    return AppSettingsService(session)


ServiceDep = Annotated[AppSettingsService, Depends(_service)]


class SettingsPatch(BaseModel):
    values: dict[str, Any]


class SettingsReset(BaseModel):
    key: str | None = None  # omit to reset every setting


@router.get("/settings", response_model=SettingsView)
def get_settings_view(service: ServiceDep) -> SettingsView:
    """Effective values, env defaults and which ones the owner overrode (FR-SET-01)."""
    return service.view()


@router.patch("/settings", response_model=SettingsView)
def patch_settings(body: SettingsPatch, service: ServiceDep) -> SettingsView:
    """Change one or more settings. All-or-nothing: any invalid value saves nothing (422)."""
    return service.patch(body.values)


@router.post("/settings/reset", response_model=SettingsView)
def reset_settings(
    service: ServiceDep, body: Annotated[SettingsReset | None, Body()] = None
) -> SettingsView:
    """Drop the override of one key, or of all keys, going back to the environment default."""
    return service.reset(body.key if body else None)
