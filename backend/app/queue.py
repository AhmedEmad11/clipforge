"""Redis / RQ helpers and queue names."""

import logging
from functools import lru_cache

from redis import Redis
from rq import Queue
from rq.command import send_stop_job_command
from rq.exceptions import NoSuchJobError
from rq.job import Job

from app.config import get_settings

log = logging.getLogger(__name__)

QUEUE_DEFAULT = "default"
QUEUE_GPU = "gpu"  # GPU stages: Whisper, highlight detection
QUEUE_RENDER = "render"  # clip rendering (ffmpeg + face detection), ADR 0008


@lru_cache
def get_redis() -> Redis:
    return Redis.from_url(get_settings().redis_url)


def get_queue(name: str = QUEUE_DEFAULT) -> Queue:
    return Queue(get_settings().queue_prefix + name, connection=get_redis())


def _status(job: Job) -> str:
    status = job.get_status()
    return str(getattr(status, "value", status))


_LIVE_STATES = {"queued", "started", "scheduled", "deferred"}


def rq_job_is_alive(job_id: str | None) -> bool:
    """True when RQ still knows the job and it is waiting or executing."""
    if not job_id:
        return False
    try:
        job = Job.fetch(job_id, connection=get_redis())
        return _status(job) in _LIVE_STATES
    except NoSuchJobError:
        return False


def discard_rq_job(job_id: str | None) -> None:
    """Stop (if executing) or remove (if waiting) a job. Best effort, never raises."""
    if not job_id:
        return
    try:
        job = Job.fetch(job_id, connection=get_redis())
    except NoSuchJobError:
        return
    try:
        if _status(job) == "started":
            send_stop_job_command(get_redis(), job_id)
        else:
            job.delete(remove_from_queue=True)
    except Exception:  # noqa: BLE001 - cleanup must not block deleting a source
        log.warning("could not discard RQ job %s", job_id, exc_info=True)
