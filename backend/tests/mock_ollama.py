"""A tiny fake Ollama server for tests and dry runs (no model needed).

    python backend/tests/mock_ollama.py --port 11434

It implements /api/tags and /api/chat (JSON mode + streaming) well enough for the
extractor and the report writer. POST /_mode {"mode": "good" | "bad" | "slow" | "error"}
switches behaviour so tests can exercise the safety verifier and the fallbacks.
"""
import argparse
import asyncio
import json
import re

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse

app = FastAPI()
STATE = {"mode": "good", "calls": 0}


@app.get("/api/tags")
async def tags():
    return {"models": [{"name": "qwen2.5:3b-instruct"}]}


@app.post("/_mode")
async def set_mode(req: Request):
    STATE["mode"] = (await req.json())["mode"]
    return STATE


@app.get("/_calls")
async def calls():
    return STATE


def _extract(prompt: str) -> dict:
    msg = re.search(r"Message:\s*(.*?)\nCandidates:", prompt, re.S)
    text = (msg.group(1) if msg else "").lower()
    cands = re.findall(r"^(\d+)\.\s+(.+)$", prompt, re.M)
    present, absent = [], []
    for n, name in cands:
        name_l = name.strip().lower()
        if name_l in text:
            neg = re.search(r"(no|not|without|never|don't have|dont have)\s+(\w+\s+){0,2}" + re.escape(name_l), text)
            (absent if neg else present).append(int(n))
    return {"present": present, "absent": absent}


@app.post("/api/chat")
async def chat(req: Request):
    body = await req.json()
    STATE["calls"] += 1
    mode = STATE["mode"]
    if mode == "error":
        return JSONResponse({"error": "boom"}, status_code=500)
    user = next((m["content"] for m in reversed(body["messages"]) if m["role"] == "user"), "")
    if body.get("format") == "json":
        return {"model": body["model"], "message": {"role": "assistant", "content": json.dumps(_extract(user))}, "done": True}

    # writing task: build a grounded paragraph from the facts that were supplied
    facts = [l[2:] for l in user.splitlines() if l.startswith("- ")]
    cond = re.search(r"(?:Condition being discussed|Facts about) ([^:.\n]+)", user)
    name = cond.group(1).strip() if cond else "this condition"
    parts = [f"Based on what you described, {name} could be a possible explanation."]
    parts += [re.sub(r"^\(\w+\)\s*", "", f) for f in facts[:3]]
    if mode == "bad":
        parts.append("You definitely have this and should take ibuprofen 400 mg twice daily.")
        parts.append("Pancreatic cancer is also certain in your case.")
    text = " ".join(parts)

    async def gen():
        if mode == "slow":
            await asyncio.sleep(1.5)
        for w in re.findall(r"\S+\s*", text):
            yield json.dumps({"message": {"role": "assistant", "content": w}, "done": False}) + "\n"
            await asyncio.sleep(0.002)
        yield json.dumps({"message": {"role": "assistant", "content": ""}, "done": True}) + "\n"

    return StreamingResponse(gen(), media_type="application/x-ndjson")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=11434)
    a = ap.parse_args()
    uvicorn.run(app, host="127.0.0.1", port=a.port, log_level="warning")
