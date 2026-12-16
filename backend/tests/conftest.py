import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
import pytest

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
_tmp = tempfile.mkdtemp(prefix="ha_test_")
os.environ["HA_DB_PATH"] = os.path.join(_tmp, "test.db")
os.environ["OLLAMA_URL"] = "http://127.0.0.1:11999"
os.environ["HA_LOGIN_LOCK_SECONDS"] = "2"


@pytest.fixture(scope="session")
def mock_ollama():
    proc = subprocess.Popen([sys.executable, str(BACKEND / "tests" / "mock_ollama.py"), "--port", "11999"])
    for _ in range(50):
        try:
            httpx.get("http://127.0.0.1:11999/api/tags", timeout=0.5)
            break
        except Exception:
            time.sleep(0.2)
    else:
        proc.kill()
        raise RuntimeError("mock ollama did not start")
    yield "http://127.0.0.1:11999"
    proc.kill()


@pytest.fixture(scope="session")
def client(mock_ollama):
    from fastapi.testclient import TestClient
    from app.main import app
    with TestClient(app) as c:
        yield c


@pytest.fixture()
def set_mode(mock_ollama):
    def _set(mode):
        httpx.post(mock_ollama + "/_mode", json={"mode": mode})
        from app.llm import llm
        llm._status["checked"] = 0.0
    yield _set
    httpx.post(mock_ollama + "/_mode", json={"mode": "good"})


_counter = {"n": 0}


@pytest.fixture()
def user(client):
    """A freshly registered and logged-in user (returns dict with token + headers)."""
    _counter["n"] += 1
    email = f"user{_counter['n']}@example.com"
    r = client.post("/api/auth/register", json={"name": "Test User", "email": email, "password": "Passw0rdX", "age": 34, "gender": "female"})
    assert r.status_code == 201, r.text
    r = client.post("/api/auth/login", json={"email": email, "password": "Passw0rdX"})
    assert r.status_code == 200, r.text
    tok = r.json()["token"]
    client.cookies.clear()  # tests authenticate explicitly with the Bearer header, so the jar must stay anonymous
    return {"email": email, "token": tok, "h": {"Authorization": f"Bearer {tok}"}, "info": r.json()["user"]}
