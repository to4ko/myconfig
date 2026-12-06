"""Read UniFi Network and Protect telemetry with a shared local session."""

import fcntl
import json
import os
import ssl
import sys
import time
from email.utils import parsedate_to_datetime
from hashlib import sha256
from http.cookiejar import CookieJar
from pathlib import Path
from stat import S_IMODE, S_ISDIR
from tempfile import NamedTemporaryFile
from urllib.error import HTTPError
from urllib.request import HTTPCookieProcessor, HTTPSHandler, Request, build_opener


ENDPOINTS = {
    "network": "/proxy/network/api/s/default/stat/device/",
    "protect": "/proxy/protect/api/bootstrap/",
}
TIMEOUT = 5
DEFAULT_RETRY_DELAY = 60


def retry_delay(headers):
    value = headers.get("Retry-After", "")
    if value.isascii() and value.isdecimal():
        return int(value)
    try:
        return max(0, parsedate_to_datetime(value).timestamp() - time.time())
    except (ValueError, TypeError, OverflowError):
        return DEFAULT_RETRY_DELAY


def save_session(path, state):
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as file:
        temporary_path = Path(file.name)
        try:
            json.dump(state, file)
            file.close()
            temporary_path.replace(path)
        finally:
            temporary_path.unlink(missing_ok=True)


def session_cookie(config, directory, rejected=None):
    session_path = directory / "session.json"
    with (directory / "session.lock").open("a", encoding="utf-8") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            state = json.loads(session_path.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            state = {}

        cookie = state.get("cookie")
        if cookie and cookie != rejected:
            return cookie
        if state.get("retry_at", 0) > time.time():
            raise RuntimeError("ожидание после ответа HTTP 429 на вход")

        login = Request(
            config["base_url"] + "/api/auth/login",
            data=json.dumps(config["payload"]).encode(),
            headers={"Content-Type": "application/json"},
        )
        cookies = CookieJar()
        opener = build_opener(HTTPSHandler(context=config["tls_context"]), HTTPCookieProcessor(cookies))
        try:
            with opener.open(login, timeout=TIMEOUT):
                pass
        except HTTPError as error:
            if error.code == 429:
                save_session(session_path, {"retry_at": time.time() + retry_delay(error.headers)})
            raise

        cookie = "; ".join(f"{item.name}={item.value}" for item in cookies)
        if not cookie:
            raise RuntimeError("UniFi не вернул cookie сессии")
        save_session(session_path, {"cookie": cookie})
        return cookie


def fetch(config, directory, endpoint):
    opener = build_opener(HTTPSHandler(context=config["tls_context"]))
    cookie = session_cookie(config, directory)
    request = Request(config["base_url"] + endpoint, headers={"Cookie": cookie})
    try:
        with opener.open(request, timeout=TIMEOUT) as response:
            return response.read()
    except HTTPError as error:
        if error.code != 401:
            raise
        error.close()

    cookie = session_cookie(config, directory, rejected=cookie)
    request = Request(config["base_url"] + endpoint, headers={"Cookie": cookie})
    with opener.open(request, timeout=TIMEOUT) as response:
        return response.read()


def main(source):
    from yaml import YAMLError, safe_load

    secrets = Path(__file__).resolve().parents[2] / "secrets.yaml"
    try:
        config = safe_load(secrets.read_text(encoding="utf-8-sig"))["udmp_poll_login"]
        account = f"{config['base_url']}\n{config['payload']['username']}"
    except (YAMLError, KeyError, TypeError):
        raise RuntimeError("проверь настройку udmp_poll_login в secrets.yaml") from None
    # Keep the existing TLS behavior for the local UniFi console certificate.
    config["tls_context"] = ssl._create_unverified_context()

    uid = os.geteuid()
    account_id = sha256(account.encode()).hexdigest()[:16]
    directory = Path(f"/tmp/ha-unifi-poll-{uid}-{account_id}")
    directory.mkdir(mode=0o700, exist_ok=True)
    info = directory.lstat()
    if not S_ISDIR(info.st_mode) or info.st_uid != uid or S_IMODE(info.st_mode) != 0o700:
        raise RuntimeError("нет приватного каталога для сессии UniFi")

    sys.stdout.buffer.write(fetch(config, directory, ENDPOINTS[source]))


if __name__ == "__main__":
    try:
        main(sys.argv[1])
    except HTTPError as error:
        print(f"Опрос UniFi: HTTP {error.code}", file=sys.stderr)
        print("{}")
    except (OSError, RuntimeError) as error:
        print(f"Опрос UniFi: {error}", file=sys.stderr)
        print("{}")
