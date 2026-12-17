import os
import time
from datetime import datetime

import schedule
from dotenv import load_dotenv

import database
import notifier
import watcher

load_dotenv()


def run_scheduled_check():
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{timestamp}] Running scheduled PolicyPulse check...")
    results = watcher.check_all_targets(notify_callback=notifier.send_telegram_alert)
    if not results:
        print(f"[{timestamp}] No watched URLs configured.")
        return
    for item in results:
        status = item["status"]
        if status == "error":
            print(f"[{timestamp}] {item['name']}: error - {item.get('error')}")
        elif status == "changed":
            alert_state = "sent" if item.get("notified") else "skipped"
            print(
                f"[{timestamp}] {item['name']}: changed "
                f"(+{item.get('added_lines', 0)}/-{item.get('removed_lines', 0)}, telegram={alert_state})"
            )
        else:
            print(f"[{timestamp}] {item['name']}: {status}")


def main():
    database.init_db()
    interval_minutes = max(1, int(os.getenv("CHECK_INTERVAL_MINUTES", "60")))
    print(f"PolicyPulse scheduler active. Checking every {interval_minutes} minute(s).")
    run_scheduled_check()
    schedule.every(interval_minutes).minutes.do(run_scheduled_check)
    while True:
        schedule.run_pending()
        time.sleep(10)


if __name__ == "__main__":
    main()
