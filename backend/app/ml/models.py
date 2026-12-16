"""Pure-numpy implementations of the four base learners used by the ensemble.

The same code is used by ml/train.py (training) and by the web backend
(inference). Keeping inference in numpy means the app has no scikit-learn or
pickle version problems on the user's machine, and loads in about a second.

Base learners
-------------
* Bernoulli Naive Bayes      (closed-form counts)
* Softmax (multinomial LR)   (numpy + Adam)
* MLP, one hidden layer      (numpy + Adam)
* Cosine k-NN                (similarity-weighted vote)
"""
from __future__ import annotations

import numpy as np

EPS = 1e-9


# ----------------------------------------------------------------- helpers
def softmax(z: np.ndarray) -> np.ndarray:
    z = z - z.max(axis=1, keepdims=True)
    e = np.exp(z)
    return e / e.sum(axis=1, keepdims=True)


def log_softmax(z: np.ndarray) -> np.ndarray:
    z = z - z.max(axis=1, keepdims=True)
    return z - np.log(np.exp(z).sum(axis=1, keepdims=True))


# ------------------------------------------------------- Bernoulli naive Bayes
def fit_bnb(X: np.ndarray, y: np.ndarray, n_classes: int, alpha: float = 0.5):
    """Return dict(logp1, logp0, logprior, p1). X is (n, F) of 0/1."""
    n, f = X.shape
    order = np.argsort(y, kind="stable")
    ys = y[order]
    starts = np.searchsorted(ys, np.arange(n_classes))
    n_c = np.bincount(y, minlength=n_classes).astype(np.float64)
    starts = np.minimum(starts, n - 1)
    counts = np.add.reduceat(X[order].astype(np.int32), starts, axis=0).astype(np.float64)
    counts[n_c == 0] = 0.0  # reduceat returns garbage for empty segments
    p1 = (counts + alpha) / (n_c[:, None] + 2 * alpha)
    prior = np.maximum(n_c / n_c.sum(), 1e-12)
    return {
        "p1": p1.astype(np.float32),
        "logp1": np.log(p1).astype(np.float32),
        "logp0": np.log1p(-p1).astype(np.float32),
        "logprior": np.log(prior).astype(np.float32),
    }


def bnb_proba(X: np.ndarray, logp1, logp0, logprior) -> np.ndarray:
    """Classic Bernoulli NB: an unmentioned symptom counts as ABSENT."""
    X = X.astype(np.float32, copy=False)
    joint = logprior[None, :] + X @ (logp1 - logp0).T + logp0.sum(axis=1)[None, :]
    return softmax(joint)


def bnb_proba_observed(X: np.ndarray, logp1, logprior, temp: float = 1.0) -> np.ndarray:
    """Observed-only NB: an unmentioned symptom is UNKNOWN (marginalised out).
    Only the symptoms the user actually reported contribute evidence. This matches
    how people describe illness (a few symptoms, not a full checklist)."""
    X = X.astype(np.float32, copy=False)
    joint = logprior[None, :] + (X @ logp1.T) / temp
    return softmax(joint)


def partial_view(X: np.ndarray, mode: str, rng: np.random.Generator) -> np.ndarray:
    """Hide symptoms to imitate partial reporting. mode: 'p3' keeps at most 3
    random symptoms, 'p50' keeps half (at least 1), 'full' returns X."""
    if mode == "full":
        return X.copy()
    out = np.zeros_like(X)
    for i in range(len(X)):
        on = np.flatnonzero(X[i])
        if len(on) == 0:
            continue
        k = min(3, len(on)) if mode == "p3" else max(1, int(round(0.5 * len(on))))
        out[i, rng.choice(on, size=k, replace=False)] = 1
    return out


# ------------------------------------------------------------- dense network
class NumpyNet:
    """Fully-connected net. hidden=() gives multinomial logistic regression."""

    def __init__(self, n_in: int, n_out: int, hidden=(256,), seed: int = 0):
        rng = np.random.default_rng(seed)
        sizes = [n_in, *hidden, n_out]
        self.W, self.b = [], []
        for i in range(len(sizes) - 1):
            scale = np.sqrt(2.0 / sizes[i]) if i < len(sizes) - 2 else 0.01
            self.W.append((rng.standard_normal((sizes[i], sizes[i + 1])) * scale).astype(np.float32))
            self.b.append(np.zeros(sizes[i + 1], dtype=np.float32))

    # inference -----------------------------------------------------------
    def logits(self, X: np.ndarray) -> np.ndarray:
        h = X.astype(np.float32, copy=False)
        for i, (W, b) in enumerate(zip(self.W, self.b)):
            h = h @ W + b
            if i < len(self.W) - 1:
                np.maximum(h, 0, out=h)
        return h

    def proba(self, X: np.ndarray) -> np.ndarray:
        return softmax(self.logits(X))

    # training ------------------------------------------------------------
    def fit(self, Xtr, ytr, Xva, yva, epochs=20, lr=3e-3, batch=1024, l2=1e-6,
            keep_min=0.3, aug_prob=0.8, patience=3, seed=0, log=print, name="net"):
        rng = np.random.default_rng(seed)
        n = len(Xtr)
        mW = [np.zeros_like(w) for w in self.W]; vW = [np.zeros_like(w) for w in self.W]
        mb = [np.zeros_like(b) for b in self.b]; vb = [np.zeros_like(b) for b in self.b]
        b1, b2, step = 0.9, 0.999, 0
        best, best_state, bad = np.inf, None, 0
        for ep in range(epochs):
            cur_lr = lr * (0.85 ** ep)
            perm = rng.permutation(n)
            for s in range(0, n, batch):
                idx = perm[s:s + batch]
                xb = Xtr[idx].astype(np.float32)
                if aug_prob > 0:  # partial-report augmentation: hide 0..(1-keep_min) of the symptoms
                    keep = rng.uniform(keep_min, 1.0, size=(len(idx), 1))
                    drop = (rng.random(xb.shape) >= keep) & (rng.random((len(idx), 1)) < aug_prob)
                    aug = xb * (~drop)
                    empty = aug.sum(axis=1) == 0      # never leave a row with no symptom at all
                    aug[empty] = xb[empty]
                    xb = aug
                yb = ytr[idx]
                # forward
                acts = [xb]
                h = xb
                for i, (W, b) in enumerate(zip(self.W, self.b)):
                    h = h @ W + b
                    if i < len(self.W) - 1:
                        np.maximum(h, 0, out=h)
                    acts.append(h)
                p = softmax(h)
                p[np.arange(len(yb)), yb] -= 1.0
                d = p / len(yb)
                # backward + Adam
                step += 1
                for i in range(len(self.W) - 1, -1, -1):
                    gW = acts[i].T @ d + l2 * self.W[i]
                    gb = d.sum(axis=0)
                    if i > 0:
                        d = (d @ self.W[i].T) * (acts[i] > 0)
                    for (par, g, m, v) in ((self.W, gW, mW, vW), (self.b, gb, mb, vb)):
                        m[i] = b1 * m[i] + (1 - b1) * g
                        v[i] = b2 * v[i] + (1 - b2) * g * g
                        mh = m[i] / (1 - b1 ** step)
                        vh = v[i] / (1 - b2 ** step)
                        par[i] -= (cur_lr * mh / (np.sqrt(vh) + 1e-8)).astype(np.float32)
            pv = self.proba(Xva)
            nll = float(-np.log(pv[np.arange(len(yva)), yva] + EPS).mean())
            acc = float((pv.argmax(1) == yva).mean())
            log(f"  [{name}] epoch {ep + 1}/{epochs} val_nll={nll:.4f} val_top1={acc:.4f} lr={cur_lr:.5f}")
            if nll < best - 1e-4:
                best, bad = nll, 0
                best_state = ([w.copy() for w in self.W], [b.copy() for b in self.b])
            else:
                bad += 1
                if bad >= patience:
                    log(f"  [{name}] early stop")
                    break
        if best_state:
            self.W, self.b = best_state
        return self


# ------------------------------------------------------------------- k-NN
def knn_proba(Xq: np.ndarray, Xtr: np.ndarray, tr_norm: np.ndarray, ytr: np.ndarray,
              n_classes: int, k: int = 25, power: float = 4.0, chunk: int = 256) -> np.ndarray:
    """Cosine-similarity weighted k-NN. Xtr float32 (N,F); tr_norm = sqrt(row sums)."""
    Xq = Xq.astype(np.float32, copy=False)
    qn = np.sqrt(np.maximum(Xq.sum(axis=1), 1.0))
    out = np.zeros((len(Xq), n_classes), dtype=np.float32)
    k = min(k, len(Xtr) - 1)
    for s in range(0, len(Xq), chunk):
        q = Xq[s:s + chunk]
        sims = q @ Xtr.T
        sims /= qn[s:s + chunk, None]
        sims /= tr_norm[None, :]
        idx = np.argpartition(-sims, k, axis=1)[:, :k]
        w = np.take_along_axis(sims, idx, axis=1) ** power
        lab = ytr[idx]
        rows = np.arange(len(q))
        for j in range(k):
            np.add.at(out[s:s + len(q)], (rows, lab[:, j]), w[:, j])
    tot = out.sum(axis=1, keepdims=True)
    tot[tot == 0] = 1.0
    out /= tot
    return out


# ---------------------------------------------------------- ensemble + calib
def mix(probs: list[np.ndarray], weights) -> np.ndarray:
    out = np.zeros_like(probs[0], dtype=np.float32)
    for p, w in zip(probs, weights):
        out += np.float32(w) * p
    out /= out.sum(axis=1, keepdims=True)
    return out


def temper(p: np.ndarray, T: float) -> np.ndarray:
    """Temperature scaling on a probability matrix: p^(1/T) renormalised."""
    lp = np.log(np.maximum(p, EPS)) / T
    return softmax(lp.astype(np.float32))
