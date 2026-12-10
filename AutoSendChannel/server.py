#!/usr/bin/env python3
"""AutoSendChannel: очередь отложенных сообщений в канал Битрикс24.

Сервис всегда запущен на сервере. Помощник Wolly присылает задачи,
этот процесс хранит их и отправляет, когда наступает send_at.
"""

from __future__ import annotations

import base64
import json
import signal
import sys
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import send_channel as core

ROOT = Path(__file__).resolve().parent
CONFIG_PATH = ROOT / "config.json"
TASKS_PATH = ROOT / "tasks.json"
STATE_PATH = ROOT / "sent.json"
ATTACH_DIR = ROOT / "attachments"
LOCK = threading.Lock()
MAX_IMAGE_BYTES = 20 * 1024 * 1024


def load_server_config() -> dict:
    data = core.load_json(CONFIG_PATH, {})
    data.setdefault("token", "")
    data.setdefault("host", "0.0.0.0")
    data.setdefault("port", 8787)
    data.setdefault("timezone", "Europe/Moscow")
    return data


def load_tasks() -> list[dict]:
    data = core.load_json(TASKS_PATH, {"tasks": []})
    items = data.get("tasks")
    return items if isinstance(items, list) else []


def save_tasks(items: list[dict]) -> None:
    core.save_json(TASKS_PATH, {"tasks": items})


def public_task(item: dict, state: dict) -> dict:
    message_id = str(item.get("id") or "")
    record = state.get(message_id) if isinstance(state.get(message_id), dict) else None
    if record:
        status = "отправлено"
    elif item.get("last_error"):
        status = "ошибка"
    else:
        status = "ожидает"
    return {
        "id": message_id,
        "channel_id": item.get("channel_id") or "",
        "channel_name": item.get("channel_name") or "",
        "text": item.get("text") or "",
        "send_at": item.get("send_at") or "",
        "status": status,
        "last_error": item.get("last_error") or "",
        "sent_at": (record or {}).get("sent_at") or "",
        "bitrix_message_id": (record or {}).get("bitrix_message_id"),
        "image_count": len(item.get("images") or []),
    }


def store_images(message_id: str, images: list) -> list[str]:
    stored: list[str] = []
    ATTACH_DIR.mkdir(exist_ok=True)
    for index, image in enumerate(images, start=1):
        if not isinstance(image, dict):
            raise ValueError("Картинка должна быть объектом с name и content_base64.")
        name = Path(str(image.get("name") or f"image-{index}.png")).name
        suffix = Path(name).suffix.lower() or ".png"
        raw = str(image.get("content_base64") or "")
        try:
            content = base64.b64decode(raw, validate=True)
        except Exception as error:
            raise ValueError(f"Не удалось прочитать картинку {name}.") from error
        if len(content) > MAX_IMAGE_BYTES:
            raise ValueError(f"{name} больше 20 МБ.")
        target = ATTACH_DIR / f"{message_id}-{index}{suffix}"
        target.write_bytes(content)
        stored.append(str(target.relative_to(ROOT)).replace("\\", "/"))
    return stored


def owner_id_of(webhook: str) -> str:
    payload = core.call_bitrix(core.webhook_url({"webhook_url": webhook}), "profile")
    user_id = str((payload.get("result") or {}).get("ID") or "").strip()
    if not user_id:
        raise ValueError("Битрикс24 не вернул id сотрудника.")
    return user_id


def create_task(body: dict) -> dict:
    text = body.get("text") if isinstance(body.get("text"), str) else ""
    images = body.get("images") if isinstance(body.get("images"), list) else []
    if not text.strip() and not images:
        raise ValueError("Нужен текст или картинка.")
    webhook = str(body.get("webhook_url") or "").strip()
    if not webhook:
        raise ValueError("Не передан вебхук.")
    channel_id = core.channel_dialog_id(str(body.get("channel_id") or ""))
    zone = core.timezone_of(load_server_config())
    send_at = str(body.get("send_at") or "").strip()
    core.parse_send_at(send_at, zone)
    message_id = "msg-" + datetime.now(zone).strftime("%Y%m%d-%H%M%S")
    item = {
        "id": message_id,
        "webhook_url": webhook,
        "owner_id": owner_id_of(webhook),
        "channel_id": channel_id,
        "channel_name": str(body.get("channel_name") or "").strip(),
        "send_at": send_at,
        "text": text,
        "images": store_images(message_id, images),
        "url_preview": True,
        "last_error": "",
    }
    with LOCK:
        items = load_tasks()
        items.append(item)
        save_tasks(items)
        state = core.load_json(STATE_PATH, {})
    return public_task(item, state)


def run_due() -> None:
    config = load_server_config()
    zone = core.timezone_of(config)
    now = datetime.now(zone)
    with LOCK:
        items = load_tasks()
        state = core.load_json(STATE_PATH, {})
        changed = False
        for item in items:
            message_id = str(item.get("id") or "")
            if not message_id or message_id in state:
                continue
            raw_when = str(item.get("send_at") or "").strip()
            if not raw_when:
                continue
            when = core.parse_send_at(raw_when, zone)
            if when > now:
                continue
            task_config = {"webhook_url": item.get("webhook_url"), "timezone": config.get("timezone")}
            try:
                core.send_message(task_config, item, state, STATE_PATH, dry_run=False)
                item["last_error"] = ""
                changed = True
            except Exception as error:
                item["last_error"] = str(error)
                changed = True
                print(f"Ошибка {message_id}: {error}", flush=True)
        if changed:
            save_tasks(items)


def scheduler() -> None:
    while True:
        try:
            run_due()
        except Exception as error:
            print(f"Планировщик: {error}", flush=True)
        time.sleep(30)


class Handler(BaseHTTPRequestHandler):
    server_version = "AutoSendChannel/1.0"

    def log_message(self, fmt: str, *args) -> None:
        print(f"{self.address_string()} {fmt % args}", flush=True)

    def _config(self) -> dict:
        return load_server_config()

    def _authorized(self) -> bool:
        expected = str(self._config().get("token") or "")
        header = self.headers.get("Authorization") or ""
        return bool(expected) and header == f"Bearer {expected}"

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

    def do_GET(self) -> None:
        if self.path.rstrip("/") == "/v1/health":
            self._send(200, {"service": "AutoSendChannel", "ok": True})
            return
        if not self._authorized():
            self._send(401, {"error": "Нет доступа."})
            return
        parsed = urlparse(self.path)
        if parsed.path.rstrip("/") == "/v1/tasks":
            owner_id = (parse_qs(parsed.query).get("owner_id") or [""])[0].strip()
            if not owner_id:
                self._send(400, {"error": "Нужен id сотрудника."})
                return
            with LOCK:
                state = core.load_json(STATE_PATH, {})
                tasks = [
                    public_task(item, state)
                    for item in load_tasks()
                    if str(item.get("owner_id") or "") == owner_id
                ]
            self._send(200, {"tasks": tasks})
            return
        self._send(404, {"error": "Не найдено."})

    def do_POST(self) -> None:
        if not self._authorized():
            self._send(401, {"error": "Нет доступа."})
            return
        if self.path.rstrip("/") != "/v1/tasks":
            self._send(404, {"error": "Не найдено."})
            return
        try:
            task = create_task(self._read_json())
        except (ValueError, core.BitrixError, SystemExit, json.JSONDecodeError) as error:
            self._send(400, {"error": str(error)})
            return
        self._send(201, {"task": task})


def main() -> None:
    if sys.version_info < (3, 9):
        raise SystemExit("Нужен Python 3.9 или новее.")
    config = load_server_config()
    if not str(config.get("token") or "").strip():
        raise SystemExit("В config.json не заполнен token.")
    thread = threading.Thread(target=scheduler, name="autosend-scheduler", daemon=True)
    thread.start()
    host = str(config.get("host") or "0.0.0.0")
    port = int(config.get("port") or 8787)
    ThreadingHTTPServer.allow_reuse_address = True
    httpd = ThreadingHTTPServer((host, port), Handler)

    def stop(_signum: int, _frame: object) -> None:
        threading.Thread(target=httpd.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    print(f"AutoSendChannel слушает http://{host}:{port}", flush=True)
    httpd.serve_forever()
    httpd.server_close()


if __name__ == "__main__":
    main()
