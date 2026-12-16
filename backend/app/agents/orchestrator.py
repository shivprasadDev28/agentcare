"""Orchestrator (planner) agent.

One call to `run_turn` handles one user message. It plans the steps, calls the
other agents/tools, updates the chat's memory and returns the assistant message.

    safety scan -> answer pending question -> extract symptoms -> predict
        -> [ask best follow-up question | explain + retrieve + write + verify]
"""
from __future__ import annotations

import logging
import re
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Awaitable, Callable

from starlette.concurrency import run_in_threadpool

from .. import chatstore, safety
from ..config import settings
from ..llm import LLMError, llm
from ..ml.demographics import symptom_allowed
from ..ml.engine import Engine
from ..rag.retriever import KnowledgeBase
from . import reporter
from .extractor import SymptomMatcher, extract, parse_yes_no

log = logging.getLogger("healthagent.orchestrator")
Emit = Callable[[str, dict], Awaitable[None]]

GREETING = re.compile(r"^\s*(hi+|hello+|hey+|namaste|good (morning|afternoon|evening)|yo|hola)\b[\s!.,]*$", re.I)
THANKS = re.compile(r"^\s*(thanks?|thank you|thx|ty|ok(ay)?( thanks?)?|great|cool|got it|perfect|nice|alright)\b[\s!.,]*$", re.I)
RESET = re.compile(r"^\s*(/?new|/?reset|start over|restart|clear( all)?|new symptoms?)\s*[.!]?\s*$", re.I)
HELP = re.compile(r"\b(what can you do|how does this work|how do (i|you)|help me use|who are you|what are you)\b", re.I)

INTRO = ("Hi, I'm your health assistant. Tell me what you're feeling in your own words, for example "
         "\"fever and body aches since yesterday\". I'll ask a few short follow-up questions, then share the most likely "
         "possibilities with plain-language information. I can't diagnose, and I'll flag anything that needs urgent care.")
NEED_SYMPTOMS = ("I couldn't pick out a symptom from that. Try describing what you feel, for example \"headache and nausea\" "
                 "or \"burning when I urinate\". You can mention several symptoms at once.")


@dataclass
class Services:
    engine: Engine
    kb: KnowledgeBase
    matcher: SymptomMatcher


class Tracer:
    def __init__(self, emit: Emit):
        self.emit, self.rows = emit, []

    @asynccontextmanager
    async def step(self, name: str, label: str, detail: str = ""):
        await self.emit("status", {"step": name, "label": label, "phase": "start"})
        t0 = time.perf_counter()
        info = {"detail": detail}
        try:
            yield info
        finally:
            ms = int((time.perf_counter() - t0) * 1000)
            self.rows.append({"step": name, "label": label, "ms": ms, "detail": info["detail"]})
            await self.emit("status", {"step": name, "label": label, "phase": "done", "ms": ms})


def _fmt_sym(name: str) -> str:
    return name


def _title_from(symptoms: list[str], text: str) -> str:
    if symptoms:
        t = ", ".join(symptoms[:3])
        return (t[0].upper() + t[1:])[:60]
    t = text.strip().split("\n")[0]
    return (t[:48] + "…") if len(t) > 48 else (t or "New chat")


def _reply(kind: str, content: str, payload: dict | None = None) -> dict:
    return {"kind": kind, "content": content, "payload": payload}


# ======================================================================= main
async def run_turn(svc: Services, user: dict, chat: dict, text: str, answer: dict | None, emit: Emit) -> tuple[dict, dict, str | None, list[dict]]:
    """Returns (assistant_message_dict, new_state, new_title, trace_rows)."""
    st = chat["state"]
    eng, kb = svc.engine, svc.kb
    tr = Tracer(emit)
    text = (text or "").strip()
    age = user.get("age")
    gender = user.get("gender") if user.get("gender") in ("male", "female") else None
    llm_ok = await llm.available()
    st["turns"] = st.get("turns", 0) + 1

    # ------------------------------------------------------------ 0. commands
    if RESET.match(text):
        keep = chatstore.default_state()
        return _reply("text", "Okay, I've cleared the symptoms for this chat. What are you experiencing now?"), keep, None, tr.rows

    # ------------------------------------------------------------- 1. safety
    async with tr.step("safety", "Checking for urgent warning signs"):
        flags = safety.detect(text, st["present"]) if text else []
    crisis = [f for f in flags if f.level == "crisis"]
    if crisis:
        payload = {"kind": "alert", "level": "crisis", "title": crisis[0].title, "advice": crisis[0].advice}
        return _reply("alert", safety.CRISIS_MESSAGE, payload), st, None, tr.rows

    # --------------------------------------------- 2. answer to pending question
    pending = st.get("pending")
    remainder = text
    resolved = None
    if pending:
        val = None
        if answer and answer.get("symptom") == pending["symptom"] and answer.get("value") in ("yes", "no", "unsure"):
            val, remainder = answer["value"], ""
        elif text:
            val = parse_yes_no(text)
            if val:  # "yes, and I also have chills" -> keep the rest for extraction
                remainder = re.sub(r"^\s*(yes|yeah|yep|yup|no|nope|nah|not sure|unsure|maybe)\b[\s,.!-]*", "", text, flags=re.I)
                if len(remainder.split()) < 2:
                    remainder = ""
        if val:
            sym = pending["symptom"]
            for key in ("present", "absent", "unsure"):
                if sym in st[key]:
                    st[key].remove(sym)
            st[{"yes": "present", "no": "absent", "unsure": "unsure"}[val]].append(sym)
            st["pending"] = None
            resolved = (sym, val)

    # ---------------------------------------------------- 3. extract symptoms
    new_present: list[str] = []
    if remainder and not (THANKS.match(remainder) or GREETING.match(remainder)):
        label = "Understanding your symptoms" + ("" if llm_ok else " (offline mode)")
        async with tr.step("extract", label) as info:
            ex = await extract(remainder, svc.matcher, use_llm=llm_ok)
            info["detail"] = f"{ex.method}: +{len(ex.present)} present, {len(ex.absent)} absent"
        for s in ex.absent:
            if s in st["present"]:
                st["present"].remove(s)
            if s not in st["absent"]:
                st["absent"].append(s)
        for s in ex.present:
            if s in st["absent"]:
                st["absent"].remove(s)
            if s in st["unsure"]:
                st["unsure"].remove(s)
            if s not in st["present"]:
                st["present"].append(s)
                new_present.append(s)

    # emergency from the cumulative symptom set (e.g. chest pain + shortness of breath)
    all_flags = [f for f in (flags + safety.detect("", st["present"])) if f.level == "emergency"]
    uniq, seen = [], set()
    for f in all_flags:
        if f.title not in seen:
            seen.add(f.title)
            uniq.append(f)
    emergencies = uniq

    # ------------------------------------------------------ 4. nothing to go on
    if not st["present"]:
        if GREETING.match(text) or HELP.match(text):
            return _reply("text", INTRO), st, None, tr.rows
        if THANKS.match(text):
            return _reply("text", "You're welcome. Describe any symptoms whenever you're ready."), st, None, tr.rows
        if emergencies:
            return _reply("alert", safety.emergency_text(emergencies),
                          {"kind": "alert", "level": "emergency", "title": emergencies[0].title, "advice": safety.emergency_text(emergencies)}), st, None, tr.rows
        if st["absent"] and not text.strip() == "":
            return _reply("text", "Noted. Which symptoms do you have?"), st, None, tr.rows
        return _reply("text", NEED_SYMPTOMS), st, None, tr.rows

    # --------------------- 4b. report already given and nothing new -> Q&A
    if st["phase"] == "reported" and not new_present and not resolved and text:
        if THANKS.match(text):
            return _reply("text", "Glad I could help. Take care, and please see a doctor if anything gets worse."), st, None, tr.rows
        return await _followup_answer(svc, st, text, llm_ok, tr, emit)

    # new information after a finished report re-opens the conversation (with a small question budget)
    if st["phase"] == "reported" and (new_present or resolved):
        st["phase"] = "collecting"
        st["n_questions"] = min(st["n_questions"], max(0, settings.MAX_QUESTIONS - 2))

    # ------------------------------------------------------------- 5. predict
    async with tr.step("predict", f"Running the {len(eng.model_names)}-model ensemble") as info:
        pred = await run_in_threadpool(eng.predict, st["present"], age, gender)
        top = eng.top(pred.probs, settings.TOP_K)
        info["detail"] = f"top1={eng.classes[top[0][0]]} p={top[0][1]:.2f}"
    conf = top[0][1]
    title = _title_from(st["present"], text) if chat["title"] == "New chat" else None

    # -------------------------------------------------- 6. ask or report
    stop_reason = "confident" if conf >= settings.CONF_STOP else None
    if emergencies:
        stop_reason = "urgent"
    elif st["n_questions"] >= settings.MAX_QUESTIONS:
        stop_reason = stop_reason or "question_budget"

    if stop_reason is None:
        async with tr.step("question", "Choosing the most useful next question") as info:
            blocked = set(st["present"]) | set(st["absent"]) | set(st["unsure"]) | set(st["asked"])
            blocked |= {s for s in eng.symptoms if not symptom_allowed(s, age, gender)}
            sym, gain = await run_in_threadpool(eng.next_symptom, pred.probs, blocked)
            info["detail"] = f"{sym} (+{gain:.2f} bits)"
        if gain >= settings.MIN_INFO_GAIN:
            st["pending"] = {"symptom": sym}
            st["asked"].append(sym)
            st["n_questions"] += 1
            leading = [{"disease": eng.classes[i], "prob": round(p, 3)} for i, p in top]
            q = f"Do you also have {sym}?"
            payload = {"kind": "question", "symptom": sym, "question": q, "options": ["Yes", "No", "Not sure"],
                       "progress": {"asked": st["n_questions"], "max": settings.MAX_QUESTIONS},
                       "noted": {"present": st["present"], "absent": st["absent"]},
                       "leading": leading, "info_gain_bits": round(gain, 3),
                       "trace": tr.rows}
            lead = ""
            if new_present:
                lead = f"Noted: {', '.join(new_present)}. "
            return _reply("question", lead + q, payload), st, title, tr.rows
        stop_reason = "no_useful_question"

    # ----------------------------------------------------------- 7. report
    st["pending"] = None
    msg = await _build_report(svc, user, st, pred, top, stop_reason, emergencies, llm_ok, tr, emit)
    st["phase"] = "reported"
    st["last_top"] = [eng.classes[i] for i, _ in top]
    return msg, st, title, tr.rows


# =================================================================== report
async def _build_report(svc, user, st, pred, top, stop_reason, emergencies, llm_ok, tr: Tracer, emit: Emit) -> dict:
    eng, kb = svc.engine, svc.kb
    age = user.get("age")
    gender = user.get("gender")
    present, absent = st["present"], st["absent"]
    names = [eng.classes[i] for i, _ in top]
    ranked = [(eng.classes[i], p) for i, p in top]

    async with tr.step("explain", "Finding which symptoms point to each condition"):
        items = []
        for i, p in top:
            ex = eng.explain(i, present, pred.probs)
            items.append({"disease": eng.classes[i], "prob": round(p, 4), "category": kb.display_card(eng.classes[i])["category"], **ex})
        votes = [{"model": n, "top": eng.classes[int(pm.argmax())], "prob": round(float(pm.max()), 3)}
                 for n, pm in zip(eng.model_names, pred.per_model)]
        agree = sum(1 for v in votes if v["top"] == names[0])

    async with tr.step("retrieve", "Searching the medical knowledge base") as info:
        cards = {d: kb.display_card(d) for d in names}
        ctx = kb.context_for(names[0], " ".join(present), k=5)
        ctx_ids = [c.id for c in ctx]
        info["detail"] = f"{len(ctx)} passages: " + ", ".join(ctx_ids[:3])

    summary, verification, used_llm = "", None, False
    msgs = reporter.build_summary_messages(age, gender, present, absent, ranked, cards)
    if llm_ok:
        async with tr.step("write", "Writing your personalised summary") as info:
            try:
                buf = ""
                async for chunk in llm.stream_chat(msgs):
                    buf += chunk
                    await emit("token", {"text": chunk})
                summary, used_llm = buf.strip(), True
                info["detail"] = f"{len(buf.split())} words from {settings.OLLAMA_MODEL}"
            except LLMError as e:
                log.warning("summary generation failed: %s", e)
                info["detail"] = "LLM failed, using template"
                summary = ""
    if summary:
        async with tr.step("verify", "Verifying the summary against sources") as info:
            context_text = " ".join(c.text for c in ctx) + " " + " ".join(
                s["text"] for d in names for s in cards[d]["sections"][:2])
            cleaned, verification = safety.verify_summary(
                summary, context_text, set(names), eng.classes,
                user_terms=" ".join(present + absent + [d for d in names]))
            n_drop = len(verification["dropped"])
            info["detail"] = f"kept {verification['kept']}/{verification['sentences_in']} sentences"
            if verification["kept"] >= 2:
                summary = cleaned
            else:
                summary, used_llm = "", False
                info["detail"] = "summary rejected, using template"
    if not summary:
        summary = reporter.template_summary(age, gender, present, ranked, cards)

    conf = top[0][1]
    alerts = [{"level": "emergency", "title": f.title, "advice": f.advice} for f in emergencies]
    sources = [{"id": c.id, "title": (c.disease.replace("category:", "") + " – " + c.field.replace("_", " "))} for c in ctx]
    payload = {
        "kind": "result",
        "noted": {"present": present, "absent": absent},
        "top": items, "confidence": round(conf, 4), "confidence_label": reporter.confidence_label(conf),
        "model_votes": votes, "models_agreeing": agree, "n_models": len(votes),
        "summary": summary, "sections": cards[names[0]]["sections"], "curated_card": cards[names[0]]["curated"],
        "alerts": alerts, "emergency_text": safety.emergency_text(emergencies) if emergencies else None,
        "disclaimer": reporter.DISCLAIMER, "questions_asked": st["n_questions"], "stopped_because": stop_reason,
        "sources": sources, "trace": tr.rows,
        "llm": {"used": used_llm, "model": settings.OLLAMA_MODEL if used_llm else None, "verification": verification},
    }
    lines = [summary, "", "Most likely: " + "; ".join(f"{d} ({round(p * 100)}%)" for d, p in ranked) + ".", reporter.DISCLAIMER]
    if emergencies:
        lines.insert(0, safety.emergency_text(emergencies) + "\n")
    return _reply("result", "\n".join(lines), payload)


# ================================================================= Q&A turn
async def _followup_answer(svc, st, question, llm_ok, tr: Tracer, emit: Emit):
    kb = svc.kb
    disease = (st.get("last_top") or [None])[0]
    if not disease:
        return _reply("text", NEED_SYMPTOMS), st, None, tr.rows
    async with tr.step("retrieve", "Searching the medical knowledge base") as info:
        ctx = kb.context_for(disease, question, k=5)
        info["detail"] = f"{len(ctx)} passages about {disease}"
    answer, used = "", False
    if llm_ok:
        async with tr.step("write", "Writing the answer") as info:
            try:
                buf = ""
                async for chunk in llm.stream_chat(reporter.build_qa_messages(question, disease, ctx), num_predict=180):
                    buf += chunk
                    await emit("token", {"text": chunk})
                answer, used = buf.strip(), True
            except LLMError as e:
                log.warning("qa generation failed: %s", e)
    if answer:
        async with tr.step("verify", "Verifying the answer against sources"):
            cleaned, rep = safety.verify_summary(answer, " ".join(c.text for c in ctx), {disease}, svc.engine.classes, user_terms=question)
            answer = cleaned if rep["kept"] >= 1 else ""
    if not answer:
        answer, used = reporter.template_answer(ctx), False
    payload = {"kind": "answer", "disease": disease, "text": answer, "llm_used": used,
               "sources": [{"id": c.id, "title": c.disease + " – " + c.field.replace("_", " ")} for c in ctx[:3]],
               "trace": tr.rows}
    return _reply("answer", answer, payload), st, None, tr.rows
