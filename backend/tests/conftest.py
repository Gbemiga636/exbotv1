import os

os.environ.setdefault("EXBOT_SECRET_KEY", "test-secret-key-not-for-production")
os.environ.setdefault("EXBOT_ALLOW_LIVE", "false")
os.environ.setdefault("EXBOT_ENABLE_STREAMS", "false")
os.environ.setdefault("EXBOT_OFFLINE", "1")
os.environ.setdefault("DATABASE_URL", "sqlite:///./data/pytest-placeholder.db")

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(tmp_path):
    url = "sqlite:///" + (tmp_path / "exbot.db").as_posix()
    os.environ["DATABASE_URL"] = url
    os.environ["EXBOT_ALLOW_LIVE"] = "false"
    os.environ["EXBOT_OFFLINE"] = "1"
    os.environ["EXBOT_ENABLE_STREAMS"] = "false"
    from app.config import reset_settings_cache
    from app.database import init_db, reset_engine

    reset_settings_cache()
    reset_engine(url)
    init_db()
    from app.api.deps import _HITS

    _HITS.clear()
    from app.main import create_app

    with TestClient(create_app()) as test_client:
        yield test_client


@pytest.fixture()
def auth(client):
    response = client.post("/api/auth/register", json={"email": "trader@exbot.test", "password": "correct-horse"})
    assert response.status_code == 200, response.text
    payload = response.json()
    client.headers.update({"Authorization": f"Bearer {payload['token']}"})
    return payload
