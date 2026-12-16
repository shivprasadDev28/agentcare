"""Runtime prediction engine: loads ml/artifacts and serves predictions."""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from . import models as M
from .demographics import plausibility_mask


@dataclass
class Prediction:
    probs: np.ndarray              # calibrated, demographic-filtered, shape (K,)
    per_model: list[np.ndarray]    # filtered per-model probabilities, each (K,)
    ensemble_raw: np.ndarray       # before temperature scaling


class Engine:
    def __init__(self, artifact_dir: Path):
        artifact_dir = Path(artifact_dir)
        self.meta = json.loads((artifact_dir / "meta.json").read_text())
        z = np.load(artifact_dir / "model.npz")
        self.classes: list[str] = self.meta["classes"]
        self.symptoms: list[str] = self.meta["symptoms"]
        self.K, self.F = len(self.classes), len(self.symptoms)
        self.sym_index = {s: i for i, s in enumerate(self.symptoms)}
        self.class_index = {c: i for i, c in enumerate(self.classes)}
        self.model_names: list[str] = self.meta["model_names"]
        self.p1 = z["p1"].astype(np.float32)
        self._bnb = (z["bnb_logp1"], z["bnb_logp0"], z["bnb_logprior"])
        self._lr = (z["lr_W"], z["lr_b"])
        self._mlp = (z["mlp_W1"], z["mlp_b1"], z["mlp_W2"], z["mlp_b2"])
        bits = z["knn_bits"]
        self._knn_X = np.unpackbits(bits, axis=1)[:, : self.F].astype(np.float32)
        self._knn_y = z["knn_y"].astype(np.int64)
        self._knn_norm = np.sqrt(np.maximum(self._knn_X.sum(axis=1), 1.0))
        self._knn_k = int(z["knn_k"])
        self.weights = [float(w) for w in z["ens_w"]]
        self.T = float(z["temperature"])
        self.train_counts = z["class_prior_train"]

    # ------------------------------------------------------------------ core
    def vector(self, present: list[str]) -> np.ndarray:
        x = np.zeros((1, self.F), dtype=np.float32)
        for s in present:
            i = self.sym_index.get(s)
            if i is not None:
                x[0, i] = 1.0
        return x

    def _base_probs(self, x: np.ndarray) -> list[np.ndarray]:
        logp1, logp0, logprior = self._bnb
        return [
            M.bnb_proba(x, logp1, logp0, logprior),            # Naive Bayes (absent = 0)
            M.bnb_proba_observed(x, logp1, logprior),          # Naive Bayes (observed-only)
            M.softmax(x @ self._lr[0] + self._lr[1]),          # Logistic regression
            self._mlp_proba(x),                                # MLP
            M.knn_proba(x, self._knn_X, self._knn_norm, self._knn_y, self.K, k=self._knn_k),
        ]

    def _mlp_proba(self, x: np.ndarray) -> np.ndarray:
        W1, b1, W2, b2 = self._mlp
        h = np.maximum(x @ W1 + b1, 0)
        return M.softmax(h @ W2 + b2)

    def predict(self, present: list[str], age: int | None = None, gender: str | None = None) -> Prediction:
        x = self.vector(present)
        base = self._base_probs(x)
        mask = plausibility_mask(self.classes, age, gender)

        def filt(p: np.ndarray) -> np.ndarray:
            q = p * mask[None, :]
            s = q.sum(axis=1, keepdims=True)
            return q / s if s.min() > 0 else p

        ens = filt(M.mix(base, self.weights))
        cal = M.temper(ens, self.T)
        return Prediction(probs=cal[0], per_model=[filt(p)[0] for p in base], ensemble_raw=ens[0])

    # ------------------------------------------------------------- utilities
    def top(self, probs: np.ndarray, k: int = 3) -> list[tuple[int, float]]:
        idx = np.argsort(-probs)[:k]
        return [(int(i), float(probs[i])) for i in idx]

    def next_symptom(self, probs: np.ndarray, exclude: set[str], top_n: int = 25):
        """Pick the symptom with the highest expected information gain (bits)
        about which of the current top-N diseases is the right one."""
        idx = np.argsort(-probs)[:top_n]
        q = probs[idx].astype(np.float64)
        q /= q.sum()
        P = np.clip(self.p1[idx].astype(np.float64), 1e-4, 1 - 1e-4)  # (n, F)

        def ent(m):  # m: (n, F) unnormalised, column-normalise then entropy
            m = m / m.sum(axis=0, keepdims=True)
            return -(m * np.log2(np.maximum(m, 1e-12))).sum(axis=0)

        h0 = float(-(q * np.log2(np.maximum(q, 1e-12))).sum())
        ps = q @ P
        h_yes = ent(q[:, None] * P)
        h_no = ent(q[:, None] * (1 - P))
        gain = h0 - (ps * h_yes + (1 - ps) * h_no)
        for s in exclude:
            i = self.sym_index.get(s)
            if i is not None:
                gain[i] = -np.inf
        j = int(np.argmax(gain))
        return self.symptoms[j], float(gain[j])

    def typical_symptoms(self, cls: int, n: int = 8) -> list[tuple[str, float]]:
        row = self.p1[cls]
        order = np.argsort(-row)[:n]
        return [(self.symptoms[i], float(row[i])) for i in order if row[i] > 0.05]

    def explain(self, cls: int, present: list[str], probs: np.ndarray, n_missing: int = 4) -> dict:
        """Which of the user's symptoms point to this disease, and which typical
        symptoms of it were not mentioned."""
        bg = (probs[:, None] * self.p1).sum(axis=0)  # symptom rate under the current posterior
        ev = []
        for s in present:
            i = self.sym_index.get(s)
            if i is None:
                continue
            rate = float(self.p1[cls, i])
            lift = rate / max(float(bg[i]), 1e-4)
            ev.append({"symptom": s, "rate": round(rate, 3), "lift": round(lift, 2)})
        ev.sort(key=lambda e: -e["lift"])
        have = set(present)
        row = self.p1[cls]
        miss = [(self.symptoms[i], float(row[i])) for i in np.argsort(-row)[:30]
                if self.symptoms[i] not in have and row[i] >= 0.25][:n_missing]
        return {"evidence": ev, "typical_not_reported": [{"symptom": s, "rate": round(r, 3)} for s, r in miss]}
