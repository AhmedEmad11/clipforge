"""Redis / RQ helpers and queue names."""

from functools import lru_cache

from redis import Redis
from rq import Queue

from app.config import get_settings

QUEUE_DEFAULT = "default"
QUEUE_GPU = "gpu"  # reserved for GPU stages (Whisper, face tracking) in later phases


@lru_cache
def get_redis() -> Redis:
    return Redis.from_url(get_settings().redis_url)


def get_queue(name: str = QUEUE_DEFAULT) -> Queue:
    return Queue(name, connection=get_redis())
