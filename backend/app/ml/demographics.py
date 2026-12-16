"""Rule-based demographic plausibility filter.

The training data has no age/gender columns, so demographics cannot be learned.
Instead a transparent rule list removes diseases that are implausible for the
user (e.g. prostate conditions for a female user, pregnancy conditions for a
7-year-old). It is a safety net, not a medical model, and is documented as such.
"""
from __future__ import annotations

import re

import numpy as np

# regex on disease name
FEMALE_ONLY = re.compile(
    r"vagin|vulv|uterine|ovari|cervical cancer|cervicitis|menstru|pregnan|abortion|preeclampsia|"
    r"endometriosis|female genitalia|postpartum|mastitis|leukorrhea|pelvic inflammatory|"
    r"pelvic organ prolapse|hyperemesis|fibroadenoma|ectopic")
MALE_ONLY = re.compile(
    r"prostat|balanitis|phimosis|epididym|erectile|testic|testis|(?<!fe)male genitalia|"
    r"gynecomastia|hydrocele|varicocele")

# (regex, min_age, max_age)   None = no bound
AGE_RULES = [
    (r"teething", None, 4),
    (r"diaper rash", None, 5),
    (r"bronchiolitis", None, 5),
    (r"^croup$", None, 12),
    (r"herpangina", None, 15),
    (r"conduct disorder|oppositional disorder", None, 20),
    (r"alzheimer|dementia", 40, None),
    (r"prostat", 18, None),
    (r"benign prostatic", 35, None),
    (r"osteoporosis", 30, None),
    (r"macular degeneration", 40, None),
    (r"presbyopia", 30, None),
    (r"parkinson", 18, None),
    (r"alcohol|drug abuse|smoking or tobacco|marijuana|substance-related", 12, None),
    (r"menstru|premenstrual|polycystic ovarian", 8, 60),
    (r"pregnan|abortion|preeclampsia|hyperemesis|postpartum|uterine atony|ectopic", 10, 55),
    (r"atrophic vaginitis", 40, None),
    (r"erectile", 18, None),
    (r"gout", 15, None),
    (r"cervical cancer", 18, None),
]
_AGE = [(re.compile(p), lo, hi) for p, lo, hi in AGE_RULES]


def plausibility_mask(classes: list[str], age: int | None, gender: str | None) -> np.ndarray:
    """1.0 = plausible, 0.0 = excluded."""
    m = np.ones(len(classes), dtype=np.float32)
    for i, name in enumerate(classes):
        if gender == "male" and FEMALE_ONLY.search(name):
            m[i] = 0
        elif gender == "female" and MALE_ONLY.search(name):
            m[i] = 0
        if age is not None:
            for rx, lo, hi in _AGE:
                if rx.search(name) and ((lo is not None and age < lo) or (hi is not None and age > hi)):
                    m[i] = 0
                    break
    return m


# ---------------------------------------------------------------- symptoms
_FEMALE_SYM = re.compile(r"vagin|vulv|menstru|menopaus|pregnan|uterine|postpartum|orgasm|nipple|breast")
_MALE_SYM = re.compile(r"penis|penile|scrot|testic|testes|prostate|ejaculation|impot|erect")
_SEXUAL = re.compile(r"intercourse|orgasm|sex drive|ejaculation|impot|vagin|vulv|penis|penile|menstru|menopaus|pregnan|breast")
_INFANT = re.compile(r"infant|diaper|teething|bedwetting")

# Symptoms the agent never asks about (awkward or sensitive as a yes/no question).
NEVER_ASK = {
    "symptoms of infants", "symptoms of the face", "symptoms of eye", "symptoms of bladder", "symptoms of prostate",
    "symptoms of the kidneys", "symptoms of the scrotum and testes", "emotional symptoms", "abusing alcohol",
    "drug abuse", "smoking problems", "antisocial behavior", "hostile behavior", "hysterical behavior",
    "depressive or psychotic symptoms", "delusions or hallucinations", "low self-esteem", "regurgitation.1",
    "irregular belly button", "abnormal size or shape of ear", "nose deformity", "bowlegged or knock-kneed",
    "feet turned in", "posture problems", "lack of growth", "excessive growth", "wrinkles on skin", "nailbiting",
    "sleepwalking", "stuttering or stammering", "temper problems", "excessive anger", "fears and phobias",
}


def symptom_allowed(name: str, age: int | None, gender: str | None) -> bool:
    """Whether it makes sense to ASK this user about this symptom."""
    if name in NEVER_ASK:
        return False
    if gender == "male" and _FEMALE_SYM.search(name) and "breast" not in name:
        return False
    if gender == "female" and _MALE_SYM.search(name):
        return False
    if age is not None:
        if age < 13 and _SEXUAL.search(name):
            return False
        if age > 5 and _INFANT.search(name):
            return False
        if age > 60 and re.search(r"menstru", name):
            return False
    return True
