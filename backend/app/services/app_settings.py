"""Runtime settings layered over the environment (FR-SET-01, ADR 0010).

`effective_settings()` returns a fresh copy of the cached environment Settings with the
owner's overrides applied. It is called when a job starts (never at import), so the next job
sees a change without restarting a worker. The cached `get_settings()` object is never mutated.
"""

import logging
from pathlib import Path
from typing import Any

from pydantic import BaseModel
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.core.enums import SourceLanguage
from app.core.runtime_settings import (
    SPEC_BY_KEY,
    SPECS,
    SettingsValidationError,
    coerce_value,
    validate_values,
)
from app.db import get_session_factory
from app.models.app_setting import AppSetting
from app.services.errors import InvalidRequestError

log = logging.getLogger(__name__)


def load_overrides(session: Session) -> dict[str, Any]:
    """Stored overrides that are still valid. Bad or unknown rows are ignored with a warning."""
    out: dict[str, Any] = {}
    for row in session.scalars(select(AppSetting)):
        try:
            out[row.key] = coerce_value(row.key, row.value)
        except ValueError as exc:
            log.warning("ignoring stored setting %s: %s", row.key, exc)
    return out


def apply_overrides(base: Settings, overrides: dict[str, Any]) -> Settings:
    update = dict(overrides)
    if "default_language" in update:
        update["default_language"] = SourceLanguage(update["default_language"])
    return base.model_copy(update=update)


def effective_settings(session: Session | None = None) -> Settings:
    """Environment settings plus overrides. Without a session, opens a short one.

    If the database cannot be read (down, or migration 0009 not applied yet) the environment
    settings are returned so a worker keeps running; the problem is logged."""
    base = get_settings()
    try:
        if session is not None:
            return apply_overrides(base, load_overrides(session))
        with get_session_factory()() as own:
            return apply_overrides(base, load_overrides(own))
    except Exception:  # noqa: BLE001 - never block a job on the settings table
        log.warning("could not read runtime settings; using environment defaults", exc_info=True)
        return base


# --- API view ----------------------------------------------------------------------------------


class SettingItem(BaseModel):
    key: str
    group: str
    label: str
    help: str
    kind: str
    choices: list[str]
    minimum: float | None
    maximum: float | None
    note: str | None
    value: Any
    default: Any
    overridden: bool


class ModelsCached(BaseModel):
    whisper_dir: str
    whisper: list[str]


class SettingsView(BaseModel):
    settings: list[SettingItem]
    models_cached: ModelsCached
    warnings: list[str]


def _plain(value: Any) -> Any:
    return value.value if isinstance(value, SourceLanguage) else value


_WHISPER_SIZES = {
    "tiny": "about 75 MB",
    "base": "about 145 MB",
    "small": "about 480 MB",
    "medium": "about 1.5 GB",
    "large-v3-turbo": "about 1.6 GB",
    "large-v3": "about 3.1 GB",
}


def _model_size(name: str) -> str:
    return _WHISPER_SIZES.get(name, "size unknown")


def cached_whisper_models(models_dir: str) -> list[str]:
    """Whisper models already downloaded under models_dir/whisper (Hugging Face cache layout)."""
    root = Path(models_dir) / "whisper"
    found: set[str] = set()
    try:
        entries = list(root.glob("models--*--faster-whisper-*"))
    except OSError:
        return []
    for entry in entries:
        name = entry.name.split("faster-whisper-", 1)[-1]
        if any(entry.glob("snapshots/*/model.bin")):
            found.add(name)
    return sorted(found)


class AppSettingsService:
    def __init__(self, session: Session) -> None:
        self.session = session

    def view(self) -> SettingsView:
        base = get_settings()
        overrides = load_overrides(self.session)
        effective = apply_overrides(base, overrides)
        items = [
            SettingItem(
                key=s.key,
                group=s.group,
                label=s.label,
                help=s.help,
                kind=s.kind,
                choices=list(s.choices),
                minimum=s.minimum,
                maximum=s.maximum,
                note=s.note,
                value=_plain(getattr(effective, s.key)),
                default=_plain(getattr(base, s.key)),
                overridden=s.key in overrides and _plain(getattr(base, s.key)) != overrides[s.key],
            )
            for s in SPECS
        ]
        cached = cached_whisper_models(effective.models_dir)
        warnings: list[str] = []
        # The GPU model is used unless the device is forced to CPU; the CPU model only runs without
        # a GPU (or when forced), so a missing CPU model is just a note, not a pending download.
        gpu_name, cpu_name = effective.whisper_model, effective.whisper_cpu_model
        if effective.whisper_device != "cpu" and gpu_name not in cached:
            warnings.append(
                f"Whisper model '{gpu_name}' is not downloaded yet. It downloads on the next "
                f"transcription ({_model_size(gpu_name)}) and needs internet."
            )
        if cpu_name not in cached:
            when = (
                "on the next transcription"
                if effective.whisper_device == "cpu"
                else "only if a transcription runs without a GPU"
            )
            warnings.append(
                f"CPU fallback Whisper model '{cpu_name}' is not downloaded yet. It downloads "
                f"{when} ({_model_size(cpu_name)}) and needs internet."
            )
        return SettingsView(
            settings=items,
            models_cached=ModelsCached(
                whisper_dir=f"{effective.models_dir}/whisper", whisper=cached
            ),
            warnings=warnings,
        )

    def patch(self, changes: dict[str, Any]) -> SettingsView:
        if not changes:
            raise InvalidRequestError("Send at least one setting to change.")
        base = get_settings()
        effective = apply_overrides(base, load_overrides(self.session))
        current = {s.key: _plain(getattr(effective, s.key)) for s in SPECS}
        try:
            clean = validate_values(changes, current)
        except SettingsValidationError as exc:
            err = InvalidRequestError(
                "Settings were not saved: "
                + "; ".join(f"{k}: {v}" for k, v in exc.problems.items())
            )
            err.extra = {"errors": exc.problems}
            raise err from exc
        for key, value in clean.items():
            row = self.session.get(AppSetting, key)
            if _plain(getattr(base, key)) == value:
                if row is not None:  # back to the default: drop the override
                    self.session.delete(row)
                continue
            if row is None:
                self.session.add(AppSetting(key=key, value=value))
            else:
                row.value = value
        self.session.commit()
        return self.view()

    def reset(self, key: str | None) -> SettingsView:
        if key is not None and key not in SPEC_BY_KEY:
            raise InvalidRequestError(
                f"Unknown setting '{key}'. Use one of: {', '.join(SPEC_BY_KEY)}."
            )
        stmt = delete(AppSetting)
        if key is not None:
            stmt = stmt.where(AppSetting.key == key)
        self.session.execute(stmt)
        self.session.commit()
        return self.view()
