"""Symptom Extraction Agent.

Turns free text ("my tummy hurts and I've had a fever since Monday, no cough")
into structured symptoms from the model's vocabulary.

Stage 1  lexical matcher : synonyms + exact phrases + token windows + negation
Stage 2  LLM (optional)  : the small model decides which shortlisted candidates
                           are present / explicitly absent
Stage 3  reconciliation  : strong lexical negation overrides the LLM; strong
                           lexical positives are kept unless the LLM denies them
If the LLM is unavailable, stage 1 alone is used.
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path

from ..llm import LLMError, llm

log = logging.getLogger("healthagent.extractor")

STOP = {"of", "or", "in", "the", "and", "from", "on", "to", "around", "during", "all", "a", "an", "my", "i", "have", "has",
        "had", "with", "is", "am", "are", "feel", "feeling", "got", "get", "me", "it", "that", "this", "very", "really",
        "bit", "little", "some", "since", "for", "at", "been", "be", "so", "also", "lot", "much", "too"}
PAIN_WORDS = {"ache", "aches", "aching", "achy", "hurt", "hurts", "hurting", "painful", "pains", "sore", "soreness", "paining"}
NEG_CUES = {"no", "not", "without", "never", "dont", "doesnt", "didnt", "havent", "hasnt", "cant", "denies", "deny",
            "negative", "free", "nor", "neither", "isnt", "arent", "wasnt", "nothing", "nobody"}
SCOPE_BREAK = {",", ".", ";", "but", "however", "though", "although", "except", "?", "!"}
NEG_CONTEXT_FIX = {"cant": {"breathe", "hear", "see", "sleep", "pee", "pass", "hold", "speak", "swallow"}}


def stem(w: str) -> str:
    if w in PAIN_WORDS:
        return "pain"
    if len(w) > 4 and w.endswith("ies"):
        return w[:-3] + "y"
    if len(w) > 3 and w.endswith("s") and not w.endswith("ss") and not w.endswith("us") and not w.endswith("is"):
        return w[:-1]
    return w


def tokenize(text: str) -> list[str]:
    t = text.lower().replace("’", "'")
    t = re.sub(r"\b(can)\s*not\b", "cant", t)
    t = t.replace("'", "")          # can't -> cant, don't -> dont (both are negation cues)
    toks = re.findall(r"[a-z0-9]+|[,.;?!]", t)
    return [stem(x) if x not in SCOPE_BREAK else x for x in toks]


@dataclass
class Match:
    symptom: str
    score: float
    negated: bool = False
    pos: int = 0


@dataclass
class Extraction:
    present: list[str] = field(default_factory=list)
    absent: list[str] = field(default_factory=list)
    method: str = "lexical"
    candidates: int = 0
    note: str = ""


class SymptomMatcher:
    def __init__(self, vocabulary: list[str], common_order: list[str], synonyms_path: Path):
        self.vocab = [s for s in vocabulary if not s.endswith(".1")]
        self.common = [s for s in common_order if s in set(self.vocab)]
        self.sym_tokens = {s: [t for t in tokenize(s) if t not in STOP and t not in SCOPE_BREAK] for s in self.vocab}
        self.syn: dict[str, list[str]] = {}
        vs = set(self.vocab)
        try:
            raw = json.loads(Path(synonyms_path).read_text(encoding="utf-8"))
        except Exception:
            raw = {}
        for phrase, targets in raw.items():
            if phrase.startswith("_"):
                continue
            ok = [t for t in targets if t in vs]
            if ok:
                self.syn[" ".join(tokenize(phrase))] = ok
        # longest phrases first so "lower back pain" beats "back pain"
        self._syn_phrases = sorted(self.syn, key=lambda p: -len(p.split()))

    # ----------------------------------------------------------------- core
    def match(self, text: str) -> list[Match]:
        toks = tokenize(text)
        words = [t for t in toks]
        neg = self._negation_flags(words)
        norm = " ".join(words)
        found: dict[str, Match] = {}

        def add(sym: str, score: float, pos: int):
            n = neg[pos] if pos < len(neg) else False
            if sym not in found or score > found[sym].score:
                found[sym] = Match(sym, score, n, pos)

        # synonyms (phrase containment, token-boundary safe)
        for phrase in self._syn_phrases:
            for m in re.finditer(r"(?<![a-z0-9])" + re.escape(phrase) + r"(?![a-z0-9])", norm):
                pos = len(norm[:m.start()].split())
                for s in self.syn[phrase]:
                    add(s, 1.0, pos)
        # exact symptom phrase
        for s in self.vocab:
            p = " ".join(tokenize(s))
            m = re.search(r"(?<![a-z0-9])" + re.escape(p) + r"(?![a-z0-9])", norm)
            if m:
                add(s, 1.0, len(norm[:m.start()].split()))
        # token window / partial overlap
        content = [(i, w) for i, w in enumerate(words) if w not in STOP and w not in SCOPE_BREAK]
        positions: dict[str, list[int]] = {}
        for i, w in content:
            positions.setdefault(w, []).append(i)
        for s in self.vocab:
            T = self.sym_tokens[s]
            if not T:
                continue
            have = [t for t in T if t in positions]
            if not have:
                continue
            if len(have) == len(T):
                # all tokens present: require them to sit close together
                span = self._min_span([positions[t] for t in T])
                if span is not None and span <= len(T) + 3:
                    add(s, 0.9, span_start(positions, T))
                    continue
            # partial overlap: only used to rank candidates for the LLM
            generic = {"pain", "swelling", "weakness", "problem", "symptom", "mass", "lump", "stiffness", "tightness", "cramp", "spasm"}
            informative = [t for t in have if t not in generic]
            if informative:
                score = 0.5 * len(have) / len(T)
                if s not in found:
                    add(s, score, positions[have[0]][0])
        return sorted(found.values(), key=lambda m: -m.score)

    @staticmethod
    def _min_span(lists: list[list[int]]) -> int | None:
        best = None
        import itertools
        for combo in itertools.islice(itertools.product(*lists), 400):
            span = max(combo) - min(combo) + 1
            best = span if best is None or span < best else best
        return best

    @staticmethod
    def _negation_flags(words: list[str]) -> list[bool]:
        flags, active = [], False
        for i, w in enumerate(words):
            if w in SCOPE_BREAK:
                active = False
            elif w in NEG_CUES:
                nxt = words[i + 1] if i + 1 < len(words) else ""
                if not (w in NEG_CONTEXT_FIX and nxt in NEG_CONTEXT_FIX[w]):
                    active = True
            flags.append(active)
        return flags


def span_start(positions: dict[str, list[int]], T: list[str]) -> int:
    return min(positions[t][0] for t in T)


# ------------------------------------------------------------------ LLM stage
SYSTEM = (
    "You extract symptoms from a patient's message. You get a numbered list of candidate symptoms.\n"
    "Reply with JSON only: {\"present\": [numbers], \"absent\": [numbers]}.\n"
    "present = candidates the person says they currently HAVE (including everyday wording, e.g. 'tummy ache' = abdominal pain).\n"
    "absent = candidates the person explicitly says they do NOT have.\n"
    "Leave out any candidate that is not clearly mentioned. Never invent numbers.\n"
    "Example: message 'I have a fever and sore throat but no cough' with candidates 1 fever, 2 cough, 3 sore throat, 4 headache "
    "-> {\"present\": [1, 3], \"absent\": [2]}"
)


async def extract(text: str, matcher: SymptomMatcher, use_llm: bool) -> Extraction:
    matches = matcher.match(text)
    strong = [m for m in matches if m.score >= 0.9]
    result = Extraction()

    if use_llm:
        short = [m.symptom for m in matches if m.score >= 0.25][:20]
        for s in matcher.common:  # fill with common symptoms so colloquial text can still be mapped
            if len(short) >= 28:
                break
            if s not in short:
                short.append(s)
        user = f"Message: {text.strip()[:600]}\nCandidates:\n" + "\n".join(f"{i + 1}. {s}" for i, s in enumerate(short))
        try:
            data = await llm.chat_json([{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}], num_predict=80)
            def pick(key):
                out = []
                for n in data.get(key, []) if isinstance(data.get(key, []), list) else []:
                    try:
                        k = int(n) - 1
                    except (TypeError, ValueError):
                        continue
                    if 0 <= k < len(short) and short[k] not in out:
                        out.append(short[k])
                return out
            present, absent = pick("present"), pick("absent")
            for m in strong:  # reconcile with deterministic evidence
                if m.negated:
                    if m.symptom in present:
                        present.remove(m.symptom)
                    if m.symptom not in absent:
                        absent.append(m.symptom)
                elif m.symptom not in present and m.symptom not in absent:
                    present.append(m.symptom)
            result = Extraction(present=present, absent=[a for a in absent if a not in present],
                                method="llm+lexical", candidates=len(short))
            return result
        except LLMError as e:
            log.warning("LLM extraction failed, using lexical matcher: %s", e)
            result.note = "llm_failed"

    present = [m.symptom for m in strong if not m.negated]
    absent = [m.symptom for m in strong if m.negated]
    result.present, result.absent = present, absent
    result.method = "lexical"
    result.candidates = len([m for m in matches if m.score >= 0.25])
    return result


# ------------------------------------------------- answers to a pending question
YES = re.compile(r"^\s*(yes|yeah|yep|yup|ya|yea|sure|correct|right|i do|i have|definitely|absolutely|true|affirmative|y)\b", re.I)
NO = re.compile(r"^\s*(no|nope|nah|not really|never|i dont|i don't|i do not|don't|dont|none|negative|n)\b", re.I)
UNSURE = re.compile(r"^\s*(not sure|unsure|maybe|i dont know|i don't know|dont know|don't know|idk|cant say|can't say|perhaps|unknown|skip|not certain)\b", re.I)


def parse_yes_no(text: str) -> str | None:
    t = text.strip()
    if UNSURE.match(t):
        return "unsure"
    if NO.match(t):
        return "no"
    if YES.match(t):
        return "yes"
    return None
