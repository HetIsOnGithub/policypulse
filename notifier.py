import os

import httpx

TELEGRAM_MESSAGE_LIMIT = 3900
MAX_DIFF_CHARS_FOR_AI = 6000


def summarize_diff_with_ai(target_name, unified_diff):
    api_key = os.getenv("AI_API_KEY", "").strip()
    if not api_key:
        return None

    provider = os.getenv("AI_PROVIDER", "gemini").strip().lower()
    model = os.getenv("AI_MODEL", "").strip()
    clipped_diff = unified_diff[:MAX_DIFF_CHARS_FOR_AI]
    prompt = (
        f"Summarize the policy changes detected in '{target_name}' in exactly 3 short bullet points. "
        "Focus only on concrete rule, date, fee, or wording changes.\n\n"
        f"{clipped_diff}"
    )

    try:
        if provider == "openai" or (not os.getenv("AI_PROVIDER") and api_key.startswith("sk-")):
            selected_model = model or "gpt-4o-mini"
            response = httpx.post(
                "https://api.openai.com/v1/chat/completions",
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": selected_model,
                    "messages": [{"role": "user", "content": prompt}],
                    "temperature": 0.2,
                },
                timeout=20,
            )
            response.raise_for_status()
            payload = response.json()
            return payload["choices"][0]["message"]["content"].strip()

        selected_model = model or "gemini-2.0-flash"
        endpoint = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{selected_model}:generateContent?key={api_key}"
        )
        response = httpx.post(
            endpoint,
            json={"contents": [{"parts": [{"text": prompt}]}]},
            timeout=20,
        )
        response.raise_for_status()
        payload = response.json()
        return payload["candidates"][0]["content"]["parts"][0]["text"].strip()
    except Exception:
        return None


def build_alert_text(target, unified_diff, added_lines, removed_lines, summary=None):
    header = (
        f"PolicyPulse Alert: {target['name']}\n"
        f"URL: {target['url']}\n"
        f"Changes: +{added_lines} added / -{removed_lines} removed\n"
    )
    if summary:
        body = f"\nAI Summary:\n{summary}\n\nDiff Preview:\n{unified_diff}"
    else:
        body = f"\nDiff:\n{unified_diff}"
    message = f"{header}{body}".strip()
    if len(message) > TELEGRAM_MESSAGE_LIMIT:
        return message[: TELEGRAM_MESSAGE_LIMIT - 20] + "\n... [truncated]"
    return message


def send_telegram_alert(target, unified_diff, added_lines, removed_lines):
    summary = summarize_diff_with_ai(target["name"], unified_diff)
    bot_token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not bot_token or not chat_id:
        return False, summary

    text = build_alert_text(target, unified_diff, added_lines, removed_lines, summary=summary)
    endpoint = f"https://api.telegram.org/bot{bot_token}/sendMessage"

    try:
        response = httpx.post(
            endpoint,
            json={
                "chat_id": chat_id,
                "text": text,
                "disable_web_page_preview": True,
            },
            timeout=15,
        )
        response.raise_for_status()
        return True, summary
    except Exception:
        return False, summary
