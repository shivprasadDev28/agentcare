---
noteId: "59acb190c18f11f1acc9a7a91ad7cab7"
tags: []

---

# AgentCare: run it on another PC

This guide takes a clean Windows PC (Linux/macOS notes at the end) from nothing to a working
web app plus the Android app over USB. Allow about 30 minutes, mostly downloads.

> Not a medical device. General information only, never a diagnosis.

---------------------------------------------------------------------------------------------------

## 0. What you need to install on the new PC (once)

| Tool | Why | Check it with |
|---|---|---|
| **Python 3.10 or newer** (built and tested on 3.12). On Windows tick **"Add python.exe to PATH"** in the installer | backend | `python --version` |
| **Node.js LTS** (20 or newer; tested with 22) | phone app | `node --version` and `npm --version` |
| **Android platform-tools (adb)**, folder added to PATH | USB link to the phone | `adb version` |
| **Ollama** from ollama.com | local language model | `ollama --version` |
| **Expo Go** on the phone (Play Store, keep it updated: this project uses **Expo SDK 57**) | runs the app | open it once |
| USB cable that carries data, plus the phone maker's USB driver if Windows does not detect the phone | | `adb devices` lists the phone |

After installing anything that changes PATH, close and reopen the terminal.

## 1. Copy the project

**Copy these** (from the old PC, as a folder or zip):

```
AgentCare/
  backend/   kb/   ml/   web/   mobile/   scripts/   tests_ui/   data/
  README.md   requirements.txt   .env.example
```

**Do NOT copy** (they are rebuilt on the new PC, and copying them causes problems):

| Skip | Reason |
|---|---|
| `mobile/node_modules`, `tests_ui/node_modules` | huge, rebuilt by `npm install` |
| `.venv` | a Python environment is tied to its PC and path |
| `__pycache__`, `.pytest_cache`, `mobile/.expo`, `mobile/dist` | caches |
| `data/*.csv` | the 191 MB training file; only needed if you retrain |

**Clean copy in one command** (PowerShell; change the two paths):

```powershell
robocopy "E:\old\App" "C:\AgentCare" /E /XD node_modules .venv __pycache__ .pytest_cache .expo dist /XF *.csv *.db *.db-wal *.db-shm
```

Keep two things in mind:

* **Use a short path without spaces**, such as `C:\AgentCare`. Your current path is long and has spaces. It worked,
  but long paths are a classic source of Windows problems.
* **The trained model must come along**: `ml\artifacts\model.npz` (2.6 MB). Without it the backend does not start.

**Keep your users and chats?** Copy `backend\data\healthagent.db` while the server is **stopped**. If you skip it,
the new PC starts with an empty database and you register again. Also copy `.env` if you customised it.

## 2. Make sure the mobile folder is the fixed one

The phone connection fix lives in `mobile\tools\start.js` (it replaced the old `expo start --localhost`).
Check that `mobile\package.json` contains:

```
"start": "node tools/start.js",
"android": "node tools/start.js --android",
```

Also fix the old launcher in the project root, because it still uses the broken `--localhost` flag.
Replace the whole content of **`scripts\mobile.bat`** with:

```bat
@echo off
cd /d "%~dp0..\mobile"
if not exist node_modules call npm install
call npm run android
```

and **`scripts/mobile.sh`** with:

```bash
#!/usr/bin/env bash
cd "$(dirname "$0")/../mobile"
[ -d node_modules ] || npm install
npm run android
```

(`mobile\run-usb.bat` does the same thing, so you can also just use that.)

## 3. Backend setup (once)

From the project folder:

```bat
scripts\setup.bat
```

This creates `.venv`, installs the Python packages and copies `.env.example` to `.env`.
It needs internet. If `python` is not found, reinstall Python with "Add to PATH" ticked.

## 4. Language model (once)

```bat
ollama pull qwen2.5:3b-instruct
ollama list
```

`ollama list` must show **exactly** `qwen2.5:3b-instruct` (about 1.9 GB). If your model has a different name, set
`OLLAMA_MODEL=` in `.env`. Keep Ollama running (on Windows it usually runs in the tray).

No Ollama? The app still works in **offline mode**: rule-based symptom reading and template summaries.
You can force it with `HA_LLM_ENABLED=0` in `.env`.

## 5. Start the backend

```bat
scripts\run.bat
```

Open <http://localhost:8000>. You should see the landing page. Register, sign in, and the chat opens.
The chat header shows `qwen2.5:3b-instruct ready` (green) when the language model is connected, or
"Offline mode" (amber) when it is not. Leave this terminal open.

Quick health check: <http://localhost:8000/api/health> should show `"ok":true`.

## 6. Start the Android app (USB)

1. Phone: **Settings > About phone**, tap *Build number* 7 times, then **Developer options > USB debugging** on.
2. Plug in the cable and accept the **"Allow USB debugging"** prompt on the phone. Check with `adb devices`: the
   phone must say `device` (not `unauthorized` or `offline`).
3. In a **second terminal**:

```bat
cd C:\AgentCare\mobile
npm install
npm run android
```

`npm install` takes about 2 minutes the first time. Messages about "deprecated" packages and "22 vulnerabilities" are
normal for this toolchain: **do not run `npm audit fix --force`**, it can break the pinned Expo versions.

`npm run android` creates the USB tunnels (`adb reverse` for 8081 and 8000), starts Metro and opens Expo Go.
The first launch compiles the app and can take **30 to 90 seconds** ("Android Bundled ... ms" appears in the
terminal). Later launches take a few seconds.

4. In the app: **Create an account**, then start a chat, for example "fever, headache and body aches since yesterday".

Each time you re-plug the cable or restart the PC, just run `npm run android` again.

## 7. If something does not work

Run this in a second terminal while Metro is running, and read the first `[FAIL]`:

```bat
cd mobile
npm run doctor
```

| Symptom | Fix |
|---|---|
| Expo Go: "Failed to download remote update" | Use `npm run android` (not `expo start --localhost`). Run `npm run doctor` |
| `adb devices` shows `unauthorized` | Unlock the phone, accept the USB debugging prompt, or `adb kill-server` then `adb devices` |
| `adb devices` shows nothing | Different cable or port; install the phone maker's USB driver; USB mode "File transfer" |
| Two devices listed (phone plus emulator) | Close the emulator, or set `$env:ANDROID_SERIAL="<serial>"` (PowerShell) first |
| App: "Cannot reach the AgentCare server" | Backend not running (step 5), or run `adb reverse tcp:8000 tcp:8000` |
| Expo Go: incompatible SDK | Update Expo Go from the Play Store |
| Port 8081 or 8000 busy | `netstat -ano \| findstr :8081`, then `taskkill /PID <pid> /F`. Or change `HA_PORT` in `.env` |
| Browser page has no styling | The Tailwind CDN needs internet in the **browser**. The phone app does not |
| Replies take 30 to 60+ seconds | Normal on CPU. Lower `HA_LLM_REPORT_TOKENS=150` in `.env`, or `HA_LLM_ENABLED=0` |
| `setup.bat`: "python is not recognized" | Reinstall Python with "Add to PATH", reopen the terminal |
| First app launch is slow | Metro is compiling for the first time. Wait for "Android Bundled", then reopen the app |

No cable, or the USB route keeps failing: use Wi-Fi. Phone and PC on the same network, then
`npm run wifi` in `mobile`, open the `exp://<PC-IP>:8081` address in Expo Go, and allow Node.js through Windows
Firewall (private networks). Keep `adb reverse tcp:8000 tcp:8000` for the backend, or start the backend with
`HA_HOST=0.0.0.0` and run the app with `EXPO_PUBLIC_API_URL=http://<PC-IP>:8000`.

## 8. Everyday start (after the setup is done)

| Step | Terminal | Command |
|---|---|---|
| 1 | open Ollama | (tray icon, or `ollama serve`) |
| 2 | A | `scripts\run.bat` |
| 3 | B | `cd mobile` then `npm run android` |

Stop with Ctrl+C in each terminal.

## 9. Verify the install (optional)

```bat
scripts\test.bat                       :: 51 backend tests, about 15 seconds
cd mobile && npm run typecheck         :: strict TypeScript
```

## 10. Good to know before a demo or a paper

* **Percentages are not clinical probabilities.** The data is partly synthetic. For example every training row with
  *fever + headache + ache all over + decreased appetite* is strep throat, so the app answers "strep throat, about
  99%". Present results as "a model trained on this reference dataset suggests ...".
* The ensemble matches, but does not beat, its best single model on full symptom lists (all about 83 to 84% top-1).
* 483 diseases are covered; dengue, malaria, typhoid and tuberculosis are not (too few rows).
* The knowledge base cards (`kb\cards`) are not clinician-reviewed.
* Settings are in `.env`. Reset all accounts and chats: stop the server, delete `backend\data\healthagent.db`.
* Retraining needs the CSV in `data\` and `scripts\train.bat` (about 6 minutes on one CPU core). Not needed to run the app.

## Linux / macOS notes

Same steps with the `.sh` scripts: `scripts/setup.sh`, `scripts/run.sh`, then `cd mobile && npm install && npm run android`
(or `./run-usb.sh`). Install adb with your package manager (`android-tools` or `android-platform-tools`).
On Linux you may need a udev rule for the phone, and on macOS `brew install --cask android-platform-tools`.
