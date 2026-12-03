from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo
import fcntl
import json
import os
import subprocess
import sys
import tempfile


CACHE_PATH = Path("/config/.cache/isdayoff_calendar.json")
MOSCOW = ZoneInfo("Europe/Moscow")
WINDOW_DAYS = 8
REFRESH_SECONDS = 6 * 60 * 60
RETRY_SECONDS = 10 * 60


def fetch_calendar(start_day):
    end_day = start_day + timedelta(days=WINDOW_DAYS - 1)
    url = f"https://isdayoff.ru/api/getdata?date1={start_day:%Y%m%d}&date2={end_day:%Y%m%d}&cc=ru"
    try:
        response = subprocess.run(
            ["curl", "--silent", "--show-error", "--fail", "--connect-timeout", "3",
             "--max-time", "6", "--write-out", "\n%{http_code}", url],
            capture_output=True,
            encoding="ascii",
            errors="replace",
            check=True,
            timeout=7,
        )
    except (OSError, subprocess.SubprocessError):
        return None

    body, separator, status = response.stdout.rpartition("\n")
    days = body.strip()
    if separator and status == "200" and len(days) == WINDOW_DAYS and set(days) <= {"0", "1"}:
        return days
    return None


def read_cache(path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if isinstance(data, dict) and isinstance(data.get("next_refresh"), (int, float)):
        return data
    return {}


def write_cache(path, data):
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as file:
        pending = Path(file.name)
        try:
            json.dump(data, file)
            file.flush()
            os.fsync(file.fileno())
        except BaseException:
            file.close()
            pending.unlink(missing_ok=True)
            raise
    try:
        pending.replace(path)
    finally:
        pending.unlink(missing_ok=True)


def calendar_value(cache, requested_day):
    try:
        index = (requested_day - date.fromisoformat(cache["start_day"])).days
    except (KeyError, ValueError, TypeError):
        return "unknown"

    days = cache.get("days")
    if isinstance(days, str) and 0 <= index < len(days) and days[index] in "01":
        return days[index]
    return "unknown"


def read_workday(offset, path=CACHE_PATH, now=None, fetch=fetch_calendar):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_suffix(".lock").open("a", encoding="utf-8") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        now = now or datetime.now(MOSCOW)
        cache = read_cache(path)
        if now.timestamp() >= cache.get("next_refresh", 0):
            days = fetch(now.date())
            if days is None:
                cache["next_refresh"] = now.timestamp() + RETRY_SECONDS
            else:
                cache = {
                    "start_day": now.date().isoformat(),
                    "days": days,
                    "next_refresh": now.timestamp() + REFRESH_SECONDS,
                }
            write_cache(path, cache)
        return calendar_value(cache, now.date() + timedelta(days=offset))


if __name__ == "__main__":
    print(read_workday(int(sys.argv[1])))
