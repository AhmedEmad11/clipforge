"""Inbox watcher process: polls the inbox folder and imports stable files (FR-SRC-07)."""

import logging
import signal
import threading
from types import FrameType

from app.adapters.storage import get_storage
from app.config import get_settings
from app.db import get_session_factory
from app.logging import configure_logging
from app.pipeline.stages import get_registry
from app.services.app_settings import effective_settings
from app.services.inbox import InboxService, InboxTracker, ensure_inbox_layout

log = logging.getLogger("clipforge.inbox")


def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level)
    stop = threading.Event()

    def _stop(_signum: int, _frame: FrameType | None) -> None:
        stop.set()

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    ensure_inbox_layout(settings.inbox_dir)
    tracker = InboxTracker()
    factory = get_session_factory()
    storage = get_storage()
    registry = get_registry()
    log.info("watching inbox %s every %ss", settings.inbox_dir, settings.inbox_poll_s)
    while not stop.is_set():
        try:
            with factory() as session:
                InboxService(session, effective_settings(session), storage, registry).scan_once(
                    tracker
                )
        except Exception:
            log.exception("inbox scan failed; will retry")
        stop.wait(settings.inbox_poll_s)
    log.info("inbox watcher stopped")


if __name__ == "__main__":
    main()
