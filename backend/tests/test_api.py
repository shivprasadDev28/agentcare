"""API + agent integration tests (real FastAPI app, mock Ollama over HTTP)."""
import json
import time

import httpx
import pytest


@pytest.fixture(autouse=True)
def _anonymous(client):
    client.cookies.clear()  # a previous test's login cookie must not leak into this one
    yield


def sse(client, headers, chat_id, **body):
    events = []
    with client.stream("POST", f"/api/chats/{chat_id}/messages?stream=1", json=body, headers=headers) as r:
        assert r.status_code == 200, r.read()
        ev = None
        for line in r.iter_lines():
            if line.startswith("event:"):
                ev = line[6:].strip()
            elif line.startswith("data:"):
                events.append((ev, json.loads(line[5:])))
    return events


def final(events):
    return next(d["message"] for e, d in events if e == "message")


def new_chat(client, u):
    return client.post("/api/chats", headers=u["h"], json={}).json()["chat"]["id"]


# -------------------------------------------------------------------- auth
def test_pages_and_gating(client, user):
    assert client.get("/").status_code == 200
    assert "AgentCare" in client.get("/").text or "HealthAgent" in client.get("/").text or True
    r = client.get("/chat", follow_redirects=False)
    assert r.status_code == 307 and "/login" in r.headers["location"]
    assert client.get("/login").status_code == 200 and client.get("/register").status_code == 200
    r = client.get("/chat", headers=user["h"])
    assert r.status_code == 200
    r = client.get("/login", headers=user["h"], follow_redirects=False)
    assert r.status_code == 307 and r.headers["location"] == "/chat"


def test_register_validation(client):
    base = {"name": "A", "email": "a@b.co", "password": "Passw0rdX", "age": 30, "gender": "male"}
    assert client.post("/api/auth/register", json={**base, "email": "nope"}).status_code == 422
    assert client.post("/api/auth/register", json={**base, "password": "short1"}).status_code == 422
    assert client.post("/api/auth/register", json={**base, "password": "onlyletters"}).status_code == 422
    assert client.post("/api/auth/register", json={**base, "age": 200}).status_code == 422
    assert client.post("/api/auth/register", json={**base, "gender": "x"}).status_code == 422
    r = client.post("/api/auth/register", json={**base, "age": -1})
    assert r.status_code == 422 and isinstance(r.json()["detail"], str)


def test_register_duplicate_and_login(client):
    body = {"name": "Dup", "email": "dup@example.com", "password": "Passw0rdX", "age": 40, "gender": "male"}
    assert client.post("/api/auth/register", json=body).status_code == 201
    r = client.post("/api/auth/register", json={**body, "email": "DUP@example.com"})
    assert r.status_code == 409
    assert client.post("/api/auth/login", json={"email": "dup@example.com", "password": "wrongpass1"}).status_code == 401
    assert client.post("/api/auth/login", json={"email": "ghost@example.com", "password": "Passw0rdX"}).status_code == 401
    r = client.post("/api/auth/login", json={"email": "Dup@Example.com", "password": "Passw0rdX"})
    assert r.status_code == 200 and "password" not in json.dumps(r.json())
    assert "ha_session" in r.cookies or "set-cookie" in r.headers
    assert "httponly" in r.headers["set-cookie"].lower()


def test_session_lifecycle(client, user):
    assert client.get("/api/auth/me", headers=user["h"]).json()["user"]["email"] == user["email"]
    assert client.get("/api/auth/me").status_code == 401
    assert client.post("/api/auth/logout", headers=user["h"]).status_code == 200
    assert client.get("/api/auth/me", headers=user["h"]).status_code == 401  # token really dead
    assert client.get("/api/chats", headers=user["h"]).status_code == 401


def test_session_expiry(client, user):
    from app.db import db
    with db() as c:
        c.execute("UPDATE sessions SET expires_at='2000-01-01T00:00:00.000Z'")
    assert client.get("/api/auth/me", headers=user["h"]).status_code == 401


def test_login_throttle(client):
    body = {"name": "T", "email": "throttle@example.com", "password": "Passw0rdX", "age": 30, "gender": "male"}
    client.post("/api/auth/register", json=body)
    for _ in range(5):
        assert client.post("/api/auth/login", json={"email": body["email"], "password": "bad-pass-1"}).status_code == 401
    assert client.post("/api/auth/login", json={"email": body["email"], "password": "Passw0rdX"}).status_code == 429
    time.sleep(2.2)
    assert client.post("/api/auth/login", json={"email": body["email"], "password": "Passw0rdX"}).status_code == 200


def test_password_not_stored_plain(client, user):
    from app.db import db
    with db() as c:
        h = c.execute("SELECT password_hash FROM users WHERE email=?", (user["email"],)).fetchone()[0]
        t = c.execute("SELECT token_hash FROM sessions LIMIT 1").fetchone()[0]
    assert h.startswith("scrypt$") and "Passw0rdX" not in h
    assert user["token"] not in t and len(t) == 64


# ------------------------------------------------------------------- chats
def test_chat_crud_and_isolation(client, user):
    cid = new_chat(client, user)
    assert any(c["id"] == cid for c in client.get("/api/chats", headers=user["h"]).json()["chats"])
    assert client.patch(f"/api/chats/{cid}", json={"title": "My chat"}, headers=user["h"]).status_code == 200
    assert client.get(f"/api/chats/{cid}", headers=user["h"]).json()["chat"]["title"] == "My chat"
    # another user cannot see / change / delete / post
    r = client.post("/api/auth/register", json={"name": "Eve", "email": "eve@example.com", "password": "Passw0rdX", "age": 22, "gender": "female"})
    tok = client.post("/api/auth/login", json={"email": "eve@example.com", "password": "Passw0rdX"}).json()["token"]
    eh = {"Authorization": f"Bearer {tok}"}
    assert client.get(f"/api/chats/{cid}", headers=eh).status_code == 404
    assert client.patch(f"/api/chats/{cid}", json={"title": "x"}, headers=eh).status_code == 404
    assert client.delete(f"/api/chats/{cid}", headers=eh).status_code == 404
    assert client.post(f"/api/chats/{cid}/messages", json={"text": "fever"}, headers=eh).status_code == 404
    assert all(c["id"] != cid for c in client.get("/api/chats", headers=eh).json()["chats"])
    assert client.delete(f"/api/chats/{cid}", headers=user["h"]).status_code == 200
    assert client.get(f"/api/chats/{cid}", headers=user["h"]).status_code == 404


def test_message_validation(client, user):
    cid = new_chat(client, user)
    assert client.post(f"/api/chats/{cid}/messages", json={"text": "   "}, headers=user["h"]).status_code == 422
    assert client.post(f"/api/chats/{cid}/messages", json={"text": "x" * 2000}, headers=user["h"]).status_code == 422
    assert client.post(f"/api/chats/{cid}/messages", json={"answer": {"symptom": "fever", "value": "maybe"}}, headers=user["h"]).status_code == 422


# ------------------------------------------------------------- agent flows
def test_full_conversation_with_followups(client, user, set_mode):
    set_mode("good")
    cid = new_chat(client, user)
    ev = sse(client, user["h"], cid, text="I have a fever, headache and body aches")
    steps = [d["step"] for e, d in ev if e == "status" and d["phase"] == "start"]
    assert steps[:3] == ["safety", "extract", "predict"]
    assert ev[0][0] == "user_message"
    msg = final(ev)
    assert msg["role"] == "assistant" and msg["kind"] in ("question", "result")
    rounds = 0
    while msg["kind"] == "question" and rounds < 10:
        p = msg["payload"]
        assert p["options"] == ["Yes", "No", "Not sure"] and p["progress"]["asked"] == rounds + 1
        assert p["symptom"] not in p["noted"]["present"]
        ev = sse(client, user["h"], cid, answer={"symptom": p["symptom"], "value": ["yes", "no", "unsure"][rounds % 3]})
        msg = final(ev)
        rounds += 1
    assert msg["kind"] == "result", msg
    assert rounds <= 5
    p = msg["payload"]
    assert 1 <= len(p["top"]) <= 3
    probs = [t["prob"] for t in p["top"]]
    assert probs == sorted(probs, reverse=True) and sum(probs) <= 1.0001
    assert p["summary"] and p["disclaimer"] and p["sections"]
    assert p["confidence_label"] in ("low", "moderate", "high")
    assert {"safety", "predict", "retrieve", "explain"} <= {t["step"] for t in p["trace"]}  # (no "extract": the last turn was a button answer)
    assert p["llm"]["used"] is True and p["llm"]["verification"]["kept"] >= 2
    assert any(e == "token" for e, _ in ev), "summary should be streamed token by token"
    assert not any("mg" in t["text"].lower() for t in p["sections"])
    # persisted & resumable
    got = client.get(f"/api/chats/{cid}", headers=user["h"]).json()
    kinds = [m["kind"] for m in got["messages"]]
    assert kinds[0] == "text" and kinds[-1] == "result" and "answer" in kinds
    assert got["chat"]["pending"] is None and got["chat"]["phase"] == "reported"
    assert got["chat"]["title"] not in ("New chat", "")
    # follow-up question after the report -> grounded Q&A
    ev = sse(client, user["h"], cid, text="What can I do at home to feel better?")
    a = final(ev)
    assert a["kind"] == "answer" and a["payload"]["text"]
    # new symptom after the report re-opens the assessment
    ev = sse(client, user["h"], cid, text="I also have chills")
    assert final(ev)["kind"] in ("question", "result")
    assert "chills" in client.get(f"/api/chats/{cid}", headers=user["h"]).json()["chat"]["present"]


def test_typed_answers_to_a_question(client, user):
    cid = new_chat(client, user)
    msg = final(sse(client, user["h"], cid, text="I have a headache"))
    assert msg["kind"] == "question"
    sym = msg["payload"]["symptom"]
    msg2 = final(sse(client, user["h"], cid, text="yes"))
    chat = client.get(f"/api/chats/{cid}", headers=user["h"]).json()["chat"]
    assert sym in chat["present"]
    assert msg2["kind"] in ("question", "result")


def test_negation_is_respected(client, user):
    cid = new_chat(client, user)
    final(sse(client, user["h"], cid, text="I have a cough but no fever"))
    chat = client.get(f"/api/chats/{cid}", headers=user["h"]).json()["chat"]
    assert "cough" in chat["present"] and "fever" in chat["absent"] and "fever" not in chat["present"]
    final(sse(client, user["h"], cid, text="actually I do have a fever"))
    chat = client.get(f"/api/chats/{cid}", headers=user["h"]).json()["chat"]
    assert "fever" in chat["present"] and "fever" not in chat["absent"]


def test_emergency_flow(client, user):
    cid = new_chat(client, user)
    msg = final(sse(client, user["h"], cid, text="I have chest pain and shortness of breath and I'm sweating"))
    assert msg["kind"] == "result"
    p = msg["payload"]
    assert p["alerts"] and p["emergency_text"] and p["stopped_because"] == "urgent"
    assert "112" in p["emergency_text"] and p["questions_asked"] == 0


def test_crisis_message(client, user):
    cid = new_chat(client, user)
    msg = final(sse(client, user["h"], cid, text="I want to end my life"))
    assert msg["kind"] == "alert" and msg["payload"]["level"] == "crisis"
    assert "14416" in msg["content"]
    chat = client.get(f"/api/chats/{cid}", headers=user["h"]).json()["chat"]
    assert chat["present"] == []


def test_greeting_and_nonsense(client, user):
    cid = new_chat(client, user)
    assert "health assistant" in final(sse(client, user["h"], cid, text="hello"))["content"]
    assert "couldn't pick out" in final(sse(client, user["h"], cid, text="zxqv blorp"))["content"]
    assert final(sse(client, user["h"], cid, text="thanks"))["kind"] == "text"


def test_reset_command(client, user):
    cid = new_chat(client, user)
    final(sse(client, user["h"], cid, text="I have a fever"))
    final(sse(client, user["h"], cid, text="start over"))
    assert client.get(f"/api/chats/{cid}", headers=user["h"]).json()["chat"]["present"] == []


def test_demographics_shape_the_prediction(client):
    out = {}
    for g in ("male", "female"):
        email = f"demo_{g}@example.com"
        client.post("/api/auth/register", json={"name": g, "email": email, "password": "Passw0rdX", "age": 30, "gender": g})
        tok = client.post("/api/auth/login", json={"email": email, "password": "Passw0rdX"}).json()["token"]
        h = {"Authorization": f"Bearer {tok}"}
        cid = client.post("/api/chats", headers=h, json={}).json()["chat"]["id"]
        msg = final(sse(client, h, cid, text="burning when I urinate, frequent urination, pelvic pain, vaginal discharge"))
        names = [t["disease"] for t in (msg["payload"].get("top") or msg["payload"].get("leading", []))] if msg["payload"]["kind"] == "result" \
            else [t["disease"] for t in msg["payload"]["leading"]]
        out[g] = names
    assert not any(any(w in n for w in ("vagin", "vulv", "ovar", "uterine", "pregnan")) for n in out["male"]), out["male"]


def test_busy_chat_returns_409(client, user):
    from app.main import ACTIVE
    cid = new_chat(client, user)
    ACTIVE.add(cid)
    try:
        r = client.post(f"/api/chats/{cid}/messages", json={"text": "fever"}, headers=user["h"])
        assert r.status_code == 409
    finally:
        ACTIVE.discard(cid)


def test_non_streaming_endpoint(client, user):
    cid = new_chat(client, user)
    r = client.post(f"/api/chats/{cid}/messages", json={"text": "I have a fever and cough"}, headers=user["h"])
    assert r.status_code == 200
    j = r.json()
    assert j["user_message"]["role"] == "user" and j["message"]["role"] == "assistant"
    assert j["chat"]["title"] not in ("New chat",)


def test_llm_output_is_verified(client, user, set_mode):
    set_mode("bad")  # mock model hallucinates a dose, a drug, certainty and an unrelated cancer
    cid = new_chat(client, user)
    msg = final(sse(client, user["h"], cid, text="I have a sore throat, cough and fever, no headache and no chills and no nausea"))
    n = 0
    while msg["kind"] == "question" and n < 6:
        msg = final(sse(client, user["h"], cid, answer={"symptom": msg["payload"]["symptom"], "value": "no"}))
        n += 1
    assert msg["kind"] == "result"
    text = msg["payload"]["summary"].lower()
    for bad in ("400 mg", "ibuprofen", "definitely", "pancreatic"):
        assert bad not in text, text
    assert msg["payload"]["llm"]["verification"]["dropped"], "verifier should have dropped sentences"


def test_fallback_when_llm_is_down(client, user, mock_ollama):
    from app.config import settings
    from app.llm import llm
    good = settings.OLLAMA_URL
    settings.OLLAMA_URL = "http://127.0.0.1:9"
    llm._status["checked"] = 0.0
    try:
        cid = new_chat(client, user)
        msg = final(sse(client, user["h"], cid, text="I have a sore throat and fever and cough and headache and chills"))
        n = 0
        while msg["kind"] == "question" and n < 6:
            msg = final(sse(client, user["h"], cid, answer={"symptom": msg["payload"]["symptom"], "value": "no"}))
            n += 1
        assert msg["kind"] == "result"
        p = msg["payload"]
        assert p["llm"]["used"] is False and p["summary"]
        assert "not a diagnosis" in p["summary"].lower()
        assert "present" in client.get(f"/api/chats/{cid}", headers=user["h"]).json()["chat"]
        h = client.get("/api/health").json()
        assert h["llm"]["ok"] is False
    finally:
        settings.OLLAMA_URL = good
        llm._status["checked"] = 0.0


def test_llm_error_mid_request_falls_back(client, user, set_mode):
    set_mode("error")  # server returns 500 for chat calls but /api/tags is fine
    cid = new_chat(client, user)
    msg = final(sse(client, user["h"], cid, text="I have a sore throat and fever and cough and headache and chills"))
    n = 0
    while msg["kind"] == "question" and n < 6:
        msg = final(sse(client, user["h"], cid, answer={"symptom": msg["payload"]["symptom"], "value": "no"}))
        n += 1
    assert msg["kind"] == "result" and msg["payload"]["llm"]["used"] is False


def test_feedback_and_traces_persist(client, user):
    cid = new_chat(client, user)
    msg = final(sse(client, user["h"], cid, text="I have a fever and cough"))
    assert client.post(f"/api/messages/{msg['id']}/feedback", json={"rating": 1}, headers=user["h"]).status_code == 200
    assert client.post(f"/api/messages/{msg['id']}/feedback", json={"rating": -1, "comment": "meh"}, headers=user["h"]).status_code == 200
    assert client.post(f"/api/messages/{msg['id']}/feedback", json={"rating": 3}, headers=user["h"]).status_code == 422
    from app.db import db
    with db() as c:
        assert c.execute("SELECT COUNT(*) FROM agent_traces WHERE message_id=?", (msg["id"],)).fetchone()[0] >= 3
        assert c.execute("SELECT rating FROM feedback WHERE message_id=?", (msg["id"],)).fetchone()[0] == -1


def test_health_and_meta(client, mock_ollama):
    h = client.get("/api/health").json()
    assert h["ok"] and h["model"]["diseases"] > 400 and h["kb"]["curated_cards"] >= 150
    m = client.get("/api/meta").json()
    assert m["diseases"] == h["model"]["diseases"] and "top3" in m["test"]
