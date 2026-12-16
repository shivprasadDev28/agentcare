"""Database functions for chats, messages, agent state and traces."""
from __future__ import annotations

import json
from typing import Optional

from .db import db, now_iso


def default_state() -> dict:
    return {"present": [], "absent": [], "unsure": [], "asked": [], "pending": None,
            "n_questions": 0, "phase": "collecting", "last_top": [], "turns": 0}


# ------------------------------------------------------------------- chats
def create_chat(user_id: int, title: str = "New chat") -> dict:
    with db() as c:
        cur = c.execute("INSERT INTO chats(user_id,title,state_json) VALUES (?,?,?)",
                        (user_id, title, json.dumps(default_state())))
        row = c.execute("SELECT id,title,created_at,updated_at FROM chats WHERE id=?", (cur.lastrowid,)).fetchone()
    return dict(row)


def list_chats(user_id: int) -> list[dict]:
    with db() as c:
        rows = c.execute(
            """SELECT ch.id, ch.title, ch.created_at, ch.updated_at,
                      (SELECT content FROM messages m WHERE m.chat_id=ch.id ORDER BY m.id DESC LIMIT 1) AS last_message
               FROM chats ch WHERE ch.user_id=? ORDER BY ch.updated_at DESC, ch.id DESC""", (user_id,)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["last_message"] = (d["last_message"] or "")[:120]
        out.append(d)
    return out


def get_chat(user_id: int, chat_id: int) -> Optional[dict]:
    with db() as c:
        row = c.execute("SELECT id,title,state_json,created_at,updated_at FROM chats WHERE id=? AND user_id=?",
                        (chat_id, user_id)).fetchone()
    if not row:
        return None
    d = dict(row)
    d["state"] = {**default_state(), **json.loads(d.pop("state_json") or "{}")}
    return d


def rename_chat(user_id: int, chat_id: int, title: str) -> bool:
    with db() as c:
        cur = c.execute("UPDATE chats SET title=? WHERE id=? AND user_id=?", (title.strip()[:80] or "New chat", chat_id, user_id))
        return cur.rowcount > 0


def delete_chat(user_id: int, chat_id: int) -> bool:
    with db() as c:
        cur = c.execute("DELETE FROM chats WHERE id=? AND user_id=?", (chat_id, user_id))
        return cur.rowcount > 0


def save_state(chat_id: int, state: dict, title: Optional[str] = None) -> None:
    with db() as c:
        if title:
            c.execute("UPDATE chats SET state_json=?, title=?, updated_at=? WHERE id=?",
                      (json.dumps(state), title[:80], now_iso(), chat_id))
        else:
            c.execute("UPDATE chats SET state_json=?, updated_at=? WHERE id=?", (json.dumps(state), now_iso(), chat_id))


def touch_chat(chat_id: int) -> None:
    with db() as c:
        c.execute("UPDATE chats SET updated_at=? WHERE id=?", (now_iso(), chat_id))


# ---------------------------------------------------------------- messages
def _msg(row) -> dict:
    d = dict(row)
    p = d.pop("payload_json", None)
    d["payload"] = json.loads(p) if p else None
    return d


def add_message(chat_id: int, role: str, content: str, kind: str = "text", payload: Optional[dict] = None) -> dict:
    with db() as c:
        cur = c.execute("INSERT INTO messages(chat_id,role,kind,content,payload_json) VALUES (?,?,?,?,?)",
                        (chat_id, role, kind, content, json.dumps(payload) if payload is not None else None))
        c.execute("UPDATE chats SET updated_at=? WHERE id=?", (now_iso(), chat_id))
        row = c.execute("SELECT id,chat_id,role,kind,content,payload_json,created_at FROM messages WHERE id=?",
                        (cur.lastrowid,)).fetchone()
    return _msg(row)


def list_messages(chat_id: int) -> list[dict]:
    with db() as c:
        rows = c.execute("SELECT id,chat_id,role,kind,content,payload_json,created_at FROM messages WHERE chat_id=? ORDER BY id",
                         (chat_id,)).fetchall()
    return [_msg(r) for r in rows]


def get_message_owner(message_id: int) -> Optional[int]:
    with db() as c:
        row = c.execute("SELECT ch.user_id FROM messages m JOIN chats ch ON ch.id=m.chat_id WHERE m.id=?", (message_id,)).fetchone()
    return row["user_id"] if row else None


def add_traces(message_id: int, traces: list[dict]) -> None:
    with db() as c:
        c.executemany("INSERT INTO agent_traces(message_id,step,duration_ms,detail) VALUES (?,?,?,?)",
                      [(message_id, t["step"], int(t["ms"]), t.get("detail", "")) for t in traces])


def set_feedback(message_id: int, user_id: int, rating: int, comment: str | None) -> None:
    with db() as c:
        c.execute("""INSERT INTO feedback(message_id,user_id,rating,comment) VALUES (?,?,?,?)
                     ON CONFLICT(message_id,user_id) DO UPDATE SET rating=excluded.rating, comment=excluded.comment""",
                  (message_id, user_id, rating, comment))
