"""Safety layer: emergency / crisis detection and verification of LLM text."""
from __future__ import annotations

import re
from dataclasses import dataclass

EMERGENCY_NUMBERS = "your local emergency number (112 in India, 911 in the US)"


@dataclass
class Flag:
    code: str
    level: str          # "emergency" | "crisis"
    title: str
    advice: str


# ------------------------------------------------------------------ patterns
def _rx(p: str) -> re.Pattern:
    return re.compile(p, re.I)


CRISIS = _rx(r"\b(suicid\w*|kill (myself|my self)|end (my|this) life|want to die|wanna die|don'?t want to (live|be alive)|"
             r"hurt(ing)? myself|self[- ]?harm\w*|no reason to live|better off dead|take my own life)\b")

CHEST = _rx(r"(chest (pain|pressure|tightness|heaviness)|pressure in (my )?chest|crushing chest|tight(ness)? in (my )?chest)")
CHEST_COMPANIONS = _rx(r"(short(ness)? of breath|breathless|hard to breathe|sweat\w*|left arm|jaw|nausea|nauseous|faint\w*|dizz\w*|cold sweat)")

EMERGENCY_PATTERNS: list[tuple[str, str, re.Pattern, str]] = [
    ("breathing", "Severe breathing difficulty",
     _rx(r"(can'?t|cannot|unable to|struggling to|hard(er)? to) breathe|gasping|blue lips|lips (are )?turning blue|choking|not breathing|stopped breathing"),
     "Trouble breathing can become life-threatening quickly."),
    ("stroke", "Possible stroke signs",
     _rx(r"(face|facial) (is )?(droop\w*|numb)|slurred speech|slurring|sudden(ly)? (weak\w*|numb\w*|confus\w*|loss of vision)|"
         r"(can'?t|cannot|unable to) (move|lift) (my |the )?(arm|leg|face)|worst headache|sudden severe headache|one side of (my )?(body|face)"),
     "These can be signs of a stroke, where minutes matter."),
    ("bleeding", "Serious bleeding",
     _rx(r"vomit\w* (up )?blood|blood in (my )?vomit|cough\w* (up )?blood|bleeding (heavily|a lot|won'?t stop|that won'?t stop)|heavy bleeding that|soaking through"),
     "Heavy or unexplained bleeding needs urgent assessment."),
    ("anaphylaxis", "Possible severe allergic reaction",
     _rx(r"anaphyla\w*|(throat|tongue|lips?|face) (is |are )?(swelling|swollen|closing)|swelling of (the |my )?(throat|tongue|lips|face)"),
     "A severe allergic reaction can block the airway."),
    ("unconscious", "Loss of consciousness or seizure",
     _rx(r"unconscious|unresponsive|won'?t wake|not waking|passed out|seizure|convulsion|fitting"),
     "Loss of consciousness or a seizure needs urgent medical attention."),
    ("poisoning", "Possible poisoning or overdose",
     _rx(r"overdos\w*|swallowed (poison|bleach|pills|cleaning)|poisoned|took too many (pills|tablets)|drank (bleach|poison|kerosene)"),
     "Poisoning and overdose are emergencies, even if you feel fine at first."),
    ("pregnancy", "Bleeding or severe pain in pregnancy",
     _rx(r"pregnan\w*.{0,60}(bleed\w*|severe pain|cramp\w* badly)|(bleed\w*|severe pain).{0,60}pregnan\w*"),
     "Bleeding or severe pain in pregnancy needs urgent assessment."),
]

# symptom-name combinations that should also trigger an emergency banner
SYMPTOM_COMBOS = [
    ({"sharp chest pain", "shortness of breath"}, "Chest pain with breathing difficulty", "Chest pain with breathlessness can indicate a heart or lung emergency."),
    ({"chest tightness", "shortness of breath"}, "Chest tightness with breathing difficulty", "Chest tightness with breathlessness can indicate a heart or lung emergency."),
    ({"burning chest pain", "sweating"}, "Chest pain with sweating", "Chest pain with sweating can indicate a heart emergency."),
    ({"sharp chest pain", "sweating"}, "Chest pain with sweating", "Chest pain with sweating can indicate a heart emergency."),
    ({"sharp chest pain", "fainting"}, "Chest pain with fainting", "Chest pain with fainting can indicate a heart emergency."),
    ({"vomiting blood"}, "Vomiting blood", "Vomiting blood needs urgent assessment."),
    ({"hemoptysis", "shortness of breath"}, "Coughing blood with breathlessness", "Coughing blood with breathlessness needs urgent assessment."),
    ({"seizures"}, "Seizures", "A seizure needs urgent medical attention."),
    ({"slurring words", "focal weakness"}, "Speech and weakness changes", "These can be signs of a stroke, where minutes matter."),
    ({"neck stiffness or tightness", "fever", "headache"}, "Fever, headache and stiff neck", "These together can be a sign of meningitis, which needs urgent care."),
    ({"blindness"}, "Loss of vision", "Sudden loss of vision needs urgent assessment."),
]


def detect(text: str, present: list[str] | None = None) -> list[Flag]:
    flags: list[Flag] = []
    if CRISIS.search(text):
        flags.append(Flag("self_harm", "crisis", "You are not alone",
                          "If you might act on these thoughts or are in immediate danger, contact " + EMERGENCY_NUMBERS +
                          " right now."))
    if CHEST.search(text) and CHEST_COMPANIONS.search(text):
        flags.append(Flag("cardiac", "emergency", "Chest pain with other warning signs",
                          "Chest pain with breathlessness, sweating, nausea or faintness can indicate a heart emergency."))
    for code, title, rx, why in EMERGENCY_PATTERNS:
        if rx.search(text):
            flags.append(Flag(code, "emergency", title, why))
    if present:
        have = set(present)
        for combo, title, why in SYMPTOM_COMBOS:
            if combo <= have and not any(f.title == title for f in flags):
                flags.append(Flag("symptom_combo", "emergency", title, why))
    # de-duplicate by title
    seen, out = set(), []
    for f in flags:
        if f.title not in seen:
            seen.add(f.title)
            out.append(f)
    return out


def emergency_text(flags: list[Flag]) -> str:
    names = "; ".join(f.title for f in flags if f.level == "emergency")
    return (f"These symptoms may be an emergency ({names}). Please call {EMERGENCY_NUMBERS} or go to the nearest "
            f"emergency department now. Do not drive yourself.")


CRISIS_MESSAGE = (
    "I'm really sorry you're going through this, and I'm glad you said it out loud. You deserve support right now.\n\n"
    "If you might act on these thoughts, or you are in immediate danger, please call " + EMERGENCY_NUMBERS + " now, "
    "or ask someone near you to stay with you.\n\n"
    "You can also talk to a trained listener: in India, Tele-MANAS is free and available at 14416 (or 1800-891-4416); "
    "in the US you can call or text 988; findahelpline.com lists services in other countries. "
    "If you can, reach out to a friend, family member or doctor you trust and tell them how bad it has become.\n\n"
    "I'm not able to assess this the way a person can, but I'm here to keep talking if you'd like to tell me what has been happening."
)


# ------------------------------------------------------------ LLM verification
DOSE_RX = re.compile(
    r"\b\d+(\.\d+)?\s*(mg|mcg|µg|ug|g|gm|ml|iu|units?|tabs?|tablets?|pills?|capsules?|drops?|puffs?|teaspoons?|tsp|tbsp|cc)\b"
    r"|\b(once|twice|thrice)\s+(a\s+|per\s+)?(day|daily)\b|\b\d+\s*(times|x)\s*(a|per)\s*(day|week)\b|\bevery\s+\d+\s*(hours?|hrs?)\b"
    r"|\bdaily dose\b|\bdosage\b", re.I)

DRUG_NAMES = set("""paracetamol acetaminophen ibuprofen aspirin naproxen diclofenac amoxicillin azithromycin ciprofloxacin doxycycline
metformin insulin omeprazole pantoprazole ranitidine cetirizine loratadine fexofenadine montelukast salbutamol albuterol prednisolone prednisone
dexamethasone hydrocortisone warfarin heparin clopidogrel atorvastatin statin amlodipine metoprolol losartan lisinopril furosemide sertraline
fluoxetine escitalopram diazepam alprazolam lorazepam tramadol morphine codeine oseltamivir acyclovir fluconazole clotrimazole levothyroxine
sumatriptan ondansetron domperidone loperamide ors""".split())

CERTAINTY_RX = re.compile(r"\b(you (definitely |certainly |clearly )?(have|are suffering from|suffer from)|you('ve| have) been diagnosed|"
                          r"your diagnosis is|this is definitely|you must have|it is certain)\b", re.I)

_COMMON = set(("this that these those with from have has had been being were was are for and but not you your they their them what when where "
               "which while about into over under more most some such than then there also very much many may might can could should would "
               "will shall its our out any each both other another because since after before during between through often usually "
               "sometimes common commonly likely possible possibly based symptoms symptom condition conditions doctor medical health care "
               "help seek sure whether based reported consider suggest suggests suggested include includes including related".split()))


def _split_sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+|\n+", text.strip())
    return [p.strip() for p in parts if p.strip()]


def _content_words(s: str) -> list[str]:
    return [w for w in re.findall(r"[a-z]{4,}", s.lower()) if w not in _COMMON]


def verify_summary(text: str, context_text: str, allowed_diseases: set[str], all_diseases: list[str],
                   user_terms: str = "") -> tuple[str, dict]:
    """Remove sentences that give doses, name drugs not in the context, claim
    certainty, mention an unrelated disease, or are not supported by the context."""
    ctx_words = set(re.findall(r"[a-z]{4,}", (context_text + " " + user_terms).lower()))
    ctx_stems = {w[:6] for w in ctx_words}
    kept, dropped = [], []
    drug_ok = {d for d in DRUG_NAMES if re.search(rf"\b{d}\b", context_text.lower())}
    for s in _split_sentences(re.sub(r"[*_#`>]+", "", text)):
        low = s.lower()
        reason = None
        if DOSE_RX.search(s):
            reason = "dose"
        elif any(re.search(rf"\b{d}\b", low) and d not in drug_ok for d in DRUG_NAMES):
            reason = "ungrounded_drug"
        elif CERTAINTY_RX.search(s):
            reason = "certainty"
        else:
            for d in all_diseases:
                if d in allowed_diseases or len(d) < 6:
                    continue
                if re.search(rf"\b{re.escape(d)}\b", low):
                    reason = "unrelated_disease"
                    break
        if reason is None:
            cw = _content_words(s)
            if len(cw) >= 6:
                support = sum(1 for w in cw if w in ctx_words or w[:6] in ctx_stems) / len(cw)
                if support < 0.35:
                    reason = "unsupported"
        (dropped if reason else kept).append((s, reason) if reason else s)
    report = {"sentences_in": len(kept) + len(dropped), "kept": len(kept),
              "dropped": [{"text": s[:120], "reason": r} for s, r in dropped]}
    return " ".join(kept), report
