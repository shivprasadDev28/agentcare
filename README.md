# AgentCare: agentic symptom checker (prototype)

A chat assistant that listens to symptoms in plain language, asks the most useful follow-up questions,
predicts likely conditions with a calibrated ML ensemble, and explains them from a curated knowledge base.
Runs fully on your computer: FastAPI + SQLite backend, Tailwind web UI, React Native (Expo) Android app,
and a local LLM (`qwen2.5:3b-instruct` through Ollama). CPU only, 16 GB RAM is enough.

> **Not a medical device.** It gives general information from patterns in a reference dataset.
> It cannot diagnose, and it must not be used for real medical decisions.

---------------------------------------------------------------------------------------------------

## 1. Quick start

Requirements: Python 3.10+, optionally [Ollama](https://ollama.com) and Node 20+ (phone app only).

**Windows**
```
scripts\setup.bat          :: one time: venv + packages + checks
scripts\run.bat            :: starts http://localhost:8000
```
**Linux / macOS**
```
scripts/setup.sh
scripts/run.sh
```
Open <http://localhost:8000>: landing page → Register → Sign in → chat.

**LLM (recommended).** You already have the model. Confirm with `ollama list`; the name must read
`qwen2.5:3b-instruct`. If your name differs, set `OLLAMA_MODEL` in `.env`.
Without Ollama the app still works in **offline mode** (rule-based symptom reading, template summaries) and the
chat header shows which mode is active.

Settings live in `.env` (copy of `.env.example`). Everything is optional.

## 2. Android phone over USB (adb reverse)

1. Phone: enable Developer options → USB debugging, connect the cable, accept the prompt.
2. Install **Expo Go** on the phone. This project uses **Expo SDK 57**, so Expo Go must support SDK 57
   (update it from the Play Store if the app refuses to open).
3. Keep the backend running (`scripts/run.*`), then in a second terminal:
   ```
   scripts\mobile.bat        (Windows)        scripts/mobile.sh   (Linux/macOS)
   ```
   This runs `adb reverse tcp:8000 tcp:8000` (backend) and `tcp:8081` (Metro), installs packages on first run,
   and starts Expo on `localhost`, so no Wi-Fi is needed.
4. Run `scripts/adb_reverse.*` again whenever you re-plug the cable.

Wi-Fi instead of USB: set `HA_HOST=0.0.0.0` in `.env`, start Expo with
`EXPO_PUBLIC_API_URL=http://<computer-LAN-IP>:8000`, and allow port 8000 in your firewall.

## 3. What happens when you send a message

```
message ─► 1 Safety scan (emergency / crisis rules)
        ─► 2 Understand symptoms   (LLM picks from a shortlist + rule-based matcher; handles "no fever")
        ─► 3 Predict               (5-model ensemble, calibrated, filtered by age and sex)
        ─► 4a Not sure yet? ask the single question with the highest information gain (max 5)
        ─► 4b Sure enough, or budget used: explain → retrieve KB passages → LLM writes a short summary
        ─► 5 Verify (removes drug names, doses, claims not supported by the KB) → result card
```
Every step is streamed to the UI (live progress list) and stored in `agent_traces` for your evaluation chapter.
If the LLM is slow or down, the turn falls back to templates instead of failing. If the browser disconnects
mid-answer, the server still finishes and saves it; reopening the chat shows it.

| Part | Where |
|---|---|
| API, SSE streaming, per-chat lock | `backend/app/main.py` |
| Orchestrator + agents | `backend/app/agents/` (orchestrator, extractor, reporter) |
| Safety rules + summary verifier | `backend/app/safety.py` |
| Ensemble, calibration, information gain | `backend/app/ml/` |
| Knowledge base + retrieval (BM25-style) | `kb/`, `backend/app/rag/retriever.py` |
| Auth (scrypt, hashed session tokens, login throttle) | `backend/app/auth.py` |
| Database | `backend/schema.sql` (SQLite, created automatically) |
| Web UI | `web/` (Tailwind CDN needs internet on first load) |
| Android app | `mobile/` |
| Training | `ml/train.py` |

## 4. The model: what it is and what the numbers mean

Trained on `Final_Augmented_dataset_Diseases_and_Symptoms.csv`:
246,945 rows → **57,298 exact duplicates removed** → diseases with at least 30 rows kept →
**483 diseases, 314 symptoms**. Stratified train/validation/test split (80/10/10), fixed seed 42.
Duplicates are removed *before* splitting; otherwise 44% of test rows would have an identical twin in training.

Held-out test results of the shipped model (re-running `ml/train.py` reproduced them within ±0.3 points):

| Input given | Top-1 | Top-3 | Top-5 |
|---|---|---|---|
| Full symptom list | 83.4% | 95.1% | 97.7% |
| Only 3 symptoms | 58.7% | 84.1% | 92.2% |
| Half the symptoms | 51.6% | 75.0% | 84.5% |

Honest reading of these numbers:

* **The ensemble does not beat its best member.** With full lists, Naive Bayes, logistic regression, the MLP and the
  ensemble all land at 83–84% top-1. The learned weights are MLP 0.6, Naive Bayes 0.3 + 0.1, logistic regression 0,
  k-NN 0. Temperature scaling did not improve calibration on the test set (ECE 0.016 → 0.018). Report this as is.
* **About 16% of rows have a symptom pattern shared by several diseases**, so no model can reach 100% here.
* **Calibration is only calibration against this dataset.** The data is partly synthetic and very regular. Example:
  every one of the 80 training rows containing *fever + headache + ache all over + decreased appetite* is labelled
  strep throat, so the app answers "strep throat, about 99%". Models agree because the data says so, not because
  medicine does. Never present these percentages as clinical probabilities.
* Dengue, malaria, typhoid and tuberculosis are not among the 483 diseases (too few rows).
* Age and gender are not features of the dataset. They only apply a rule-based filter
  (for example pregnancy conditions are excluded for men) and personalise the text.

Retrain: put the CSV in `data/` and run `scripts/train.bat` / `scripts/train.sh` (about 6 minutes on one CPU core).
The app loads plain NumPy arrays (`ml/artifacts/model.npz`), so there is no scikit-learn or pickle version problem.

## 5. Knowledge base

`kb/cards/*.md` holds **161 hand-written disease cards** (format: `## disease`, then `category:`, `about:`, `causes:`,
`self_care:`, `treatment:`, `see_doctor:`). The remaining 322 diseases get an automatic profile built from the
dataset (their most typical symptoms) plus a category fallback card (`kb/categories.md`). Emergency and general
guidance are in `kb/general.md`. `kb/synonyms.json` maps everyday phrases ("tummy ache", "loose motions") to dataset symptoms.
Edit the files and restart; names must match the dataset spelling (the tests check this).

**The cards are not clinician-reviewed.** Treat them as a prototype. Have a clinician review them before you claim
medical accuracy in a paper. The tests only verify that cards match disease names and contain no doses.

## 6. Tests

```
scripts\test.bat        (or scripts/test.sh)   # 51 backend tests: auth, chats, agents, safety, ML, KB, mock LLM
cd tests_ui && npm install && npm test         # headless UI tests (see tests_ui/README.md)
cd mobile && npm install && npm run typecheck  # strict TypeScript
```

Verified while building: backend tests (51), a live-server journey (register → login → chat → follow-ups → result →
Q&A → emergency → rename/delete → logout), 22 headless UI checks (including an HTML-injection attempt), strict
TypeScript on the app, and a successful Android bundle build (Metro).

**Not verified here, please check on your machine:**
real `qwen2.5:3b-instruct` output quality and speed (tests use a mock Ollama), how the pages look (Tailwind loads
from a CDN), and the app on a physical phone. Expect a full answer to take roughly 20 to 60 seconds on CPU; the UI
shows live progress meanwhile.

## 7. Troubleshooting

| Symptom | Fix |
|---|---|
| Header says "Offline mode" | Start Ollama; run `ollama list`; match `OLLAMA_MODEL` in `.env` |
| Slow replies | Lower `HA_LLM_REPORT_TOKENS` (e.g. 150) or set `HA_LLM_ENABLED=0` to test without the LLM |
| Phone: "Cannot reach the AgentCare server" | Run `scripts/adb_reverse.*`; check `adb devices` shows the phone as `device` |
| Expo Go says incompatible SDK | Update Expo Go from the Play Store (project uses SDK 57) |
| Page unstyled | The Tailwind CDN needs internet access in the browser |
| Port 8000 busy | Change `HA_PORT` in `.env` (and the `adb reverse` ports / `EXPO_PUBLIC_API_URL`) |

Reset all data: stop the server and delete `backend/data/healthagent.db`.


### BUgs Fixer
adb kill-server
adb start-server
adb devices
adb reverse tcp:8081 tcp:8081
adb reverse tcp:8000 tcp:8000
adb reverse --list

### Start fresh and open the project manually

cd mobile
npx expo start --localhost --clear