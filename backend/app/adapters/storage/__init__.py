from app.adapters.storage.base import StorageBackend
from app.adapters.storage.local import LocalStorage
from app.config import get_settings


def get_storage() -> StorageBackend:
    return LocalStorage(get_settings().media_dir)


__all__ = ["LocalStorage", "StorageBackend", "get_storage"]
