import os

import pytest

from app.config import Settings


@pytest.fixture
def database_url() -> str:
    return os.environ.get("CLIPFORGE_TEST_DATABASE_URL") or Settings().database_url


@pytest.fixture
def redis_url() -> str:
    return os.environ.get("CLIPFORGE_TEST_REDIS_URL") or Settings().redis_url
