"""Knowledge base + BM25 retriever (no embedding model download needed).

Sources of knowledge
  kb/cards/*.md      curated disease cards (about / causes / self_care / treatment / see_doctor)
  kb/categories.md   body-system fallback cards
  kb/general.md      emergency signs, medicine safety, fever care ...
  auto profiles      for every disease WITHOUT a curated card, generated from the
                     model's own symptom statistics (so every prediction has an 'about')
Drop more .md files into kb/cards/ and restart to extend it.
"""
from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

FIELDS = ["about", "causes", "self_care", "treatment", "see_doctor"]
FIELD_TITLES = {"about": "About", "causes": "Common causes", "self_care": "Self-care",
                "treatment": "Treatment approaches", "see_doctor": "When to see a doctor"}

CATEGORY_RULES: list[tuple[str, str]] = [
    (r"cancer|carcinoma|sarcoma|lymphoma|melanoma|neoplasm|polyp", "cancer"),
    (r"pregnan|abortion|preeclampsia|hyperemesis|postpartum|uterine atony|ectopic", "pregnancy"),
    (r"vagin|vulv|menstru|ovari|uterine|cervic|endometri|pelvic|female genitalia|mastitis|fibroadenoma|leukorrhea|trichomon", "women's health"),
    (r"prostat|testic|testis|penis|erectile|epididym|balanitis|phimosis|(?<!fe)male genitalia|hydrocele|varicocele|gynecomastia", "men's health"),
    (r"poison|overdose|drug reaction", "poisoning"),
    (r"abuse|alcohol|withdrawal|smoking|substance|marijuana", "substance use"),
    (r"allerg|hay fever", "allergy"),
    (r"fracture|dislocation|injury|sprain|strain|crush|burn|concussion|wound|foreign body|tear|heat exhaustion|envenomation|bite", "injury"),
    (r"conjunctiv|cornea|retina|retinal|glaucoma|cataract|eyelid|blephar|chalazion|stye|iridocycl|pterygium|myopia|hyperopia|"
     r"astigmat|presbyop|macular|vitreous|orbital|endophthalm|eye|optic", "eye"),
    (r"otitis|ear |ear$|hearing|tinnitus|sinus|nasal|nose|laryn|pharyn|tonsil|throat|tracheitis|mastoid|labyrinth|meniere|eustachian|bppv|vertigo|vertical", "ear nose throat"),
    (r"dental|tooth|teeth|gum|oral|mouth|jaw|temporomandibular|sialo|mucositis|aphthous|thrush|teething|herpangina", "dental"),
    (r"acne|eczema|dermat|psoria|rash|skin|keratosis|wart|molluscum|impetigo|scabies|athlete|fungal infection|alopecia|hidradenitis|"
     r"rosacea|pityriasis|lipoma|sebaceous|scar|callus|intertrigo|nail|paronychia|pilonidal|hemangioma|shingles|cold sore|chickenpox|"
     r"exanthem|diaper|itching|pigment|onychomycosis|abscess|cyst", "skin"),
    (r"heart|cardiac|cardio|atrial|ventricular|arrhythm|angina|coronary|aort|valve|vein|venous|thromb|embol|arter|hypertens|hypotens|"
     r"tachycardia|bradycardia|pericard|endocard|vasculitis|lymphedema|sick sinus|premature", "cardiovascular"),
    (r"lung|pulmonary|bronch|asthma|copd|pneumo|pleural|respiratory|apnea|atelectasis|croup|sarcoid|tracheit|cold|flu$", "respiratory"),
    (r"gastro|gastric|bowel|intestin|colon|colitis|crohn|celiac|hernia|hemorrhoid|rectal|anal |anal$|perirectal|esoph|liver|hepat|cirrhosis|"
     r"gallstone|cholecyst|choledoch|pancrea|appendic|diverticul|constipation|ileus|peritonitis|ulcer|indigestion|lactose|vomiting|"
     r"abdominal|stomach|gerd|hiatal", "gastrointestinal"),
    (r"kidney|renal|urinary|bladder|urethr|cystitis|pyelo|incontinence|hydronephrosis", "urinary"),
    (r"brain|cerebral|stroke|epilep|seizure|migraine|headache|neuralg|neuro|nerve|palsy|parkinson|sclerosis|dementia|alzheimer|"
     r"hydroceph|tremor|restless|narcolepsy|myasthenia|intracranial|cranial|tic |spina bifida|meningitis|hemiplegia|hemorrhage|neuritis|mononeuritis", "neurological"),
    (r"depress|anxiety|panic|bipolar|schizo|psychotic|ptsd|stress|obsessive|personality|conduct|oppositional|adhd|attention deficit|autism|"
     r"asperger|eating disorder|insomnia|phobia|adjustment|impulse|psychosexual|neurosis|delirium|dysthymic|developmental", "mental health"),
    (r"arthritis|osteo|joint|bone|spondyl|spinal|back pain|lumbago|disc|disk|sciatica|tendin|bursitis|carpal|capsulitis|rotator|fasciitis|"
     r"gout|fibromyalgia|myositis|muscle|scoliosis|torticollis|ganglion|trigger finger|de quervain|thoracic outlet|polymyalgia|knee|"
     r"shoulder|ankle|hip|elbow|patella|chondro|pain disorder|chronic pain|complex regional", "musculoskeletal"),
    (r"thyroid|diabet|graves|glucose|hypoglyc|hyperkal|hypokal|hyponat|electrolyte|fluid overload|hypovolemia", "endocrine"),
    (r"anemia|sickle|thrombocytopenia|blood|aplastic|white blood|lymphadenitis", "blood"),
    (r"infection|sepsis|chlamydia|gonorrhea|herpes|virus|viral|bacterial|mononucleosis|lyme|scarlet|pinworm|strep|flu", "infection"),
]
_CAT = [(re.compile(p), c) for p, c in CATEGORY_RULES]


def categorize(name: str) -> str:
    for rx, cat in _CAT:
        if rx.search(name):
            return cat
    return "general"


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


_STOP = set("a an the and or of to in on for with is are was be been it its this that as at by from can may not you your they their "
            "than then also more most such which who often usually causes cause".split())


def tokens(text: str) -> list[str]:
    out = []
    for w in re.findall(r"[a-z0-9]+", text.lower()):
        if w in _STOP or len(w) < 2:
            continue
        if len(w) > 4 and w.endswith("ies"):
            w = w[:-3] + "y"
        elif len(w) > 3 and w.endswith("s") and not w.endswith("ss"):
            w = w[:-1]
        out.append(w)
    return out


@dataclass
class Chunk:
    id: str
    disease: str
    field: str
    text: str
    category: str
    auto: bool = False
    toks: Counter = field(default_factory=Counter, repr=False)
    length: int = 0


def parse_cards(path: Path) -> list[dict]:
    cards, cur = [], None
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.rstrip()
        if line.startswith("<!--") or not line.strip():
            continue
        if line.startswith("## "):
            cur = {"name": line[3:].strip().lower()}
            cards.append(cur)
        elif cur is not None and ":" in line:
            k, v = line.split(":", 1)
            cur[k.strip().lower()] = v.strip()
    return cards


class KnowledgeBase:
    def __init__(self, kb_dir: Path, engine=None):
        self.chunks: list[Chunk] = []
        self.cards: dict[str, dict] = {}
        self.category_cards: dict[str, dict] = {}
        self.general: dict[str, dict] = {}
        kb_dir = Path(kb_dir)
        for f in sorted((kb_dir / "cards").glob("*.md")):
            for c in parse_cards(f):
                self.cards[c["name"]] = c
        cat_file, gen_file = kb_dir / "categories.md", kb_dir / "general.md"
        if cat_file.exists():
            for c in parse_cards(cat_file):
                self.category_cards[c["name"].replace("category:", "")] = c
        if gen_file.exists():
            for c in parse_cards(gen_file):
                self.general[c["name"]] = c
        self.engine = engine
        self.curated = set(self.cards)
        self.auto_profiles: dict[str, str] = {}
        if engine is not None:
            for i, name in enumerate(engine.classes):
                if name in self.cards:
                    continue
                typ = engine.typical_symptoms(i, 6)
                sym = ", ".join(f"{s} ({round(r * 100)}%)" for s, r in typ)
                self.auto_profiles[name] = (
                    f"In this app's reference data, {name} is most often reported together with: {sym}. "
                    f"A detailed summary for this condition is not in the knowledge base yet, so general guidance for "
                    f"{categorize(name)} conditions is shown.")
        self._build()

    # ------------------------------------------------------------------ index
    def _add(self, id_, disease, fld, text, category, auto=False):
        toks = tokens(f"{disease} {text}")
        self.chunks.append(Chunk(id_, disease, fld, text, category, auto, Counter(toks), len(toks)))

    def _build(self):
        for name, c in self.cards.items():
            cat = c.get("category", categorize(name))
            for f in FIELDS:
                if c.get(f):
                    self._add(f"KB-{slug(name)}-{f}", name, f, c[f], cat)
        for name, text in self.auto_profiles.items():
            self._add(f"KB-{slug(name)}-about", name, "about", text, categorize(name), auto=True)
        for cat, c in self.category_cards.items():
            for f in ("about", "self_care", "see_doctor"):
                if c.get(f):
                    self._add(f"KB-cat-{slug(cat)}-{f}", f"category:{cat}", f, c[f], cat)
        for name, c in self.general.items():
            for f in ("about", "self_care", "see_doctor"):
                if c.get(f):
                    self._add(f"KB-{slug(name)}-{f}", name, f, c[f], "general")
        self.N = len(self.chunks)
        self.avgdl = sum(c.length for c in self.chunks) / max(self.N, 1)
        df: Counter = Counter()
        for c in self.chunks:
            df.update(c.toks.keys())
        self.idf = {t: math.log(1 + (self.N - n + 0.5) / (n + 0.5)) for t, n in df.items()}
        self.postings: dict[str, list[int]] = defaultdict(list)
        for i, c in enumerate(self.chunks):
            for t in c.toks:
                self.postings[t].append(i)

    # -------------------------------------------------------------- retrieval
    def search(self, query: str, disease: str | None = None, k: int = 6,
               k1: float = 1.4, b: float = 0.75) -> list[tuple[Chunk, float]]:
        q = tokens(query)
        scores: dict[int, float] = defaultdict(float)
        for t in set(q):
            idf = self.idf.get(t)
            if idf is None:
                continue
            for i in self.postings[t]:
                c = self.chunks[i]
                tf = c.toks[t]
                scores[i] += idf * tf * (k1 + 1) / (tf + k1 * (1 - b + b * c.length / self.avgdl))
        cat = categorize(disease) if disease else None
        for i in list(scores):
            c = self.chunks[i]
            if disease and c.disease == disease:
                scores[i] *= 3.0
            elif cat and c.disease == f"category:{cat}":
                scores[i] *= 1.5
        ranked = sorted(scores.items(), key=lambda kv: -kv[1])[:k]
        return [(self.chunks[i], s) for i, s in ranked]

    def context_for(self, disease: str, query: str, k: int = 5) -> list[Chunk]:
        """Chunks to ground an answer about `disease`. Always includes the disease's
        own chunks first (ranked by relevance to the query), then category/general."""
        hits = self.search(f"{disease} {query}", disease=disease, k=k + 4)
        own = [c for c, _ in hits if c.disease == disease]
        others = [c for c, _ in hits if c.disease != disease]
        # make sure the safety-critical chunk for this disease is present when it exists
        sd = next((c for c in self.chunks if c.disease == disease and c.field == "see_doctor"), None)
        out = own[:k]
        if sd and sd not in out:
            out.append(sd)
        for c in others:
            if len(out) >= k + 1:
                break
            out.append(c)
        if not out:
            out = [c for c, _ in hits[:k]]
        return out

    # ------------------------------------------------------------- display card
    def display_card(self, disease: str) -> dict:
        """Sections shown to the user for one disease (with source ids)."""
        cat = categorize(disease)
        card = self.cards.get(disease)
        fallback = self.category_cards.get(cat) or self.category_cards.get("general", {})
        sections = []
        for f in FIELDS:
            if card and card.get(f):
                sections.append({"title": FIELD_TITLES[f], "text": card[f], "source": f"KB-{slug(disease)}-{f}"})
            elif f == "about" and disease in self.auto_profiles:
                sections.append({"title": "About", "text": self.auto_profiles[disease], "source": f"KB-{slug(disease)}-about"})
            elif f in ("self_care", "see_doctor") and fallback.get(f):
                sections.append({"title": FIELD_TITLES[f], "text": fallback[f], "source": f"KB-cat-{slug(cat)}-{f}"})
        return {"disease": disease, "category": cat, "curated": disease in self.cards, "sections": sections}

    def stats(self) -> dict:
        return {"chunks": self.N, "curated_cards": len(self.cards), "auto_profiles": len(self.auto_profiles),
                "category_cards": len(self.category_cards), "general_docs": len(self.general)}
