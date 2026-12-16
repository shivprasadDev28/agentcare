#!/usr/bin/env python
"""Train the calibrated, weighted soft-voting ensemble.

    python ml/train.py --csv data/Final_Augmented_dataset_Diseases_and_Symptoms.csv

What it does
  1. load CSV (int8, ~90 MB in RAM)  -> drop exact duplicate rows
  2. drop never-occurring symptoms and diseases with < --min-per-class rows
  3. stratified 80 / 10 / 10 split  (train / validation / test)
  4. fit Bernoulli-NB, Softmax-LR, MLP and cosine k-NN on TRAIN
  5. tune ensemble weights + temperature on VALIDATION only
  6. report everything on the untouched TEST split
  7. write ml/artifacts/{model.npz, meta.json, metrics.json, per_class.csv}

Needs only numpy + pandas (+ scikit-learn for the stratified split helper).
"""
from __future__ import annotations

import argparse
import itertools
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from app.ml import models as M  # noqa: E402


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


# ------------------------------------------------------------------ metrics
def topk_acc(P, y, k):
    top = np.argpartition(-P, k - 1, axis=1)[:, :k]
    return float((top == y[:, None]).any(axis=1).mean())


def macro_f1(pred, y, K):
    tp = np.bincount(y[pred == y], minlength=K).astype(float)
    pp = np.bincount(pred, minlength=K).astype(float)
    sup = np.bincount(y, minlength=K).astype(float)
    prec = np.divide(tp, pp, out=np.zeros(K), where=pp > 0)
    rec = np.divide(tp, sup, out=np.zeros(K), where=sup > 0)
    f1 = np.divide(2 * prec * rec, prec + rec, out=np.zeros(K), where=(prec + rec) > 0)
    present = sup > 0
    return float(f1[present].mean()), float(prec[present].mean()), float(rec[present].mean())


def ece_bins(P, y, n_bins=15):
    conf = P.max(axis=1)
    pred = P.argmax(axis=1)
    ok = (pred == y).astype(float)
    edges = np.linspace(0, 1, n_bins + 1)
    ece, bins = 0.0, []
    for i in range(n_bins):
        m = (conf > edges[i]) & (conf <= edges[i + 1])
        if m.sum() == 0:
            continue
        gap = abs(ok[m].mean() - conf[m].mean())
        ece += m.mean() * gap
        bins.append({"lo": float(edges[i]), "hi": float(edges[i + 1]), "n": int(m.sum()),
                     "confidence": float(conf[m].mean()), "accuracy": float(ok[m].mean())})
    return float(ece), bins


def evaluate(P, y, K, eps=1e-3):
    Ps = (1 - eps) * P + eps / K  # smoothed only for NLL / Brier
    nll = float(-np.log(Ps[np.arange(len(y)), y]).mean())
    oh = np.zeros_like(P); oh[np.arange(len(y)), y] = 1
    brier = float(((Ps - oh) ** 2).sum(axis=1).mean())
    f1, prec, rec = macro_f1(P.argmax(1), y, K)
    ece, _ = ece_bins(P, y)
    return {"top1": float((P.argmax(1) == y).mean()), "top3": topk_acc(P, y, 3),
            "top5": topk_acc(P, y, 5), "macro_f1": f1, "macro_precision": prec,
            "macro_recall": rec, "nll": nll, "brier": brier, "ece": ece}


# ------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", default=str(ROOT / "data" / "Final_Augmented_dataset_Diseases_and_Symptoms.csv"))
    ap.add_argument("--out", default=str(ROOT / "ml" / "artifacts"))
    ap.add_argument("--min-per-class", type=int, default=30)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--epochs", type=int, default=20)
    ap.add_argument("--knn-k", type=int, default=25)
    ap.add_argument("--keep-min", type=float, default=0.3, help="augmentation: min fraction of symptoms kept")
    ap.add_argument("--aug-prob", type=float, default=0.8, help="augmentation: fraction of rows that are thinned")
    ap.add_argument("--subsample", type=int, default=0, help="smoke-test: use only N rows")
    a = ap.parse_args()
    if a.min_per_class < 10:
        sys.exit('--min-per-class must be >= 10 so every class appears in train/val/test')
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    t0 = time.time()

    # 1 ---- load
    log("loading", a.csv)
    cols = pd.read_csv(a.csv, nrows=0).columns
    df = pd.read_csv(a.csv, dtype={c: "int8" for c in cols[1:]})
    if a.subsample:
        df = df.sample(a.subsample, random_state=a.seed).reset_index(drop=True)
    n_raw = len(df)
    label_col = cols[0]
    sym_all = list(cols[1:])

    # data audit on the RAW file (numbers used in the paper / landing page)
    Xraw = df[sym_all].values
    key = pd.util.hash_pandas_object(pd.DataFrame(Xraw), index=False).values
    kd = pd.DataFrame({"k": key, "y": df[label_col].values})
    nun = kd.groupby("k")["y"].transform("nunique")
    audit = {
        "rows_raw": int(n_raw),
        "exact_duplicate_rows": int(df.duplicated().sum()),
        "rows_sharing_vector_with_other_disease": float((nun > 1).mean()),
        "rows_with_vector_seen_elsewhere": float(kd.duplicated("k", keep=False).mean()),
        "symptoms_per_row_mean": float(Xraw.sum(1).mean()),
        "diseases_raw": int(df[label_col].nunique()),
    }
    log("audit", audit)

    # leakage demo (BNB only): random split WITHOUT dedup
    rng = np.random.default_rng(a.seed)
    cls_raw = {c: i for i, c in enumerate(sorted(df[label_col].unique()))}
    yraw = df[label_col].map(cls_raw).values
    perm = rng.permutation(n_raw); cut = int(0.8 * n_raw)
    tr_i, te_i = perm[:cut], perm[cut:]
    bn = M.fit_bnb(Xraw[tr_i], yraw[tr_i], len(cls_raw))
    Pl = M.bnb_proba(Xraw[te_i], bn["logp1"], bn["logp0"], bn["logprior"])
    seen = pd.Series(key[te_i]).isin(set(key[tr_i])).mean()
    audit["leakage_demo"] = {"bnb_top1_random_split_no_dedup": float((Pl.argmax(1) == yraw[te_i]).mean()),
                             "test_rows_with_identical_vector_in_train": float(seen)}
    log("leakage demo", audit["leakage_demo"])
    del Xraw, Pl, bn, kd, key

    # 2 ---- clean
    df = df.drop_duplicates().reset_index(drop=True)
    n_dedup = len(df)
    vc = df[label_col].value_counts()
    keep = set(vc[vc >= a.min_per_class].index)
    df = df[df[label_col].isin(keep)].reset_index(drop=True)
    X = df[sym_all].values.astype(np.uint8)
    nz = X.sum(axis=0) > 0
    symptoms = [s for s, ok in zip(sym_all, nz) if ok]
    X = X[:, nz]
    classes = sorted(keep)
    cidx = {c: i for i, c in enumerate(classes)}
    y = df[label_col].map(cidx).values.astype(np.int64)
    K, F = len(classes), X.shape[1]
    del df
    log(f"rows raw={n_raw} dedup={n_dedup} kept={len(X)}  classes={K}/{len(vc)}  symptoms={F}/{len(sym_all)}")

    # 3 ---- split
    from sklearn.model_selection import train_test_split
    idx = np.arange(len(X))
    i_tr, i_tmp = train_test_split(idx, test_size=0.2, stratify=y, random_state=a.seed)
    i_va, i_te = train_test_split(i_tmp, test_size=0.5, stratify=y[i_tmp], random_state=a.seed)
    Xtr, ytr, Xva, yva, Xte, yte = X[i_tr], y[i_tr], X[i_va], y[i_va], X[i_te], y[i_te]
    log(f"split train={len(Xtr)} val={len(Xva)} test={len(Xte)}")

    # 4 ---- base learners
    log("fitting Bernoulli NB")
    bnb = M.fit_bnb(Xtr, ytr, K)
    f_nb_full = lambda Z: M.bnb_proba(Z, bnb["logp1"], bnb["logp0"], bnb["logprior"])
    f_nb_obs = lambda Z: M.bnb_proba_observed(Z, bnb["logp1"], bnb["logprior"])

    log("fitting Softmax regression (partial-report augmentation)")
    lr = M.NumpyNet(F, K, hidden=(), seed=a.seed).fit(
        Xtr, ytr, Xva, yva, epochs=a.epochs, lr=2e-2, l2=1e-7, keep_min=a.keep_min, aug_prob=a.aug_prob,
        seed=a.seed, log=log, name="lr")

    log("fitting MLP (partial-report augmentation)")
    mlp = M.NumpyNet(F, K, hidden=(256,), seed=a.seed).fit(
        Xtr, ytr, Xva, yva, epochs=a.epochs, lr=3e-3, l2=1e-7, keep_min=a.keep_min, aug_prob=a.aug_prob,
        seed=a.seed, log=log, name="mlp")

    Xtr_f = Xtr.astype(np.float32)
    tr_norm = np.sqrt(np.maximum(Xtr_f.sum(axis=1), 1.0))
    f_knn = lambda Z: M.knn_proba(Z, Xtr_f, tr_norm, ytr, K, k=a.knn_k)

    names = ["Naive Bayes (absent=0)", "Naive Bayes (observed-only)", "Logistic Regression", "MLP", "k-NN"]
    fns = [f_nb_full, f_nb_obs, lambda Z: lr.proba(Z), lambda Z: mlp.proba(Z), f_knn]

    # evaluation sets: full reports, "3 symptoms only", "half of the symptoms"
    prng = np.random.default_rng(a.seed + 1)
    n_part = 6000
    sub_te = prng.choice(len(Xte), size=min(n_part, len(Xte)), replace=False)
    sets_te = {"full": (Xte, yte),
               "partial_3": (M.partial_view(Xte[sub_te], "p3", prng), yte[sub_te]),
               "partial_50": (M.partial_view(Xte[sub_te], "p50", prng), yte[sub_te])}
    # validation for tuning = realistic mix (1/3 full, 1/3 three-symptom, 1/3 half)
    nv = min(9000, len(Xva)) // 3 * 3
    vi = prng.choice(len(Xva), size=nv, replace=False)
    parts = np.array_split(vi, 3)
    Xva_mix = np.vstack([Xva[parts[0]], M.partial_view(Xva[parts[1]], "p3", prng), M.partial_view(Xva[parts[2]], "p50", prng)])
    yva_mix = np.concatenate([yva[p] for p in parts])

    log("predicting validation mix")
    Pva = [f(Xva_mix) for f in fns]
    P_te = {}
    for sname, (Xs, ys) in sets_te.items():
        log("predicting test:", sname, len(Xs))
        P_te[sname] = [f(Xs) for f in fns]

    # 5 ---- ensemble weights + temperature (validation mix only)
    log("tuning ensemble weights on validation mix")
    best_w, best_nll = None, np.inf
    step = 0.1
    n_m = len(Pva)
    grid = [w for w in itertools.product(np.arange(0, 1 + 1e-9, step), repeat=n_m - 1) if sum(w) <= 1 + 1e-9]
    for wk in grid:
        w = list(wk) + [1 - sum(wk)]
        P = M.mix(Pva, w)
        Ps = 0.999 * P + 0.001 / K
        nll = float(-np.log(Ps[np.arange(len(yva_mix)), yva_mix]).mean())
        if nll < best_nll:
            best_nll, best_w = nll, w
    best_w = [float(round(x, 4)) for x in best_w]
    log("weights", dict(zip(names, best_w)), "val_nll", round(best_nll, 4))

    Pens_va = M.mix(Pva, best_w)
    bestT, bestT_nll = 1.0, np.inf
    for T in np.arange(0.5, 3.01, 0.05):
        Pt = M.temper(Pens_va, float(T))
        nll = float(-np.log(Pt[np.arange(len(yva_mix)), yva_mix] + 1e-9).mean())
        if nll < bestT_nll:
            bestT, bestT_nll = float(T), nll
    bestT = round(bestT, 3)
    log("temperature", bestT)

    # 6 ---- test report
    log("evaluating on test")
    metrics = {"eval_sets": {"full": f"all {len(Xte)} held-out rows",
                             "partial_3": f"{len(sub_te)} held-out rows, only 3 random symptoms kept",
                             "partial_50": f"{len(sub_te)} held-out rows, 50% of symptoms kept"}}
    for sname, (Xs, ys) in sets_te.items():
        res = {}
        for n, P in zip(names, P_te[sname]):
            res[n] = evaluate(P, ys, K)
        Pe = M.mix(P_te[sname], best_w)
        res["Ensemble (weighted soft vote)"] = evaluate(Pe, ys, K)
        res["Ensemble + temperature calibration"] = evaluate(M.temper(Pe, bestT), ys, K)
        metrics[sname] = res
        for n, v in res.items():
            log(f"[{sname}] {n:36s}", {k: round(x, 3) for k, x in v.items() if k in ('top1', 'top3', 'top5', 'macro_f1', 'ece')})
    metrics["models"] = metrics["full"]          # backwards-compatible key
    Pens_te = M.mix(P_te["full"], best_w)
    Pcal_te = M.temper(Pens_te, bestT)
    metrics["reliability_uncalibrated"] = ece_bins(Pens_te, yte)[1]
    metrics["reliability_calibrated"] = ece_bins(Pcal_te, yte)[1]
    P3 = M.temper(M.mix(P_te["partial_3"], best_w), bestT)
    metrics["reliability_calibrated_partial_3"] = ece_bins(P3, sets_te["partial_3"][1])[1]

    def selective(P, y):
        conf = P.max(1); ok = P.argmax(1) == y
        return [{"conf_threshold": t, "coverage": float((conf >= t).mean()),
                 "top1_when_answered": float(ok[conf >= t].mean()) if (conf >= t).any() else None}
                for t in (0.3, 0.5, 0.7, 0.9)]
    metrics["selective_full"] = selective(Pcal_te, yte)
    metrics["selective_partial_3"] = selective(P3, sets_te["partial_3"][1])

    # per class (full reports)
    pred = Pcal_te.argmax(1)
    top3 = np.argpartition(-Pcal_te, 2, axis=1)[:, :3]
    pc = pd.DataFrame({
        "disease": classes,
        "train_rows": np.bincount(ytr, minlength=K),
        "test_rows": np.bincount(yte, minlength=K),
        "top1_recall": [float((pred[yte == c] == c).mean()) if (yte == c).any() else np.nan for c in range(K)],
        "top3_recall": [float((top3[yte == c] == c).any(axis=1).mean()) if (yte == c).any() else np.nan for c in range(K)],
    })
    pc.to_csv(out / "per_class.csv", index=False)

    # 7 ---- artifacts
    log("writing artifacts")
    np.savez_compressed(
        out / "model.npz",
        bnb_logp1=bnb["logp1"], bnb_logp0=bnb["logp0"], bnb_logprior=bnb["logprior"], p1=bnb["p1"],
        lr_W=lr.W[0], lr_b=lr.b[0],
        mlp_W1=mlp.W[0], mlp_b1=mlp.b[0], mlp_W2=mlp.W[1], mlp_b2=mlp.b[1],
        knn_bits=np.packbits(Xtr, axis=1), knn_y=ytr.astype(np.int16), knn_k=np.int32(a.knn_k),
        ens_w=np.array(best_w, dtype=np.float32), temperature=np.float32(bestT),
        class_prior_train=np.bincount(ytr, minlength=K).astype(np.int32),
    )
    summ = lambda sname: {k: metrics[sname]["Ensemble + temperature calibration"][k] for k in ("top1", "top3", "top5", "macro_f1", "ece")}
    meta = {
        "created": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "classes": classes, "symptoms": symptoms, "n_features": F, "n_classes": K,
        "model_names": names, "ensemble_weights": dict(zip(names, best_w)), "temperature": bestT,
        "config": {"min_per_class": a.min_per_class, "seed": a.seed, "epochs": a.epochs, "knn_k": a.knn_k,
                   "split": "stratified 80/10/10", "augmentation": f"partial-report: keep_min={a.keep_min}, prob={a.aug_prob}",
                   "tuning_set": "validation mix (1/3 full, 1/3 three-symptom, 1/3 half-symptom)"},
        "data": {**audit, "rows_after_dedup": int(n_dedup), "rows_used": int(len(X)),
                 "diseases_kept": K, "diseases_dropped": int(len(vc) - K),
                 "symptoms_kept": F, "symptoms_dropped_zero": int(len(sym_all) - F),
                 "train_rows": int(len(Xtr)), "val_rows": int(len(Xva)), "test_rows": int(len(Xte))},
        "test_summary": summ("full"), "test_summary_partial_3": summ("partial_3"), "test_summary_partial_50": summ("partial_50"),
    }
    (out / "meta.json").write_text(json.dumps(meta, indent=1))
    (out / "metrics.json").write_text(json.dumps({**metrics, "audit": audit}, indent=1))
    log(f"done in {time.time() - t0:.0f}s -> {out}")


if __name__ == "__main__":
    main()
