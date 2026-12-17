# PolicyPulse — Automated Policy & PDF Change Watcher

PolicyPulse monitors target webpages and PDF links (tax rules, government circulars, or Terms of Service) on a schedule, normalizes extracted text to eliminate noise, detects real content changes via SHA-256 hashing, archives every version locally, and sends Telegram alerts with exact line-by-line diffs.

## Features

- **Noise-Resistant Hashing:** Strips extra whitespace, blank lines, page counters, and dynamic timestamps before computing the `SHA-256` hash.
- **HTML & PDF Support:** Extracts readable text from HTML pages with `BeautifulSoup` and from PDFs with `PyMuPDF` (`fitz`).
- **Version History & Archives:** Stores normalized snapshots and unified diffs in `sqlite3` (`policy_watcher.db`) and saves raw downloaded files inside `archives/`.
- **Optional AI Summary:** Set `AI_API_KEY` (Gemini or OpenAI) in `.env` to append a 3-bullet summary to alerts. If blank or missing, PolicyPulse skips AI cleanly and sends the plain text diff.
- **Telegram Alerts:** Uses plain `httpx.post()` calls against the Telegram Bot API.
- **Web Dashboard:** Lightweight FastAPI + Jinja2 dashboard for adding/deleting watched URLs, running manual checks, inspecting snapshot history, and viewing side-by-side diffs.

## Project Structure

```text
policypulse/
├── archives/
│   └── .gitkeep
├── static/
│   └── style.css
├── templates/
│   └── index.html
├── .env.example
├── .gitignore
├── database.py
├── main.py
├── notifier.py
├── README.md
├── requirements.txt
├── scheduler.py
└── watcher.py
```

## Quick Start

1. Create and activate a virtual environment:
   ```bash
   python -m venv .venv
   source .venv/bin/activate
   ```
   On Windows PowerShell:
   ```powershell
   .venv\Scripts\Activate.ps1
   ```

2. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```

3. Copy `.env.example` to `.env` and fill in your credentials (all Telegram and AI keys are optional during local testing):
   ```bash
   cp .env.example .env
   ```

4. Run the web dashboard:
   ```bash
   uvicorn main:app --reload
   ```
   Open `http://127.0.0.1:8000` in your browser.

5. In a second terminal, start the background scheduler:
   ```bash
   python scheduler.py
   ```

## Environment Variables

| Variable | Required | Description |
| --- | --- | --- |
| `TELEGRAM_BOT_TOKEN` | Optional | Bot token from `@BotFather` |
| `TELEGRAM_CHAT_ID` | Optional | Target chat or channel ID |
| `AI_API_KEY` | Optional | Gemini or OpenAI API key for 3-bullet summaries |
| `AI_PROVIDER` | Optional | `gemini` (default) or `openai` |
| `AI_MODEL` | Optional | Overrides default model (`gemini-2.0-flash` or `gpt-4o-mini`) |
| `CHECK_INTERVAL_MINUTES` | Optional | Background scheduler interval (default: `60`) |
| `REQUEST_TIMEOUT_SECONDS` | Optional | HTTP fetch timeout in seconds (default: `20`) |
| `DATABASE_PATH` | Optional | Path to SQLite DB file (default: `policy_watcher.db`) |
| `ARCHIVES_DIR` | Optional | Folder for raw downloaded HTML/PDF files (default: `archives`) |

## Deployment Note (Netlify vs. Python Hosting)

Netlify hosts static sites (`HTML`/`CSS`/`JS`) and cannot run a persistent FastAPI server, SQLite database file, or `scheduler.py` loop from a zip upload.

- **For a live portfolio preview on Netlify:** Upload the companion `policypulse-netlify-demo.zip` file via Netlify Drop.
- **For the full live Python backend:** Deploy this repository on **Render**, **Railway**, **Fly.io**, or **PythonAnywhere** with start command:
  ```bash
  uvicorn main:app --host 0.0.0.0 --port $PORT
  ```
  Run `python scheduler.py` as a background worker service on the same host (or trigger checks via cron).

## Tech Stack

- FastAPI & Jinja2
- SQLite3 (`sqlite3`)
- `httpx`, `beautifulsoup4`, `pymupdf`
- `hashlib` (`SHA-256`) & `difflib`
- `schedule`
- `python-dotenv`
