import difflib
import hashlib
import os
import re
from datetime import datetime, timezone
from pathlib import Path

import fitz
import httpx
from bs4 import BeautifulSoup

import database

REQUEST_TIMEOUT_SECONDS = float(os.getenv("REQUEST_TIMEOUT_SECONDS", "20"))
ARCHIVES_DIR = Path(os.getenv("ARCHIVES_DIR", "archives"))

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/128.0.0.0 Safari/537.36 PolicyPulse/1.0"
    ),
    "Accept": "text/html,application/xhtml+xml,application/pdf,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

NOISE_PATTERNS = [
    re.compile(
        r"\b(?:last updated|updated on|generated on|printed on|accessed on|as of)\s*[:\-]?\s*"
        r"(?:\d{1,4}[/\-\.]\d{1,2}[/\-\.]\d{1,4}|\w+\s+\d{1,2},?\s+\d{4})"
        r"(?:\s+(?:at\s+)?\d{1,2}:\d{2}(?::\d{2})?\s*(?:am|pm|utc|ist|gmt)?)?",
        re.IGNORECASE,
    ),
    re.compile(r"\b\d{4}-\d{2}-\d{2}[T\s]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?\b"),
    re.compile(r"\bpage\s+\d+\s+of\s+\d+\b", re.IGNORECASE),
]


def detect_content_type(url, header_content_type, configured_type="auto"):
    if configured_type in {"html", "pdf"}:
        return configured_type
    lower_url = url.lower().split("?", 1)[0]
    lower_header = (header_content_type or "").lower()
    if "application/pdf" in lower_header or lower_url.endswith(".pdf"):
        return "pdf"
    return "html"


def extract_text_from_html(raw_bytes):
    soup = BeautifulSoup(raw_bytes, "html.parser")
    for tag in soup(["script", "style", "noscript", "svg", "iframe", "header", "footer", "nav"]):
        tag.decompose()
    main_container = soup.find("main") or soup.find("article") or soup.body or soup
    return main_container.get_text(separator="\n")


def extract_text_from_pdf(raw_bytes):
    pages = []
    with fitz.open(stream=raw_bytes, filetype="pdf") as document:
        for page in document:
            pages.append(page.get_text("text"))
    return "\n".join(pages)


def normalize_text(raw_text):
    cleaned_lines = []
    for raw_line in raw_text.replace("\r\n", "\n").replace("\r", "\n").splitlines():
        line = re.sub(r"[ \t\u00a0]+", " ", raw_line).strip()
        for pattern in NOISE_PATTERNS:
            line = pattern.sub("", line).strip()
        line = re.sub(r"[ \t]{2,}", " ", line).strip()
        if line:
            cleaned_lines.append(line)
    return "\n".join(cleaned_lines)


def compute_sha256(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def save_archive(url_id, raw_bytes, content_type):
    ARCHIVES_DIR.mkdir(parents=True, exist_ok=True)
    target_dir = ARCHIVES_DIR / f"watch_{url_id}"
    target_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    extension = "pdf" if content_type == "pdf" else "html"
    file_path = target_dir / f"{timestamp}.{extension}"
    file_path.write_bytes(raw_bytes)
    return str(file_path)


def build_unified_diff(old_text, new_text, label):
    old_lines = old_text.splitlines()
    new_lines = new_text.splitlines()
    diff_lines = list(
        difflib.unified_diff(
            old_lines,
            new_lines,
            fromfile=f"{label} (previous)",
            tofile=f"{label} (current)",
            lineterm="",
            n=2,
        )
    )
    added_count = sum(1 for line in diff_lines if line.startswith("+") and not line.startswith("+++"))
    removed_count = sum(1 for line in diff_lines if line.startswith("-") and not line.startswith("---"))
    return "\n".join(diff_lines), added_count, removed_count


def build_side_by_side_rows(old_text, new_text):
    old_lines = old_text.splitlines()
    new_lines = new_text.splitlines()
    matcher = difflib.SequenceMatcher(None, old_lines, new_lines)
    rows = []

    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            for offset in range(i2 - i1):
                rows.append(
                    {
                        "kind": "equal",
                        "left_no": i1 + offset + 1,
                        "left_text": old_lines[i1 + offset],
                        "right_no": j1 + offset + 1,
                        "right_text": new_lines[j1 + offset],
                    }
                )
        elif tag == "replace":
            span = max(i2 - i1, j2 - j1)
            for offset in range(span):
                has_left = i1 + offset < i2
                has_right = j1 + offset < j2
                rows.append(
                    {
                        "kind": "replace",
                        "left_no": i1 + offset + 1 if has_left else "",
                        "left_text": old_lines[i1 + offset] if has_left else "",
                        "right_no": j1 + offset + 1 if has_right else "",
                        "right_text": new_lines[j1 + offset] if has_right else "",
                    }
                )
        elif tag == "delete":
            for index in range(i1, i2):
                rows.append(
                    {
                        "kind": "delete",
                        "left_no": index + 1,
                        "left_text": old_lines[index],
                        "right_no": "",
                        "right_text": "",
                    }
                )
        elif tag == "insert":
            for index in range(j1, j2):
                rows.append(
                    {
                        "kind": "insert",
                        "left_no": "",
                        "left_text": "",
                        "right_no": index + 1,
                        "right_text": new_lines[index],
                    }
                )
    return rows


def fetch_target(url):
    with httpx.Client(headers=DEFAULT_HEADERS, timeout=REQUEST_TIMEOUT_SECONDS, follow_redirects=True) as client:
        response = client.get(url)
        response.raise_for_status()
        return response.content, response.headers.get("content-type", "")


def check_target(url_id, notify_callback=None):
    target = database.get_watched_url(url_id)
    if not target:
        return {"ok": False, "status": "not_found", "error": "Target not found"}

    try:
        raw_bytes, header_content_type = fetch_target(target["url"])
        resolved_type = detect_content_type(target["url"], header_content_type, target["content_type"])
        if resolved_type == "pdf":
            extracted_text = extract_text_from_pdf(raw_bytes)
        else:
            extracted_text = extract_text_from_html(raw_bytes)

        normalized = normalize_text(extracted_text)
        if not normalized:
            raise ValueError("Extracted text is empty after normalization")

        content_hash = compute_sha256(normalized)
        latest_snapshot = database.get_latest_snapshot(url_id)

        if latest_snapshot is None:
            archive_path = save_archive(url_id, raw_bytes, resolved_type)
            database.save_snapshot(url_id, content_hash, normalized, archive_path)
            database.update_watch_status(url_id, "baseline", latest_hash=content_hash)
            return {"ok": True, "status": "baseline", "changed": False}

        if latest_snapshot["content_hash"] == content_hash:
            database.update_watch_status(url_id, "unchanged", latest_hash=content_hash)
            return {"ok": True, "status": "unchanged", "changed": False}

        archive_path = save_archive(url_id, raw_bytes, resolved_type)
        new_snapshot_id = database.save_snapshot(url_id, content_hash, normalized, archive_path)
        unified_diff, added_lines, removed_lines = build_unified_diff(
            latest_snapshot["normalized_text"],
            normalized,
            target["name"],
        )
        change_id = database.save_change(
            url_id=url_id,
            previous_snapshot_id=latest_snapshot["id"],
            new_snapshot_id=new_snapshot_id,
            unified_diff=unified_diff,
            added_lines=added_lines,
            removed_lines=removed_lines,
        )
        database.update_watch_status(url_id, "changed", latest_hash=content_hash, changed=True)

        notified = False
        summary = None
        if notify_callback is not None:
            notified, summary = notify_callback(
                target=target,
                unified_diff=unified_diff,
                added_lines=added_lines,
                removed_lines=removed_lines,
            )
            database.update_change_notification(change_id, notified=notified, summary=summary)

        return {
            "ok": True,
            "status": "changed",
            "changed": True,
            "change_id": change_id,
            "added_lines": added_lines,
            "removed_lines": removed_lines,
            "notified": notified,
            "summary": summary,
        }
    except Exception as exc:
        database.update_watch_status(url_id, "error", error=str(exc))
        return {"ok": False, "status": "error", "changed": False, "error": str(exc)}


def check_all_targets(notify_callback=None):
    results = []
    for target in database.list_watched_urls():
        outcome = check_target(target["id"], notify_callback=notify_callback)
        outcome["id"] = target["id"]
        outcome["name"] = target["name"]
        results.append(outcome)
    return results
