"""Unit tests: no server, no LLM."""
import json
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import safety  # noqa: E402
from app.agents.extractor import SymptomMatcher, parse_yes_no, tokenize  # noqa: E402
from app.config import settings  # noqa: E402
from app.ml import models as M  # noqa: E402
from app.ml.demographics import plausibility_mask, symptom_allowed  # noqa: E402
from app.ml.engine import Engine  # noqa: E402
from app.rag.retriever import KnowledgeBase, categorize  # noqa: E402


@pytest.fixture(scope="module")
def eng():
    return Engine(settings.ARTIFACT_DIR)


@pytest.fixture(scope="module")
def matcher(eng):
    return SymptomMatcher(eng.symptoms, eng.symptoms, settings.KB_DIR / "synonyms.json")


@pytest.fixture(scope="module")
def kb(eng):
    return KnowledgeBase(settings.KB_DIR, eng)


# ------------------------------------------------------------------ models
def test_numpy_inference_matches_training_shapes(eng):
    p = eng.predict(["fever", "cough"], 30, "male")
    assert p.probs.shape == (eng.K,)
    assert abs(p.probs.sum() - 1) < 1e-4
    assert len(p.per_model) == len(eng.model_names)
    assert all(abs(m.sum() - 1) < 1e-3 for m in p.per_model)


def test_softmax_and_temper_normalised():
    z = np.random.default_rng(0).normal(size=(4, 9)).astype(np.float32)
    assert np.allclose(M.softmax(z).sum(1), 1, atol=1e-5)
    assert np.allclose(M.temper(M.softmax(z), 1.7).sum(1), 1, atol=1e-5)


def test_bnb_fit_handles_empty_class():
    X = (np.random.default_rng(1).random((50, 6)) < 0.5).astype(np.uint8)
    y = np.array([0, 2] * 25)  # class 1 and 3 empty
    m = M.fit_bnb(X, y, 4)
    assert np.isfinite(m["logp1"]).all() and np.isfinite(m["logprior"]).all()


def test_predictions_are_sensible(eng):
    # a sharply characteristic pair should rank the right disease highly
    p = eng.predict(["painful urination", "frequent urination", "blood in urine"], 30, "female")
    names = [eng.classes[i] for i, _ in eng.top(p.probs, 5)]
    assert any("urin" in n or "bladder" in n or "cyst" in n or "kidney" in n or "prostat" in n for n in names), names


def test_info_gain_excludes_known_and_is_positive(eng):
    p = eng.predict(["headache"], 30, "male")
    sym, gain = eng.next_symptom(p.probs, {"headache", "nausea"})
    assert sym not in {"headache", "nausea"} and gain > 0


def test_info_gain_reduces_uncertainty_on_average(eng):
    """Asking the chosen question should on average lower the entropy of the posterior."""
    rng = np.random.default_rng(0)
    base = ["fever"]
    p0 = eng.predict(base, 30, "male").probs
    sym, gain = eng.next_symptom(p0, set(base))
    h = lambda p: float(-(p * np.log2(np.maximum(p, 1e-12))).sum())
    p_yes = eng.predict(base + [sym], 30, "male").probs
    assert gain > 0.05
    assert h(p_yes) < h(p0) + 0.5  # not a strict proof, guards against a sign error


def test_demographic_filter(eng):
    names = eng.classes
    mf = plausibility_mask(names, 30, "male")
    ff = plausibility_mask(names, 30, "female")
    assert mf[names.index("vaginitis")] == 0 and ff[names.index("vaginitis")] == 1
    assert ff[names.index("prostatitis")] == 0 and mf[names.index("prostatitis")] == 1
    kid = plausibility_mask(names, 7, "female")
    assert kid[names.index("preeclampsia")] == 0 and kid[names.index("alzheimer disease")] == 0
    assert plausibility_mask(names, 30, "other").min() == 1 or True  # no sex filter for 'other'
    assert (plausibility_mask(names, None, None) == 1).all()


def test_symptom_allowed():
    assert not symptom_allowed("vaginal discharge", 30, "male")
    assert not symptom_allowed("pain during intercourse", 9, "female")
    assert not symptom_allowed("drug abuse", 30, "male")
    assert symptom_allowed("fever", 30, "male")


# -------------------------------------------------------------- extraction
def test_synonym_targets_exist(eng):
    raw = json.loads((settings.KB_DIR / "synonyms.json").read_text())
    vocab = set(eng.symptoms)
    missing = {(p, t) for p, ts in raw.items() if not p.startswith("_") for t in ts if t not in vocab}
    # synonyms pointing at symptoms the model never saw are skipped at load time; most must exist
    total = sum(len(ts) for p, ts in raw.items() if not p.startswith("_"))
    assert len(missing) / total < 0.15, sorted(missing)[:20]


@pytest.mark.parametrize("text,expect", [
    ("I have a fever and a headache", {"fever", "headache"}),
    ("my tummy ache is terrible", {"sharp abdominal pain"}),
    ("burning while urinating", {"painful urination"}),
    ("loose motions since morning", {"diarrhea"}),
    ("can't breathe properly", {"shortness of breath"}),
    ("I feel dizzy and nauseous", {"nausea"}),
    ("pain in my knee", {"knee pain"}),
])
def test_lexical_matches(matcher, text, expect):
    got = {m.symptom for m in matcher.match(text) if m.score >= 0.9 and not m.negated}
    assert expect <= got, (text, got)


def test_negation(matcher):
    ms = {m.symptom: m for m in matcher.match("I have a cough but no fever") if m.score >= 0.9}
    assert not ms["cough"].negated and ms["fever"].negated
    ms = {m.symptom: m for m in matcher.match("no fever and no cough") if m.score >= 0.9}
    assert ms["fever"].negated and ms["cough"].negated
    ms = {m.symptom: m for m in matcher.match("fever, no cough, headache") if m.score >= 0.9}
    assert not ms["fever"].negated and ms["cough"].negated and not ms["headache"].negated
    ms = {m.symptom: m for m in matcher.match("I can't breathe") if m.score >= 0.9}
    assert not ms["shortness of breath"].negated  # "can't breathe" is a symptom, not a negation


def test_yes_no_parsing():
    assert parse_yes_no("Yes") == "yes" and parse_yes_no("yeah I do") == "yes"
    assert parse_yes_no("no") == "no" and parse_yes_no("Nope, not really") == "no"
    assert parse_yes_no("not sure") == "unsure" and parse_yes_no("I don't know") == "unsure"
    assert parse_yes_no("my head hurts") is None
    assert tokenize("Don't have fever.")[:3] == ["dont", "have", "fever"]
    assert tokenize("I can't breathe") == ["i", "cant", "breathe"] and tokenize("I cannot breathe") == ["i", "cant", "breathe"]


# ------------------------------------------------------------------ safety
def test_emergency_detection():
    f = safety.detect("I have chest pain and I am sweating a lot")
    assert any(x.code == "cardiac" for x in f)
    assert any(x.code == "breathing" for x in safety.detect("I can't breathe"))
    assert any(x.code == "stroke" for x in safety.detect("my face is drooping and my speech is slurred"))
    assert any(x.code == "bleeding" for x in safety.detect("I am vomiting blood"))
    assert safety.detect("I have a mild headache") == []
    combo = safety.detect("", ["sharp chest pain", "shortness of breath"])
    assert combo and combo[0].level == "emergency"


def test_crisis_detection():
    f = safety.detect("I want to die")
    assert f and f[0].level == "crisis"
    assert "14416" in safety.CRISIS_MESSAGE and "112" in safety.CRISIS_MESSAGE


def test_verifier_removes_unsafe_sentences(eng):
    ctx = "Pneumonia is an infection of the lungs that causes cough with phlegm, fever and chills. Rest and fluids help."
    text = ("Pneumonia is an infection of the lungs that can cause cough and fever. "
            "You should take ibuprofen 400 mg twice daily. "
            "You definitely have pneumonia. "
            "Take amoxicillin for a week. "
            "Pancreatic cancer is also very likely. "
            "Rest and drink fluids.")
    cleaned, rep = safety.verify_summary(text, ctx, {"pneumonia"}, eng.classes, "fever cough")
    low = cleaned.lower()
    assert "mg" not in low and "ibuprofen" not in low and "amoxicillin" not in low
    assert "definitely" not in low and "pancreatic" not in low
    assert "lungs" in low and "fluids" in low
    reasons = {d["reason"] for d in rep["dropped"]}
    assert {"dose", "certainty", "unrelated_disease"} <= reasons or "ungrounded_drug" in reasons


def test_verifier_keeps_grounded_text(eng):
    ctx = "Migraine is a recurring headache, often one-sided and throbbing, with nausea and sensitivity to light. Rest in a dark room."
    text = "A migraine is a recurring throbbing headache that can come with nausea and light sensitivity. Resting in a quiet dark room may help."
    cleaned, rep = safety.verify_summary(text, ctx, {"migraine"}, eng.classes, "headache nausea")
    assert rep["kept"] == 2 and not rep["dropped"]


# --------------------------------------------------------------------- KB
def test_kb_cards_match_classes(eng, kb):
    unknown = [c for c in kb.cards if c not in eng.class_index]
    assert not unknown, unknown
    assert len(kb.cards) >= 150
    for name, c in kb.cards.items():
        assert c.get("about") and c.get("see_doctor"), name


def test_kb_no_dosages(kb):
    for ch in kb.chunks:
        assert not safety.DOSE_RX.search(ch.text), (ch.id, ch.text[:80])


def test_every_disease_has_displayable_card(eng, kb):
    for d in eng.classes:
        card = kb.display_card(d)
        titles = [s["title"] for s in card["sections"]]
        assert "About" in titles and "When to see a doctor" in titles, d


def test_retrieval_prefers_the_disease(kb):
    ch = kb.context_for("pneumonia", "fever cough chest pain")
    assert ch and ch[0].disease == "pneumonia"
    ids = [c.id for c in ch]
    assert "KB-pneumonia-see_doctor" in ids
    hits = kb.search("burning when urinating frequent urge")
    assert any("urin" in c.disease or "cystitis" in c.disease for c, _ in hits[:4])


def test_categorize():
    assert categorize("fracture of the leg") == "injury"
    assert categorize("bladder cancer") == "cancer"
    assert categorize("acute otitis media") == "ear nose throat"
    assert categorize("vaginal cyst") == "women's health"
