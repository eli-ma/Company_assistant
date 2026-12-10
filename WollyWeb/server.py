#!/usr/bin/env python3
"""Веб-помощник Wolly.

Отдельный сайт. Очередь по-прежнему хранит AutoSendChannel:
этот процесс только показывает страницу, проверяет вебхук
и передаёт задания на сервер автоотправки.
"""

from __future__ import annotations

import hmac
import json
import os
import secrets
import signal
import sys
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent
WEB_ROOT = ROOT / "web"
CONFIG_PATH = ROOT / "config.json"
ENV_PATH = ROOT / ".env"
# session_token -> role ("employee" | "manager")
SESSIONS: dict[str, str] = {}


def load_dotenv(path: Path = ENV_PATH) -> None:
    """Подхватывает .env в os.environ, не перезаписывая уже заданные переменные."""
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def sales_plan_url() -> str:
    return (os.getenv("SALES_PLAN_URL") or "").strip()


def defect_dashboard_url() -> str:
    return (os.getenv("DEFECT_DASHBOARD_URL") or "").strip()


def usedesk_reclamations_url() -> str:
    return (os.getenv("USEDESK_RECLAMATIONS_URL") or "").strip()


def webhook_help_url() -> str:
    return (os.getenv("WEBHOOK_HELP_URL") or "").strip()


def manager_code() -> str:
    return (os.getenv("MANAGER_CODE") or "").strip()


def roles_for(role: str) -> list[str]:
    if role == "manager":
        return ["employee", "manager"]
    return ["employee"]


def create_session(role: str) -> str:
    token = secrets.token_urlsafe(32)
    SESSIONS[token] = role
    return token


def load_config() -> dict:
    if not CONFIG_PATH.exists():
        return {}
    data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise SystemExit("config.json должен содержать JSON-объект.")
    data.setdefault("host", "0.0.0.0")
    data.setdefault("port", 18788)
    data.setdefault("token", "")
    data.setdefault("login", "")
    data.setdefault("password", "")
    data.setdefault("autosend_url", "http://127.0.0.1:18787")
    return data


def same_secret(left: str, right: str) -> bool:
    left_b = left.encode("utf-8")
    right_b = right.encode("utf-8")
    if len(left_b) != len(right_b):
        # одинаковая «стоимость» сравнения при разной длине
        hmac.compare_digest(right_b, right_b)
        return False
    return hmac.compare_digest(left_b, right_b)


def login_ok(login: str, password: str) -> bool:
    config = load_config()
    expected_login = str(config.get("login") or "")
    expected_password = str(config.get("password") or "")
    if not expected_login or not expected_password:
        return False
    return same_secret(login, expected_login) and same_secret(password, expected_password)


def call_bitrix(webhook: str, method: str, params: dict | None = None) -> dict:
    url = webhook.strip().rstrip("/") + "/"
    if not url.startswith("http"):
        raise ValueError("Вебхук должен начинаться с https://")
    body = json.dumps(params or {}, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        url + method,
        data=body,
        headers={"Content-Type": "application/json; charset=utf-8", "Accept": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            raw = response.read().decode("utf-8")
    except urllib.error.HTTPError as error:
        raw = error.read().decode("utf-8", errors="replace")
    except urllib.error.URLError as error:
        raise ValueError(f"Нет связи с Битрикс24: {error.reason}") from error
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as error:
        raise ValueError(f"Битрикс24 вернул не JSON ({method}).") from error
    if isinstance(payload, dict) and payload.get("error"):
        raise ValueError(str(payload.get("error_description") or payload.get("error")))
    if not isinstance(payload, dict):
        raise ValueError(f"Неожиданный ответ {method}.")
    return payload


def profile_of(webhook: str) -> dict:
    user = (call_bitrix(webhook, "profile").get("result") or {})
    user_id = str(user.get("ID") or "").strip()
    if not user_id:
        raise ValueError("Битрикс24 не вернул id сотрудника.")
    name = " ".join(part for part in (user.get("NAME"), user.get("LAST_NAME")) if part).strip()
    return {"id": user_id, "name": name}


def channels_of(webhook: str) -> list[dict]:
    found: list[dict] = []
    offset = 0
    while True:
        payload = call_bitrix(
            webhook,
            "im.recent.list",
            {"ONLY_CHANNEL": "Y", "SKIP_OPENLINES": "Y", "UNREAD_ONLY": "N", "OFFSET": offset, "LIMIT": 50},
        )
        result = payload.get("result") or {}
        items = result.get("items") or []
        for item in items:
            dialog_id = str(item.get("id") or "")
            title = str(item.get("title") or (item.get("chat") or {}).get("name") or dialog_id)
            if dialog_id:
                found.append({"id": dialog_id, "title": title})
        if not result.get("hasMore") or not items:
            break
        offset += len(items)
    return found


def autosend(method: str, path: str, payload: dict | None = None) -> tuple[int, dict]:
    config = load_config()
    url = str(config.get("autosend_url") or "").rstrip("/") + path
    token = str(config.get("token") or "")
    data = None if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=data,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
            "Content-Type": "application/json; charset=utf-8",
        },
        method=method,
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            raw = response.read().decode("utf-8")
            status = response.status
    except urllib.error.HTTPError as error:
        raw = error.read().decode("utf-8", errors="replace")
        status = error.code
    except urllib.error.URLError as error:
        raise ValueError("Сервер автоотправки не отвечает") from error
    try:
        body = json.loads(raw) if raw else {}
    except json.JSONDecodeError:
        body = {"error": raw[:300]}
    if not isinstance(body, dict):
        body = {"error": "Неожиданный ответ автоотправки."}
    return status, body


class Handler(BaseHTTPRequestHandler):
    server_version = "WollyWeb/1.0"

    def log_message(self, fmt: str, *args) -> None:
        print(f"{self.address_string()} {fmt % args}", flush=True)

    def _session_token(self) -> str:
        header = self.headers.get("Authorization") or ""
        if not header.startswith("Bearer "):
            return ""
        return header.removeprefix("Bearer ").strip()

    def _authorized(self) -> bool:
        session = self._session_token()
        return bool(session) and session in SESSIONS

    def _session_role(self) -> str:
        return SESSIONS.get(self._session_token(), "")

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length") or "0")
        raw = self.rfile.read(length) if length else b"{}"
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("Нужен JSON-объект.")
        return data

    def _send(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, path: Path, content_type: str) -> None:
        if not path.is_file():
            self._send(404, {"error": "Не найдено."})
            return
        body = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        route = parsed.path.rstrip("/") or "/"
        if route in {"/", "/index.html"}:
            self._send_file(WEB_ROOT / "index.html", "text/html; charset=utf-8")
            return
        if route == "/wolly.png":
            self._send_file(WEB_ROOT / "wolly.png", "image/png")
            return
        if route.startswith("/fonts/"):
            rel = route.removeprefix("/fonts/").lstrip("/")
            # только файлы внутри web/fonts, без path traversal
            font_path = (WEB_ROOT / "fonts" / rel).resolve()
            fonts_root = (WEB_ROOT / "fonts").resolve()
            if fonts_root not in font_path.parents and font_path != fonts_root:
                self._send(404, {"error": "Не найдено."})
                return
            suffix = font_path.suffix.lower()
            content_type = {
                ".woff2": "font/woff2",
                ".woff": "font/woff",
                ".ttf": "font/ttf",
                ".otf": "font/otf",
            }.get(suffix, "application/octet-stream")
            self._send_file(font_path, content_type)
            return
        if route == "/v1/health":
            try:
                status, _body = autosend("GET", "/v1/health")
            except ValueError as error:
                self._send(502, {"ok": False, "error": str(error)})
                return
            self._send(200 if status == 200 else 502, {"ok": status == 200})
            return
        if route == "/v1/ui-settings":
            self._send(
                200,
                {
                    "sales_plan_url": sales_plan_url(),
                    "defect_dashboard_url": defect_dashboard_url(),
                    "usedesk_reclamations_url": usedesk_reclamations_url(),
                    "webhook_help_url": webhook_help_url(),
                },
            )
            return
        if not self._authorized():
            self._send(401, {"error": "Нет доступа."})
            return
        if route == "/v1/me":
            role = self._session_role()
            self._send(200, {"ok": True, "role": role, "roles": roles_for(role)})
            return
        if route == "/v1/tasks":
            try:
                status, body = autosend("GET", "/v1/tasks" + (("?" + parsed.query) if parsed.query else ""))
            except ValueError as error:
                self._send(502, {"error": str(error)})
                return
            self._send(status, body)
            return
        self._send(404, {"error": "Не найдено."})

    def do_POST(self) -> None:
        route = urlparse(self.path).path.rstrip("/")
        if route == "/v1/enter":
            try:
                body = self._read_json()
            except (ValueError, json.JSONDecodeError):
                self._send(400, {"error": "Нужен JSON-объект."})
                return
            role = str(body.get("role") or "").strip().lower()
            if role == "employee":
                session = create_session("employee")
                self._send(200, {"ok": True, "session": session, "role": "employee", "roles": roles_for("employee")})
                return
            if role == "manager":
                expected = manager_code()
                code = str(body.get("code") or "")
                if not expected:
                    self._send(503, {"error": "Код руководителя не настроен (MANAGER_CODE)."})
                    return
                if not same_secret(code, expected):
                    self._send(401, {"error": "Неверный код."})
                    return
                session = create_session("manager")
                self._send(200, {"ok": True, "session": session, "role": "manager", "roles": roles_for("manager")})
                return
            self._send(400, {"error": "Укажите роль employee или manager."})
            return
        # Старый вход по логину/паролю — оставлен на будущее, сейчас UI его не вызывает.
        if route == "/v1/login":
            try:
                body = self._read_json()
            except (ValueError, json.JSONDecodeError):
                self._send(400, {"error": "Нужен JSON-объект."})
                return
            login = str(body.get("login") or "")
            password = str(body.get("password") or "")
            if not login_ok(login, password):
                self._send(401, {"error": "Неверный логин или пароль."})
                return
            session = create_session("manager")
            self._send(200, {"ok": True, "session": session, "role": "manager", "roles": roles_for("manager")})
            return
        if not self._authorized():
            self._send(401, {"error": "Нет доступа."})
            return
        try:
            body = self._read_json()
            if route == "/v1/tasks":
                status, payload = autosend("POST", "/v1/tasks", body)
                self._send(status, payload)
                return
            webhook = str(body.get("webhook_url") or "").strip()
            if not webhook:
                raise ValueError("Не передан вебхук.")
            if route == "/v1/profile":
                self._send(200, profile_of(webhook))
                return
            if route == "/v1/channels":
                self._send(200, {"channels": channels_of(webhook)})
                return
        except (ValueError, json.JSONDecodeError) as error:
            self._send(400, {"error": str(error)})
            return
        self._send(404, {"error": "Не найдено."})


def main() -> None:
    if sys.version_info < (3, 9):
        raise SystemExit("Нужен Python 3.9 или новее.")
    load_dotenv()
    config = load_config()
    if not str(config.get("token") or "").strip():
        raise SystemExit("В config.json не заполнен token.")
    if not str(config.get("login") or "").strip() or not str(config.get("password") or "").strip():
        raise SystemExit("В config.json не заполнены login и password.")
    if not str(config.get("autosend_url") or "").strip():
        raise SystemExit("В config.json не заполнен autosend_url.")
    host = str(config.get("host") or "0.0.0.0")
    port = int(config.get("port") or 18788)
    plan_url = sales_plan_url()
    defect_url = defect_dashboard_url()
    usedesk_url = usedesk_reclamations_url()
    boss_code = manager_code()
    ThreadingHTTPServer.allow_reuse_address = True
    httpd = ThreadingHTTPServer((host, port), Handler)

    def stop(_signum: int, _frame: object) -> None:
        import threading
        threading.Thread(target=httpd.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    print(f"Помощник Wolly слушает http://{host}:{port}", flush=True)
    if plan_url:
        print(f"SALES_PLAN_URL={plan_url}", flush=True)
    else:
        print("SALES_PLAN_URL не задан — кнопка плана на главной скрыта", flush=True)
    if defect_url:
        print(f"DEFECT_DASHBOARD_URL={defect_url}", flush=True)
    else:
        print("DEFECT_DASHBOARD_URL не задан — кнопка дашборда скрыта", flush=True)
    if usedesk_url:
        print(f"USEDESK_RECLAMATIONS_URL={usedesk_url}", flush=True)
    else:
        print("USEDESK_RECLAMATIONS_URL пуст — ссылка на отчёт Юздеск скрыта", flush=True)
    if boss_code:
        print("MANAGER_CODE задан", flush=True)
    else:
        print("MANAGER_CODE не задан — вход руководителя недоступен", flush=True)
    httpd.serve_forever()
    httpd.server_close()


if __name__ == "__main__":
    main()
