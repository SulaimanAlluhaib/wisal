import os
import tempfile

import pytest

os.environ["DATABASE_PATH"] = os.path.join(tempfile.mkdtemp(prefix="wisal-test-"), "t.sqlite")
os.environ["TODAY"] = "2026-12-06"
os.environ["LIVEKIT_URL"] = ""
os.environ["SERVICE_TOKEN"] = "dev-service-token-change-me"  # tests never use the real .env token


@pytest.fixture()
def world():
    from backend import seed

    return seed.build(6)
