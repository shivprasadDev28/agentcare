"""HealthAgent backend (FastAPI)."""
from __future__ import annotations

import asyncio
import json
import logging
import sqlite3
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal, Optional

import numpy as np
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import auth, chatstore
from .agents.extractor import SymptomMatcher
from .agents.orchestrator import Services, run_turn
from .config import ROOT, settings
from .db import db, init_db, purge_expired_sessions
from .llm import llm
from .ml.engine import Engine
from .rag.retriever import KnowledgeBase

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("healthagent")

SERVICES: Optional[Services] = None
ACTIVE: set[int] = set()  # chat ids currently being processed


def load_services() -> Services:
    engine = Engine(settings.ARTIFACT_DIR)
    kb = KnowledgeBase(settings.KB_DIR, engine)
    freq = engine.train_counts.astype(np.float64) @ engine.p1.astype(np.float64)
    common = [engine.symptoms[i] for i in np.argsort(-freq)]
    matcher = SymptomMatcher(engine.symptoms, common, settings.KB_DIR / "synonyms.json")
    return Services(engine=engine, kb=kb, matcher=matcher)


@asynccontextmanager
async def lifespan(app: FastAPI):
    global SERVICES
    init_db()
    purge_expired_sessions()
    SERVICES = await asyncio.get_running_loop().run_in_executor(None, load_services)
    log.info("engine ready: %d diseases, %d symptoms; KB %s", SERVICES.engine.K, SERVICES.engine.F, SERVICES.kb.stats())
    warm = asyncio.create_task(llm.warmup())
    yield
    warm.cancel()
    await llm.close()


app = FastAPI(title="HealthAgent", version="1.0.0", lifespan=lifespan)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    resp = await call_next(request)
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "DENY")
    resp.headers.setdefault("Referrer-Policy", "same-origin")
    if request.url.path.startswith("/api/"):
        resp.headers.setdefault("Cache-Control", "no-store")
    return resp


@app.exception_handler(RequestValidationError)
async def validation_handler(request: Request, exc: RequestValidationError):
    err = exc.errors()[0] if exc.errors() else {}
    loc = ".".join(str(x) for x in err.get("loc", []) if x not in ("body",))
    msg = str(err.get("msg", "Invalid input")).replace("Value error, ", "")
    return JSONResponse(status_code=422, content={"detail": f"{loc}: {msg}" if loc else msg})


# ============================================================ public pages
WEB = settings.WEB_DIR
app.mount("/static", StaticFiles(directory=WEB / "static"), name="static")


def _page(name: str) -> FileResponse:
    return FileResponse(WEB / name, headers={"Cache-Control": "no-cache"})


def _logged_in(request: Request) -> bool:
    return auth.user_from_token(auth.extract_token(request)) is not None


@app.get("/", include_in_schema=False)
async def landing():
    return _page("landing.html")


@app.get("/login", include_in_schema=False)
async def login_page(request: Request):
    return RedirectResponse("/chat") if _logged_in(request) else _page("login.html")


@app.get("/register", include_in_schema=False)
async def register_page(request: Request):
    return RedirectResponse("/chat") if _logged_in(request) else _page("register.html")


@app.get("/chat", include_in_schema=False)
async def chat_page(request: Request):
    return _page("chat.html") if _logged_in(request) else RedirectResponse("/login?next=/chat")


# ================================================================== health
@app.get("/api/health")
async def health():
    return {"ok": SERVICES is not None, "llm": await llm.health(), "kb": SERVICES.kb.stats() if SERVICES else None,
            "model": {"diseases": SERVICES.engine.K, "symptoms": SERVICES.engine.F} if SERVICES else None}


@app.get("/api/meta")
async def meta():
    m = SERVICES.engine.meta
    return {"diseases": m["n_classes"], "symptoms": m["n_features"], "models": m["model_names"],
            "ensemble_weights": m["ensemble_weights"], "test": m.get("test_summary"),
            "test_partial_3": m.get("test_summary_partial_3"), "data": {
                k: m["data"].get(k) for k in ("rows_raw", "rows_used", "diseases_raw", "rows_sharing_vector_with_other_disease")},
            "kb": SERVICES.kb.stats(), "llm_model": settings.OLLAMA_MODEL}


# ===================================================================== auth
def _set_cookie(resp: Response, token: str) -> None:
    resp.set_cookie(settings.COOKIE_NAME, token, max_age=settings.SESSION_DAYS * 86400, httponly=True,
                    samesite="lax", secure=settings.COOKIE_SECURE, path="/")


@app.post("/api/auth/register", status_code=201)
async def register(body: auth.RegisterIn):
    try:
        with db() as c:
            cur = c.execute("INSERT INTO users(name,email,password_hash,age,gender) VALUES (?,?,?,?,?)",
                            (body.name, body.email, auth.hash_password(body.password), body.age, body.gender))
            uid = cur.lastrowid
    except sqlite3.IntegrityError:
        raise HTTPException(409, "An account with this email already exists. Try signing in.")
    return {"id": uid, "message": "Account created. You can now sign in."}


@app.post("/api/auth/login")
async def login(body: auth.LoginIn, request: Request, response: Response):
    email = body.email.strip().lower()
    key = f"{email}|{request.client.host if request.client else ''}"
    auth.check_throttle(key)
    with db() as c:
        row = c.execute("SELECT id,name,email,age,gender,password_hash FROM users WHERE email=?", (email,)).fetchone()
    ok = auth.verify_password(body.password, row["password_hash"] if row else auth._DUMMY)
    if not row or not ok:
        auth.record_fail(key)
        raise HTTPException(401, "Incorrect email or password.")
    auth.clear_fails(key)
    token = auth.create_session(row["id"], request.headers.get("user-agent", ""))
    user = {k: row[k] for k in ("id", "name", "email", "age", "gender")}
    resp = JSONResponse({"user": user, "token": token})
    _set_cookie(resp, token)
    return resp


@app.post("/api/auth/logout")
async def logout(request: Request):
    token = auth.extract_token(request)
    if token:
        auth.delete_session(token)
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(settings.COOKIE_NAME, path="/")
    return resp


@app.get("/api/auth/me")
async def me(user: dict = auth.CurrentUser):
    return {"user": user}


class ProfileIn(BaseModel):
    age: Optional[int] = Field(default=None, ge=0, le=120)
    gender: Optional[auth.Gender] = None


@app.patch("/api/auth/me")
async def update_me(body: ProfileIn, user: dict = auth.CurrentUser):
    age = body.age if body.age is not None else user["age"]
    gender = body.gender or user["gender"]
    with db() as c:
        c.execute("UPDATE users SET age=?, gender=? WHERE id=?", (age, gender, user["id"]))
    return {"user": {**user, "age": age, "gender": gender}}


# ===================================================================== chats
class ChatCreate(BaseModel):
    title: str = Field(default="New chat", max_length=80)


class ChatRename(BaseModel):
    title: str = Field(min_length=1, max_length=80)


class AnswerIn(BaseModel):
    symptom: str = Field(max_length=120)
    value: Literal["yes", "no", "unsure"]


class MessageIn(BaseModel):
    text: str = Field(default="", max_length=settings.MAX_MESSAGE_CHARS)
    answer: Optional[AnswerIn] = None


class FeedbackIn(BaseModel):
    rating: Literal[-1, 1]
    comment: Optional[str] = Field(default=None, max_length=500)


@app.get("/api/chats")
async def chats(user: dict = auth.CurrentUser):
    return {"chats": chatstore.list_chats(user["id"])}


@app.post("/api/chats", status_code=201)
async def new_chat(body: ChatCreate | None = None, user: dict = auth.CurrentUser):
    return {"chat": chatstore.create_chat(user["id"], (body.title if body else "New chat") or "New chat")}


def _chat_view(chat: dict) -> dict:
    st = chat["state"]
    return {"id": chat["id"], "title": chat["title"], "created_at": chat["created_at"], "updated_at": chat["updated_at"],
            "pending": st.get("pending"), "phase": st.get("phase"), "present": st.get("present", []),
            "absent": st.get("absent", []), "busy": chat["id"] in ACTIVE}


@app.get("/api/chats/{chat_id}")
async def get_chat(chat_id: int, user: dict = auth.CurrentUser):
    chat = chatstore.get_chat(user["id"], chat_id)
    if not chat:
        raise HTTPException(404, "Chat not found.")
    return {"chat": _chat_view(chat), "messages": chatstore.list_messages(chat_id)}


@app.patch("/api/chats/{chat_id}")
async def rename(chat_id: int, body: ChatRename, user: dict = auth.CurrentUser):
    if not chatstore.rename_chat(user["id"], chat_id, body.title):
        raise HTTPException(404, "Chat not found.")
    return {"ok": True}


@app.delete("/api/chats/{chat_id}")
async def remove(chat_id: int, user: dict = auth.CurrentUser):
    if chat_id in ACTIVE:
        raise HTTPException(409, "This chat is still being processed. Try again in a moment.")
    if not chatstore.delete_chat(user["id"], chat_id):
        raise HTTPException(404, "Chat not found.")
    return {"ok": True}


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


@app.post("/api/chats/{chat_id}/messages")
async def post_message(chat_id: int, body: MessageIn, request: Request, stream: int = 0, user: dict = auth.CurrentUser):
    chat = chatstore.get_chat(user["id"], chat_id)
    if not chat:
        raise HTTPException(404, "Chat not found.")
    text = body.text.strip()
    if not text and not body.answer:
        raise HTTPException(422, "Type a message first.")
    if chat_id in ACTIVE:
        raise HTTPException(409, "I'm still working on your previous message. Please wait a moment.")

    label = {"yes": "Yes", "no": "No", "unsure": "Not sure"}
    user_msg = chatstore.add_message(
        chat_id, "user", text or label[body.answer.value], "answer" if body.answer else "text",
        {"answer": body.answer.model_dump()} if body.answer else None)

    queue: asyncio.Queue = asyncio.Queue()

    async def emit(event: str, data: dict) -> None:
        await queue.put((event, data))

    ACTIVE.add(chat_id)

    async def runner() -> None:
        try:
            msg, state, title, rows = await run_turn(
                SERVICES, user, chat, text, body.answer.model_dump() if body.answer else None, emit)
            saved = chatstore.add_message(chat_id, "assistant", msg["content"], msg["kind"], msg["payload"])
            chatstore.save_state(chat_id, state, title)
            if rows:
                chatstore.add_traces(saved["id"], rows)
            await emit("message", {"message": saved, "chat": {"id": chat_id, "title": title or chat["title"],
                                                               "pending": state.get("pending")}})
        except Exception:  # never leave the client hanging
            log.exception("turn failed")
            saved = chatstore.add_message(
                chat_id, "assistant",
                "Something went wrong while I was working on that. Please try sending your message again.", "error", None)
            await emit("message", {"message": saved, "chat": {"id": chat_id, "title": chat["title"], "pending": chat["state"].get("pending")}})
        finally:
            ACTIVE.discard(chat_id)
            await emit("done", {})

    task = asyncio.create_task(runner())
    wants_stream = stream == 1 or "text/event-stream" in request.headers.get("accept", "")

    if not wants_stream:
        await task
        events = []
        while not queue.empty():
            events.append(queue.get_nowait())
        final = next((d for e, d in events if e == "message"), None)
        return {"user_message": user_msg, **(final or {})}

    async def gen():
        yield _sse("user_message", {"message": user_msg})
        while True:
            try:
                event, data = await asyncio.wait_for(queue.get(), timeout=15)
            except asyncio.TimeoutError:
                yield ": ping\n\n"
                continue
            yield _sse(event, data)
            if event == "done":
                break

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no", "Connection": "keep-alive"})


@app.post("/api/messages/{message_id}/feedback")
async def feedback(message_id: int, body: FeedbackIn, user: dict = auth.CurrentUser):
    if chatstore.get_message_owner(message_id) != user["id"]:
        raise HTTPException(404, "Message not found.")
    chatstore.set_feedback(message_id, user["id"], body.rating, body.comment)
    return {"ok": True}
