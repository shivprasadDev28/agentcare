# UI tests (headless, jsdom)

Drive the real web pages (`web/*.html` + `web/static/*.js`) against a running backend.
They cover: login/register validation, chat flow with follow-up buttons, HTML-injection safety,
restoring old chats, rename/delete, and logout.

    cd tests_ui && npm install
    BASE_URL=http://127.0.0.1:8000 npm test

Use a throwaway database and the mock LLM so the run is fast and repeatable:

    python backend/tests/mock_ollama.py --port 11998 &
    HA_DB_PATH=/tmp/ui.db OLLAMA_URL=http://127.0.0.1:11998 scripts/run.sh

jsdom does not load Tailwind or perform page navigation, so these tests check behaviour, not looks.
