import os
import sqlite3
from pathlib import Path
from urllib.parse import quote_plus, urlparse

from dotenv import load_dotenv
from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

import database
import notifier
import watcher

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent

app = FastAPI(title="PolicyPulse")
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))

database.init_db()


def is_valid_http_url(url):
    parsed = urlparse(url.strip())
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def redirect_with_notice(message, level="info"):
    encoded_message = quote_plus(message)
    encoded_level = quote_plus(level)
    return RedirectResponse(url=f"/?notice={encoded_message}&level={encoded_level}", status_code=303)


def build_dashboard_context(request, selected_change_id=None, selected_watch_id=None, notice=None, level="info"):
    watched_urls = database.list_watched_urls()
    recent_changes = database.list_recent_changes(limit=25)
    stats = database.get_dashboard_stats()

    selected_change = None
    diff_rows = []
    if selected_change_id is not None:
        selected_change = database.get_change(selected_change_id)
        if selected_change:
            old_snapshot = database.get_snapshot(selected_change["previous_snapshot_id"])
            new_snapshot = database.get_snapshot(selected_change["new_snapshot_id"])
            old_text = old_snapshot["normalized_text"] if old_snapshot else ""
            new_text = new_snapshot["normalized_text"] if new_snapshot else ""
            diff_rows = watcher.build_side_by_side_rows(old_text, new_text)

    selected_watch = None
    watch_snapshots = []
    if selected_watch_id is not None:
        selected_watch = database.get_watched_url(selected_watch_id)
        if selected_watch:
            watch_snapshots = database.list_snapshots(selected_watch_id, limit=25)

    telegram_ready = bool(
        os.getenv("TELEGRAM_BOT_TOKEN", "").strip() and os.getenv("TELEGRAM_CHAT_ID", "").strip()
    )
    ai_ready = bool(os.getenv("AI_API_KEY", "").strip())

    return {
        "request": request,
        "watched_urls": watched_urls,
        "recent_changes": recent_changes,
        "stats": stats,
        "selected_change": selected_change,
        "diff_rows": diff_rows,
        "selected_watch": selected_watch,
        "watch_snapshots": watch_snapshots,
        "notice": notice,
        "level": level,
        "telegram_ready": telegram_ready,
        "ai_ready": ai_ready,
    }


@app.get("/", response_class=HTMLResponse)
def dashboard(request: Request, notice: str = "", level: str = "info"):
    context = build_dashboard_context(
        request=request,
        notice=notice or None,
        level=level or "info",
    )
    return templates.TemplateResponse(request=request, name="index.html", context=context)


@app.get("/changes/{change_id}", response_class=HTMLResponse)
def view_change(request: Request, change_id: int):
    context = build_dashboard_context(request=request, selected_change_id=change_id)
    if not context["selected_change"]:
        return redirect_with_notice("Change record not found.", level="error")
    return templates.TemplateResponse(request=request, name="index.html", context=context)


@app.get("/urls/{url_id}/history", response_class=HTMLResponse)
def view_history(request: Request, url_id: int):
    context = build_dashboard_context(request=request, selected_watch_id=url_id)
    if not context["selected_watch"]:
        return redirect_with_notice("Watched URL not found.", level="error")
    return templates.TemplateResponse(request=request, name="index.html", context=context)


@app.post("/urls")
def create_watch(
    name: str = Form(...),
    url: str = Form(...),
    content_type: str = Form("auto"),
    interval_minutes: int = Form(60),
):
    if not name.strip():
        return redirect_with_notice("Please enter a short label for the URL.", level="error")
    if not is_valid_http_url(url):
        return redirect_with_notice("Please provide a valid http:// or https:// URL.", level="error")
    try:
        database.add_watched_url(name, url, content_type, interval_minutes)
    except sqlite3.IntegrityError:
        return redirect_with_notice("That URL is already being watched.", level="error")
    return redirect_with_notice(f"Added '{name.strip()}' to your watchlist.", level="success")


@app.post("/urls/{url_id}/delete")
def remove_watch(url_id: int):
    deleted = database.delete_watched_url(url_id)
    if not deleted:
        return redirect_with_notice("Watched URL not found.", level="error")
    return redirect_with_notice("Removed URL and its snapshots from watchlist.", level="info")


@app.post("/urls/{url_id}/check")
def check_single(url_id: int):
    target = database.get_watched_url(url_id)
    if not target:
        return redirect_with_notice("Watched URL not found.", level="error")
    result = watcher.check_target(url_id, notify_callback=notifier.send_telegram_alert)
    status = result["status"]
    if status == "baseline":
        return redirect_with_notice(f"Baseline snapshot saved for '{target['name']}'.", level="success")
    if status == "unchanged":
        return redirect_with_notice(f"No content changes detected for '{target['name']}'.", level="info")
    if status == "changed":
        change_id = result["change_id"]
        return RedirectResponse(url=f"/changes/{change_id}", status_code=303)
    return redirect_with_notice(
        f"Check failed for '{target['name']}': {result.get('error', 'Unknown error')}",
        level="error",
    )


@app.post("/check-all")
def check_all():
    results = watcher.check_all_targets(notify_callback=notifier.send_telegram_alert)
    if not results:
        return redirect_with_notice("Add at least one URL before running a check.", level="info")
    changed_count = sum(1 for item in results if item["status"] == "changed")
    baseline_count = sum(1 for item in results if item["status"] == "baseline")
    error_count = sum(1 for item in results if item["status"] == "error")
    summary = (
        f"Checked {len(results)} target(s): "
        f"{changed_count} changed, {baseline_count} baseline, {error_count} error(s)."
    )
    level = "warning" if error_count else ("success" if changed_count else "info")
    return redirect_with_notice(summary, level=level)


@app.get("/api/health")
def health_check():
    return {"status": "ok", "service": "policypulse"}
