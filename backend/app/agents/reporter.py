"""Report Agent: prompts for the LLM summary / Q&A and the deterministic fallbacks."""
from __future__ import annotations

import re

GENDER_WORD = {"female": "woman", "male": "man", "other": "person", "prefer_not_to_say": "person", None: "person"}

SUMMARY_SYSTEM = (
    "You are a careful health-information assistant inside a symptom-checker app. "
    "Write a short, friendly summary of at most 110 words (4 to 6 sentences) in plain text: no lists, no headings, no markdown.\n"
    "Rules: use ONLY the facts provided; use cautious wording such as 'may' or 'could'; never state a diagnosis; "
    "never name medicines or give doses; mention the most likely condition and one or two alternatives, one self-care tip, "
    "and when to see a doctor. Speak to the person as 'you'."
)

QA_SYSTEM = (
    "You are a careful health-information assistant. Answer the user's question in at most 90 words, in plain text, "
    "using ONLY the facts provided. If the facts do not answer the question, say you do not have that information and "
    "suggest asking a doctor or pharmacist. Never name medicines, give doses, or state a diagnosis."
)


def first_sentences(text: str, n: int = 1) -> str:
    parts = re.split(r"(?<=[.!?])\s+", text.strip())
    return " ".join(parts[:n])


def person_line(age: int | None, gender: str | None) -> str:
    who = GENDER_WORD.get(gender, "person")
    return f"{age}-year-old {who}" if age is not None else who


def build_summary_messages(age, gender, present, absent, ranked, cards) -> list[dict]:
    """ranked: [(disease, prob)], cards: {disease: display_card}"""
    lines = [f"Person: {person_line(age, gender)}.",
             f"Reported symptoms: {', '.join(present)}."]
    if absent:
        lines.append(f"Symptoms they say they do NOT have: {', '.join(absent)}.")
    lines.append("Possible conditions (statistical estimates, not a diagnosis): " +
                 "; ".join(f"{d} {round(p * 100)}%" for d, p in ranked) + ".")
    for i, (d, _) in enumerate(ranked):
        secs = {s["title"]: s["text"] for s in cards[d]["sections"]}
        if i == 0:
            facts = [secs.get("About"), secs.get("Self-care"), secs.get("When to see a doctor")]
            lines.append(f"Facts about {d}:\n" + "\n".join(f"- {first_sentences(f, 2)}" for f in facts if f))
        else:
            if secs.get("About"):
                lines.append(f"Facts about {d}:\n- {first_sentences(secs['About'], 1)}")
    return [{"role": "system", "content": SUMMARY_SYSTEM}, {"role": "user", "content": "\n".join(lines)}]


def build_qa_messages(question: str, disease: str, chunks) -> list[dict]:
    facts = "\n".join(f"- ({c.field}) {c.text}" for c in chunks[:5])
    user = f"Condition being discussed: {disease}.\nFacts:\n{facts}\n\nQuestion: {question.strip()[:300]}"
    return [{"role": "system", "content": QA_SYSTEM}, {"role": "user", "content": user}]


def template_summary(age, gender, present, ranked, cards) -> str:
    top, p1 = ranked[0]
    secs = {s["title"]: s["text"] for s in cards[top]["sections"]}
    others = [d for d, _ in ranked[1:]]
    s = [f"Based on the symptoms you shared ({', '.join(present[:6])}), the closest match is {top} "
         f"(about {round(p1 * 100)}% likelihood in this model)"
         + (f", followed by {' and '.join(others)}." if others else ".")]
    if secs.get("About"):
        s.append(first_sentences(secs["About"], 2))
    if secs.get("Self-care"):
        s.append(first_sentences(secs["Self-care"], 1))
    if secs.get("When to see a doctor"):
        s.append(first_sentences(secs["When to see a doctor"], 1))
    s.append("This is general information, not a diagnosis.")
    return " ".join(s)


def template_answer(chunks) -> str:
    if not chunks:
        return "I don't have information on that. Please ask a doctor or pharmacist."
    best = chunks[0]
    return first_sentences(best.text, 3) + " For anything specific to you, please check with a doctor or pharmacist."


def confidence_label(p: float) -> str:
    return "high" if p >= 0.70 else "moderate" if p >= 0.40 else "low"


DISCLAIMER = ("This tool gives general health information based on patterns in reference data. It is not a medical "
              "diagnosis and cannot replace a doctor. If you feel very unwell or worried, seek medical care.")
